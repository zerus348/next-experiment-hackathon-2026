# /// script
# requires-python = ">=3.12"
# dependencies = ["openai", "pydantic>=2", "python-dotenv>=1.2.2", "requests>=2.34.1"]
# ///
"""Plan, generate and execute an experiment on the UniteLabs event platform."""

import argparse
import fcntl
import json
import os
import re
import subprocess
import sys
import unicodedata
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "shared/src"))

from dotenv import load_dotenv
from openai import OpenAI, OpenAIError
from requests import RequestException

from harness.composition import ACTION_ARGS, PlanReview, PlanReviewFinding, PlanningReply, generate, normalize_read_references, validate
from harness.replay import check as check_composed_result
from scripts.run import Api, TERMINAL, WAITING, describe_fields, display_name, follow, logs_after, pending_input
from scripts.usage_log import UsageLog

JOBS = ROOT / ".lab-runs"
PROMPT = Path(__file__).with_name("composition-prompt.md")
JOB_ID = re.compile(r"[0-9a-f]{12}")


def write_json(path: Path, data: dict) -> None:
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n")
    temporary.replace(path)


def review_plan(client: OpenAI, model: str, request: str, plan: dict, usage: UsageLog) -> PlanReview:
    """Find evidence-backed differences between a request and the validated plan."""
    response = client.responses.parse(
        model=model,
        instructions=(
            "Compare the user's experiment description with the executable plan. Return a finding only for a "
            "clear, material mismatch in an explicitly requested action, order, parameter, operator input, "
            "branch, measurement, calculation, safety condition, or result field. For every finding, quote the "
            "short exact substring from the user description that establishes the requirement, give the JSON "
            "Pointer (RFC 6901) to the relevant plan element (empty string means the whole plan), summarize the "
            "observable planned behavior, and explain the concrete difference. A finding is invalid unless its "
            "requirement_quote occurs verbatim in the user description and the pointer identifies an existing "
            "plan element. Do not treat implementation details or representation as mismatches: internal driver "
            "arguments, calculations needed to execute stated checks, interlocks, inventory tracking, audit "
            "records, equivalent boolean/yes-no and numeric representations, or implementation of a stated "
            "automatic retry are allowed. Do not require unspecified actions or fields. Do not speculate about "
            "behavior on paths the plan cannot take. If no evidence-backed mismatch exists, return no findings. "
            "Scope conditional error-handling requirements to the device and operation named in their local protocol "
            "step. An error clause under a centrifuge spin step applies to that spin; do not extend it to an unrelated "
            "later reader measurement unless the request explicitly says every device error across the whole run. "
            "Assess safe state at the point that operation can fail: the reader is read only with its carrier retracted, "
            "and the Hettich door must be closed before spinning. Do not demand cleanup actions after an operation "
            "fails when those later actions cannot execute, if the device is already in its defined safe state. "
            "A successful robot_move or manual_move is itself evidence that the transfer happened; do not require "
            "a second operator form to confirm it. A manual_move includes the operator confirmation in its own "
            "action. "
            "A `confirm` action represents the SDK's `operator_confirm()` pause and always records the fixed "
            "answer {\"confirmed\": true}; it is distinct from a boolean field in a user-entered `form`. "
            "Treat placement at an explicitly specified terminal output location as the completed unload boundary. "
            "Do not require a further operator action after that placement unless the request explicitly asks for it. "
            "Plan runtime semantics: `all_wells` is initialized to all 96 A1-H12 well IDs. "
            "`operator_steps`, `carrier`, and `history` are initialized automatically. "
            "A `form` action automatically pauses, records the answer and timestamps in `operator_steps`, and "
            "returns the typed form values. `extend` and `retract` automatically append timestamped commands to "
            "`carrier`. Every workcell transfer action automatically appends its observed transfer and timestamp "
            "to `history`. A reference to `all_wells` resolves to the complete well set. These built-in arrays "
            "are complete when referenced in a result; the plan must not "
            "manually append or reconstruct their entries. A `read` output is the complete well-to-value map. "
            "The runtime enforces device and workcell interlocks before executing actions. Do not report any "
            "of these runtime-provided behaviors as missing just because no explicit plan step creates them. "
            "The `hettich_spin` workcell action calls a shared driver that acknowledges MaxCyclesPassedError, "
            "logs a warning and retries the rejected start once. Any other Hettich error is logged and propagated, "
            "so the run stops at that action and no later plan actions execute. The plan validator requires the "
            "Hettich door to be closed before a spin. Do not require plan nodes to implement this runtime recovery. "
            "A `log` action writes the requested message to the run log; this satisfies a logging requirement and "
            "does not require duplicating the message in the RESULT object unless requested. "
            "Do not modify the plan."
        ),
        input=json.dumps({"request": request, "plan": plan}),
        text_format=PlanReview,
        store=False,
    )
    usage.record(response)
    if response.status != "completed" or response.output_parsed is None:
        raise ValueError(f"No usable review returned by OpenAI (response {response.id})")
    review = response.output_parsed
    supported_findings = []
    for finding in review.findings:
        if not quote_matches_request(finding.requirement_quote, request):
            print(
                "Ignoring protocol-review finding without an exact source quote: "
                f"{finding.requirement_quote!r}",
                file=sys.stderr,
            )
            continue
        try:
            pointer_value(plan, finding.plan_pointer)
        except (KeyError, IndexError, TypeError, ValueError):
            print(
                "Ignoring protocol-review finding with an invalid plan pointer: "
                f"{finding.plan_pointer!r}",
                file=sys.stderr,
            )
            continue
        if not finding.difference.strip() or not finding.planned_behavior.strip():
            print("Ignoring incomplete protocol-review finding", file=sys.stderr)
            continue
        supported_findings.append(finding)
    return PlanReview(findings=supported_findings)


