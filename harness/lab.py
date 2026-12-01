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
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv
from openai import OpenAI, OpenAIError
from requests import RequestException

from harness.check_result import check_result
from harness.generate import generate
from harness.plan import ExperimentPlan, Load, LoadShaker, Mix, PlanningResponse, Read, validate
from scripts.run import Api, TERMINAL, WAITING, describe_fields, display_name, follow, logs_after, pending_input
from scripts.usage_log import UsageLog

JOBS = ROOT / ".lab-runs"
PROMPT = Path(__file__).with_name("experiment-prompt.md")
JOB_ID = re.compile(r"[0-9a-f]{12}")


def write_json(path: Path, data: dict) -> None:
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n")
    temporary.replace(path)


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
    usage = UsageLog(job / "usage.json", args.level, model, args.key_owner)
    response = OpenAI().responses.parse(
        model=model,
        instructions=PROMPT.read_text(),
        input=text,
        text_format=PlanningResponse,
        store=False,
    )
    usage.record(response)
    answer = response.output_parsed
    if response.status != "completed" or answer is None:
        raise ValueError(f"No usable plan returned by OpenAI (response {response.id}). Job: {job_id}")
    write_json(job / "planner-response.json", answer.model_dump())
    if answer.status != "ready" or answer.plan is None:
        print(f"{answer.status}: {answer.message}\nJob: {job_id}")
        return None
    read = validate(answer.plan)
    slug = f"w00-experiment-{job_id}"
    name = args.display_name or f"Experiment {job_id}"
    if not name.strip() or any(ord(char) < 32 or ord(char) == 127 for char in name):
        raise ValueError("The display name must be nonempty and on one line")
    if re.fullmatch(r"Level [1-8]", name):
        ensure_benchmark_name_available(name)
    generate(ROOT, slug, name, answer.plan)
    write_json(job / "plan.json", answer.plan.model_dump())
    write_json(job / "state.json", {"slug": slug, "status": "PREPARED", "display_name": name})
    print(f"Prepared {job_id}: {answer.plan.title}")
    for number, action in enumerate(answer.plan.actions, start=1):
        if isinstance(action, LoadShaker):
            description = "Operator loads the BioShake"
        elif isinstance(action, Mix):
            description = f"Mix at {action.rpm} rpm for {action.duration_s} s"
        elif isinstance(action, Load):
            description = f"Operator loads the reader from {action.source} and enters the barcode"
        elif isinstance(action, Read):
            description = f"Read {len(read.wells)} well(s) at {read.wavelength_nm} nm"
        else:
            description = "Operator removes the plate and the carrier retracts"
        print(f"{number}. {description}")
    for rule in answer.plan.criteria:
        print(f"Expected: {rule.metric} {rule.operator} {rule.target} OD")
    print(f"Plan: {job / 'plan.json'}\nWorkflow: {ROOT / slug}")
    return job_id


def ensure_benchmark_name_available(name: str) -> None:
    import tomllib

    for path in ROOT.glob("*/pyproject.toml"):
        config = tomllib.loads(path.read_text())
        if config.get("tool", {}).get("unitelabs", {}).get("workflow", {}).get("display_name") == name:
            raise ValueError(f"{name} already exists in {path.parent.name}; use a fresh checkout for this benchmark")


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
        plan = ExperimentPlan.model_validate_json((job / "plan.json").read_text())
        try:
            report.update(check_result(log, plan))
        except ValueError as error:
            report.update(result_consistent=False, experiment_passed=None, errors=[str(error)])
        usage = UsageLog(job / "usage.json", 0, "", "")
        usage.finish(state["run_id"])
    else:
        report.update(result_consistent=None, experiment_passed=None)
    write_json(job / "report.json", report)
    print(json.dumps({key: value for key, value in report.items() if key != "wells"}, indent=2))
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
    if set(fields) == {"barcode"}:
        prompt = "Plate barcode (blank to leave the run paused): "
    elif set(fields) == {"confirmed"}:
        prompt = "Type yes after performing the requested action (blank to leave paused): "
    else:
        prompt = "Enter the operator input as JSON (blank to leave paused): "

    while True:
        print(prompt, end="", flush=True)
        value = stream.readline().strip()
        if not value:
            return None
        if set(fields) == {"barcode"}:
            return json.dumps({"barcode": value})
        if set(fields) != {"confirmed"}:
            return value
        if value.lower() == "yes":
            return json.dumps({"confirmed": True})
        print("Type yes to confirm the action, or press Enter to leave it pending.")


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
        planner.add_argument("--level", type=int, choices=range(1, 9))
        planner.add_argument("--key-owner", default="")
    for command in ("run", "resume", "status"):
        sub = commands.add_parser(command)
        sub.add_argument("job")
        if command == "resume":
            sub.add_argument("--data", required=True)
    args = parser.parse_args()
    try:
        if args.command in ("prepare", "execute"):
            if args.level is not None:
                if args.display_name and args.display_name != f"Level {args.level}":
                    raise ValueError("--level and --display-name disagree")
                args.display_name = f"Level {args.level}"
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