def quote_matches_request(quote: str, request: str) -> bool:
    """Check a quoted source span, allowing wrappers and whitespace formatting only."""
    if not isinstance(quote, str) or not quote.strip():
        return False

    def normalized(text: str) -> str:
        text = unicodedata.normalize("NFKC", text)
        return " ".join(text.split())

    source = normalized(request)
    candidate = normalized(quote)
    wrappers = {'"', "'", "`", "“", "”", "‘", "’"}
    while len(candidate) >= 2 and candidate[0] in wrappers and candidate[-1] in wrappers:
        candidate = candidate[1:-1].strip()
    return bool(candidate) and candidate in source


def pointer_value(document, pointer: str):
    """Resolve an RFC 6901 JSON Pointer and return the referenced value."""
    if pointer == "":
        return document
    if not pointer.startswith("/"):
        raise ValueError("A JSON Pointer must be empty or start with '/'")
    value = document
    for token in pointer[1:].split("/"):
        token = token.replace("~1", "/").replace("~0", "~")
        value = value[int(token)] if isinstance(value, list) else value[token]
    return value


def prepare(args) -> str | None:
    text = sys.stdin.read() if args.source == "-" else Path(args.source).read_text()
    if not text.strip():
        raise ValueError("The experiment description is empty")
    if not os.getenv("OPENAI_API_KEY"):
        raise ValueError("Set OPENAI_API_KEY in the environment or .env")
    job_id = uuid.uuid4().hex[:12]
    job = JOBS / job_id
    job.mkdir(parents=True)
    (job / "request.md").write_text(text)
    model = args.model
    usage = UsageLog(job / "usage.json", model, args.key_owner)
    messages = [{"role": "user", "content": text}]
    client = OpenAI()
    for attempt in range(3):
        response = client.responses.create(
            model=model,
            instructions=PROMPT.read_text() + "\nAction argument names: "
            + json.dumps({action: sorted(keys) for action, keys in ACTION_ARGS.items()}),
            input=messages,
            text={"format": {"type": "json_object"}},
            store=False,
        )
        usage.record(response)
        if response.status != "completed" or not response.output_text:
            raise ValueError(f"No usable plan returned by OpenAI (response {response.id}). Job: {job_id}")
        try:
            answer = PlanningReply.model_validate_json(response.output_text)
            write_json(job / "planner-response.json", answer.model_dump())
            if answer.status != "ready" or answer.plan is None:
                print(f"{answer.status}: {answer.message}\nJob: {job_id}")
                return None
            plan = normalize_read_references(answer.plan)
            validate(plan)
            review = review_plan(client, model, text, plan, usage)
            write_json(job / "planner-review.json", review.model_dump())
            if review.findings:
                details = "; ".join(
                    f"{item.difference} (requirement {item.requirement_quote!r}; plan {item.plan_pointer or '/'})"
                    for item in review.findings
                )
                raise ValueError("Protocol review: " + details)
        except (ValueError, KeyError, TypeError) as error:
            if attempt == 2:
                raise ValueError(f"Plan validation failed for job {job_id}: {error}") from error
            print(f"Repairing plan: {error}", file=sys.stderr)
            messages.extend([
                {"role": "assistant", "content": response.output_text},
                {"role": "user", "content": f"Fix this validation error and return the full corrected JSON plan: {error}"},
            ])
        else:
            break
    slug = f"w00-experiment-{job_id}"
    name = args.display_name or f"Experiment {job_id}"
    if not name.strip() or any(ord(char) < 32 or ord(char) == 127 for char in name):
        raise ValueError("The display name must be nonempty and on one line")
    generate(ROOT, slug, name, plan)
    write_json(job / "plan.json", plan)
    write_json(job / "state.json", {"slug": slug, "status": "PREPARED", "display_name": name})
    print(f"Prepared {job_id}: {plan['title']}")
    for number, phase in enumerate(plan["phases"], start=1):
        print(f"{number}. {phase['name']}")
        for node in phase["steps"]:
            if "action" in node:
                print(f"   {node['action']}")
            elif "if" in node:
                print(f"   if {json.dumps(node['if'])}")
            elif "repeat" in node:
                print(f"   repeat up to {node['repeat']} time(s)")
            elif "finish" in node:
                print(f"   result fields: {', '.join(node['finish'])}")
    print(f"Plan: {job / 'plan.json'}\nWorkflow: {ROOT / slug}")
    return job_id


def find_owned_workflow(api: Api, slug: str) -> str:
    name = display_name(slug)
    team_tag = f"team:{os.environ['TEAM_NAME'].strip()}"
    set_tag = f"device-set:{os.environ['DEVICE_SET'].strip()}"
    devices = {f"sim-{number}" for number in range(1, 11)}
    if os.environ["DEVICE_SET"].strip() not in devices:
        raise ValueError("DEVICE_SET must be the team's event simulator set")
    matches = [
        workflow["id"]
        for workflow in list_items(api, "/workflows")
        if workflow["name"] == name and {team_tag, set_tag} <= set(workflow.get("tags") or [])
    ]
    if len(matches) != 1:
        raise ValueError(f"Expected one deployed workflow with both team tags for {name}; found {len(matches)}")
    return matches[0]


def list_items(api: Api, path: str):
    offset = 0
    while True:
        page = api.get(path, _take=100, _skip=offset)
        items = page["data"]
        yield from items
        offset += len(items)
        if not items or offset >= page["pagination"]["totalCount"]:
            return


def uv_command(*args: str) -> list[str]:
    return [os.environ.get("UV", "uv"), "run", *args]


def start_or_reconcile(api: Api, job: Path, state: dict) -> str:
    if state.get("run_id"):
        return state["run_id"]
    state_path = job / "state.json"
    if state["status"] == "PREPARED":
        plan_path = job / "plan.json"
        if plan_path.is_file():
            plan = json.loads(plan_path.read_text())
            if plan.get("version") == 2:
                validate(plan)
        subprocess.run(uv_command("scripts/deploy.py", state["slug"]), cwd=ROOT, check=True)
        state["workflow_id"] = find_owned_workflow(api, state["slug"])
        state["run_name"] = f"harness-{job.name}"
        state["status"] = "START_PENDING"
        write_json(state_path, state)
        run = api.post(
            f"/workflows/{state['workflow_id']}/runs",
            {"name": state["run_name"], "parameters": {}},
        )
    else:
        matches = [
            run
            for run in list_items(api, f"/workflows/{state['workflow_id']}/runs")
            if run["name"] == state["run_name"]
        ]
        if len(matches) != 1:
            raise ValueError("Run start is unresolved. Inspect the platform before retrying; no new run was started.")
        run = matches[0]
    state.update(run_id=run["id"], status=run["status"])
    write_json(state_path, state)
    return run["id"]


def finish(api: Api, job: Path, state: dict) -> int:
    run = api.get(f"/runs/{state['run_id']}")
    state["status"] = run["status"]
    write_json(job / "state.json", state)
    if state["status"] not in TERMINAL:
        return 3 if state["status"] in WAITING else 0
    log = "\n".join(line["message"] for line in logs_after(api, state["run_id"], set())) + "\n"
    (job / "run.log").write_text(log)
    report = {"run_id": state["run_id"], "run_status": state["status"]}
    if state["status"] == "COMPLETED":
        plan = json.loads((job / "plan.json").read_text())
        try:
            report.update(check_composed_result(log, plan))
        except (ValueError, KeyError, TypeError) as error:
            report.update(result_consistent=False, experiment_passed=None, errors=[str(error)])
        usage = UsageLog(job / "usage.json", "", "")
        usage.finish(state["run_id"])
    else:
        report.update(result_consistent=None, experiment_passed=None)
    write_json(job / "report.json", report)
    print(json.dumps({key: value for key, value in report.items() if key not in {"wells", "result", "recomputed_result"}}, indent=2))
    print(f"Report: {job / 'report.json'}")
    return 0 if report["result_consistent"] else 1


def resume_run(api: Api, run_id: str, payload: str) -> int:
    data = json.loads(payload)
    if not isinstance(data, dict):
        raise ValueError("--data must be a JSON object")
    _, schema = pending_input(api, run_id)
    props = schema.get("properties", {})
    if "confirmed" in props and type(data.get("confirmed")) is not bool:
        raise ValueError('Provide an explicit operator confirmation with --data \'{"confirmed":true}\'')
    if "barcode" in props and (not isinstance(data.get("barcode"), str) or not data["barcode"].strip()):
        raise ValueError("Provide the nonempty barcode of the plate that was loaded")
    if "completed" in props and type(data.get("completed")) is not bool:
        raise ValueError("The device outcome is unknown; inspect the device and provide an explicit answer")
    return subprocess.run(
        uv_command("scripts/run.py", "resume", run_id, "--data", payload, "--follow"),
        cwd=ROOT,
    ).returncode


def ask_for_operator(api: Api, run_id: str, stream) -> str | None:
    node_id, schema = pending_input(api, run_id)
    if not node_id:
        print("The operator form is not available yet. Reconnect with run or status.")
        return None

    fields = schema.get("properties", {})
    print(f"Operator fields: {describe_fields(schema)}")
    payload = {}
    definitions = schema.get("$defs", {})
    for name, spec in fields.items():
        ref = spec.get("$ref")
        if ref:
            spec = definitions[ref.rsplit("/", 1)[-1]]
        choices = spec.get("enum") or ([spec["const"]] if "const" in spec else None)
        kind = spec.get("type")
        hint = " / ".join(choices) if choices else "yes/no" if kind == "boolean" else kind or "JSON"
        while True:
            print(f"{name} ({hint}; blank to leave paused): ", end="", flush=True)
            value = stream.readline().strip()
            if not value:
                return None
            try:
                if choices:
                    if value not in choices:
                        raise ValueError(f"Choose one of: {hint}")
                elif kind == "boolean":
                    if value.lower() not in ("yes", "no"):
                        raise ValueError("Type yes or no")
                    value = value.lower() == "yes"
                    if name == "confirmed" and not value:
                        return None
                elif kind in ("number", "integer"):
                    from math import isfinite

                    value = int(value) if kind == "integer" else float(value)
                    if not isfinite(value):
                        raise ValueError("Enter a finite number")
                elif kind != "string":
                    value = json.loads(value)
            except ValueError as error:
                print(f"Invalid operator input: {error}")
                continue
            payload[name] = value
            break
    return json.dumps(payload)


def follow_interactively(api: Api, job: Path, state: dict, stream) -> int:
    run_id = state["run_id"]
    status = 3
    while status == 3:
        state["status"] = api.get(f"/runs/{run_id}")["status"]
        write_json(job / "state.json", state)
        if state["status"] not in WAITING:
            status = follow(api, run_id)
            continue
        if stream is None:
            break
        payload = ask_for_operator(api, run_id, stream)
        if payload is None:
            break
        try:
            status = resume_run(api, run_id, payload)
        except ValueError as error:
            print(f"Invalid operator input: {error}", file=sys.stderr)
    result = finish(api, job, state)
    return status if status not in (0, 3) else result


def execute(args, *, operator_stream=None) -> int:
    if not JOB_ID.fullmatch(args.job):
        raise ValueError("Invalid job ID")
    job = JOBS / args.job
    with (job / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        state = json.loads((job / "state.json").read_text())
        if args.command == "status" and not state.get("run_id"):
            print(json.dumps(state, indent=2))
            return 0
        api = Api()
        if args.command in ("run", "execute"):
            run_id = start_or_reconcile(api, job, state)
            print(f"Run ID: {run_id}", flush=True)
            follow_status = follow(api, run_id)
            if args.command == "execute" and follow_status == 3:
                result = follow_interactively(api, job, state, operator_stream)
                if result == 3:
                    print(f"Continue with: uv run harness/lab.py run {job.name}")
                return result
        elif args.command == "resume":
            run_id = state.get("run_id")
            if not run_id:
                raise ValueError("This job has no run yet")
            run = api.get(f"/runs/{run_id}")
            if run["status"] not in WAITING:
                raise ValueError("Run is not waiting for operator input; use run to follow it")
            status = resume_run(api, run_id, args.data)
            if status not in (0, 3):
                return finish(api, job, state) or status
        elif args.command == "status":
            run = api.get(f"/runs/{state['run_id']}")
            print(json.dumps(run, indent=2))
            if run["status"] in WAITING:
                _, schema = pending_input(api, run["id"])
                print(json.dumps(schema, indent=2))
        exit_code = finish(api, job, state)
        if exit_code == 3:
            print(f"Continue after the operator action: uv run harness/lab.py resume {job.name} --data '<JSON>'")
        return exit_code


def main() -> int:
    load_dotenv(ROOT / ".env")
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("prepare", "execute"):
        planner = commands.add_parser(command)
        planner.add_argument("source", help="Path to an experiment description or - for stdin")
        planner.add_argument("--model", default=os.environ.get("OPENAI_MODEL", "gpt-6-luna"))
        planner.add_argument("--display-name")
        planner.add_argument("--key-owner", default="")
    for command in ("run", "resume", "status"):
        sub = commands.add_parser(command)
        sub.add_argument("job")
        if command == "resume":
            sub.add_argument("--data", required=True)
    args = parser.parse_args()
    try:
        if args.command in ("prepare", "execute"):
            job_id = prepare(args)
            if job_id is None:
                return 2
            if args.command == "prepare":
                return 0
            args.job = job_id
            if args.source != "-":
                return execute(args, operator_stream=sys.stdin)
            try:
                terminal = open("/dev/tty")
            except OSError:
                return execute(args)
            with terminal:
                return execute(args, operator_stream=terminal)
        return execute(args)
    except KeyboardInterrupt:
        print("\nInterrupted. Use the job ID above to reconnect to the saved run.", file=sys.stderr)
        return 130
    except (OSError, ValueError, OpenAIError, RequestException, subprocess.CalledProcessError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
