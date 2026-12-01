"""Validate plans assembled from reusable action and control-flow primitives."""

import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from harness.cell_validation import validate_cell
from harness.workflow_package import write_workflow_package

from shared.protocol.values import ANALYSIS
from shared.protocol.workcell_spec import DEVICE_ACTIONS, WELL_IDS, validate_device_args

IDENTIFIER = re.compile(r"[A-Za-z][A-Za-z0-9_]*")
RESERVED_OUTPUTS = {"operator_steps", "carrier", "history", "all_wells", "workcell", "result"}
BINARY = {"eq", "ne", "lt", "le", "gt", "ge", "add", "sub"}
FUNCTIONS = {**{name: (arity,) for name, (_, arity) in ANALYSIS.items()},
             **dict.fromkeys(BINARY, (2,)), "not": (1,), "abs": (1,), "mean": (1, 2),
             "above": (2,), "empty": (1,), "coalesce": tuple(range(1, 20))}


class PlanningReply(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["ready", "needs_input", "unsupported"]
    message: str
    plan: dict | None


class PlanReviewFinding(BaseModel):
    model_config = ConfigDict(extra="forbid")
    requirement_quote: str
    plan_pointer: str
    planned_behavior: str
    difference: str


class PlanReview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    findings: list[PlanReviewFinding]


ACTION_ARGS = {
    **DEVICE_ACTIONS,
    "form": {"prompt", "fields", "label"},
    "confirm": {"prompt", "label"},
    "mix": {"rpm", "duration_s"},
    "extend": set(),
    "retract": set(),
    "read": {"wells", "wavelength_nm"},
    "wait": {"seconds"},
    "log": {"message", "level"},
    "set": {"value"},
    "append": {"value"},
}


def validate_expr(value, names):
    if isinstance(value, list):
        for item in value:
            validate_expr(item, names)
    elif isinstance(value, dict):
        if "$ref" in value:
            path = value["$ref"]
            if set(value) != {"$ref"} or not isinstance(path, str) or path.split(".")[0] not in names:
                raise ValueError(f"Unavailable output reference: {path!r}")
        elif "$fn" in value:
            args = value.get("args")
            if (
                set(value) != {"$fn", "args"}
                or not isinstance(args, list)
                or len(args) not in FUNCTIONS.get(value["$fn"], ())
            ):
                raise ValueError(f"Invalid expression: {value!r}")
            validate_expr(args, names)
        else:
            if any(key.startswith("$") for key in value):
                raise ValueError(f"Unknown expression: {value!r}")
            for item in value.values():
                validate_expr(item, names)


def validate_form(fields):
    if not isinstance(fields, dict) or not fields:
        raise ValueError("A form must have at least one typed field")
    for name, spec in fields.items():
        if not IDENTIFIER.fullmatch(name) or name in {"completed"}:
            raise ValueError(f"Invalid or reserved form field: {name}")
        if isinstance(spec, list):
            if not spec or any(not isinstance(choice, str) or not choice for choice in spec):
                raise ValueError(f"Invalid choices for {name}")
        elif spec not in ("text", "number", "boolean"):
            raise ValueError(f"Invalid type for {name}: {spec}")


def validate_action(node, names, carriers):
    action = node["action"]
    arguments = node.get("args", {})
    if action not in ACTION_ARGS:
        raise ValueError(f"Unknown action: {action}")
    expected = ACTION_ARGS[action]
    optional = {"description"} if action == "form" else set()
    if (
        set(node) - {"action", "args", "save"}
        or not isinstance(arguments, dict)
        or expected - arguments.keys()
        or arguments.keys() - expected - optional
    ):
        raise ValueError(f"Incorrect arguments for {action}; expected {sorted(expected)} and optional {sorted(optional)}")
    validate_expr(arguments, names)
    save = node.get("save")
    if save is not None and (not isinstance(save, str) or not IDENTIFIER.fullmatch(save)):
        raise ValueError(f"Invalid output name: {save!r}")
    if action in ("form", "read", "set", "append") and save is None:
        raise ValueError(f"{action} must save its output")
    if save in RESERVED_OUTPUTS:
        raise ValueError(
            f"{save!r} is a reserved runtime name and cannot be an action output. "
            f"Use a different save name; reserved names are {sorted(RESERVED_OUTPUTS)}"
        )
    if action in DEVICE_ACTIONS:
        validate_device_args(action, arguments)
    if action == "append" and save not in names:
        raise ValueError("An append target must be initialized")
    if action == "form":
        validate_form(arguments["fields"])
        if any(not isinstance(arguments[key], str) or not arguments[key].strip()
               for key in ("prompt", "label", "description") if key in arguments):
            raise ValueError("Forms need a nonempty prompt, audit label and optional description")
    if action == "confirm":
        if any(not isinstance(arguments[key], str) or not arguments[key].strip()
               for key in ("prompt", "label")):
            raise ValueError("Confirm actions need a nonempty prompt and audit label")
    if action == "mix":
        rpm, seconds = arguments["rpm"], arguments["duration_s"]
        if type(rpm) is not int or not 100 <= rpm <= 2500 or type(seconds) is not int or not 1 <= seconds <= 999999:
            raise ValueError("Invalid BioShake speed or duration")
    if action == "wait":
        seconds = arguments["seconds"]
        if type(seconds) is not int or not 0 <= seconds <= 3600:
            raise ValueError("Wait must be between 0 and 3600 seconds")
    if action == "log":
        if not isinstance(arguments["message"], str) or not arguments["message"].strip():
            raise ValueError("Log actions need a nonempty message")
        if not isinstance(arguments["level"], str) or arguments["level"] not in {"info", "warning", "error"}:
            raise ValueError("Log level must be info, warning or error")
    if action == "extend":
        if carriers != {"retracted"}:
            raise ValueError("Extend requires a retracted reader carrier")
        carriers = {"extended"}
    if action == "retract":
        if carriers != {"extended"}:
            raise ValueError("Retract requires an extended reader carrier")
        carriers = {"retracted"}
    if action == "read":
        wells = arguments["wells"]
        wavelength = arguments["wavelength_nm"]
        if type(wavelength) is not int or wavelength != 492 or carriers != {"retracted"}:
            raise ValueError(f"Reader requires 492 nm and a retracted carrier; found {carriers}. "
                             "Insert a retract action after loading. Extend before unloading.")
        if isinstance(wells, list):
            if not wells or any(not isinstance(well, str) or well not in WELL_IDS for well in wells) or (
                len(wells) != len(set(wells))
            ):
                raise ValueError("Invalid reader well selection")
        elif not isinstance(wells, dict) or set(wells) != {"$ref"}:
            raise ValueError("Use literal wells or a reference to a planned selection")
    return names | ({save} if save else set()), carriers


def validate_nodes(nodes, names, carriers):
    if not isinstance(nodes, list):
        raise ValueError("Phase actions must be a list")
    for node in nodes:
        if not isinstance(node, dict):
            raise ValueError("Every step must be an action or control-flow object")
        if not carriers:
            raise ValueError("Actions after an unconditional finish are unreachable")
        if "action" in node:
            names, carriers = validate_action(node, names, carriers)
        elif "if" in node:
            if set(node) - {"if", "then", "else"}:
                raise ValueError("Unexpected branch keys")
            validate_expr(node["if"], names)
            left_names, left = validate_nodes(node["then"], names, carriers)
            right_names, right = validate_nodes(node.get("else", []), names, carriers)
            names = left_names & right_names if left and right else left_names if left else right_names
            carriers = left | right
        elif "repeat" in node:
            if set(node) != {"repeat", "until", "do"} or type(node["repeat"]) is not int or not 1 <= node["repeat"] <= 10:
                raise ValueError("Repeat requires a fixed bound between 1 and 10")
            after, after_carriers = validate_nodes(node["do"], names, carriers)
            if after_carriers != carriers:
                raise ValueError("A repeat body must preserve the carrier position")
            validate_expr(node["until"], after)
            names = after
        elif "finish" in node:
            if set(node) != {"finish"} or not isinstance(node["finish"], dict) or carriers != {"retracted"}:
                raise ValueError("A result must be an object and leave the carrier retracted")
            if set(node["finish"]) == {"RESULT"}:
                raise ValueError("The finish object is already the RESULT body; remove the RESULT wrapper")
            validate_expr(node["finish"], names)
            carriers = set()
        elif node == {"fail": True}:
            carriers = set()
        else:
            raise ValueError(f"Unsupported plan node: {node!r}")
    return names, carriers


def normalize_read_references(plan):
    """Canonicalize the optional readings namespace in references to a read output."""
    writers = {}

    def visit(value):
        if isinstance(value, dict):
            yield value
            for entry in value.values():
                yield from visit(entry)
        elif isinstance(value, list):
            for entry in value:
                yield from visit(entry)

    objects = list(visit(plan))
    for obj in objects:
        if isinstance(obj.get("action"), str) and isinstance(obj.get("save"), str):
            writers.setdefault(obj["save"], set()).add(obj["action"])
    for obj in objects:
        if isinstance(ref := obj.get("$ref"), str):
            name, *path = ref.split(".")
            if writers.get(name) == {"read"} and path and path[0] == "readings":
                obj["$ref"] = ".".join([name, *path[1:]])
    return plan


def check_structured_references(plan):
    fields = {}
    analysis = {}
    readings = set()
    references = []

    def collect(value):
        if isinstance(value, list):
            for entry in value:
                collect(entry)
        elif isinstance(value, dict):
            if value.get("action") == "form" and value.get("save"):
                fields.setdefault(value["save"], set()).update(value["args"]["fields"])
            if value.get("action") == "read" and value.get("save"):
                readings.add(value["save"])
            if value.get("action") == "set" and value.get("save"):
                expression = value["args"]["value"]
                if isinstance(expression, dict) and expression.get("$fn") in {"linear_fit", "quantify"}:
                    analysis[value["save"]] = expression["$fn"]
            if "$ref" in value:
                references.append(value["$ref"])
            for entry in value.values():
                collect(entry)

    collect(plan)
    for ref in references:
        name, *path = ref.split(".")
        if name in fields and path and (len(path) != 1 or path[0] not in fields[name]):
            raise ValueError(f"Invalid form reference {ref!r}; use {name}.<field> with fields {sorted(fields[name])}")
        if name in readings and path and (len(path) != 1 or path[0] not in WELL_IDS):
            raise ValueError(f"Invalid read reference {ref!r}; {name} is already the complete well-to-OD map")
        if analysis.get(name) == "linear_fit" and path and (
            len(path) != 1 or path[0] not in {"slope", "intercept", "r2"}
        ):
            raise ValueError(f"Invalid fit field in {ref!r}; use slope, intercept or r2")
        if analysis.get(name) == "quantify" and len(path) > 1 and (
            len(path) != 2 or path[1] not in {"conc_ng_ml", "cv_pct", "flags"}
        ):
            raise ValueError(f"Invalid quantified sample field in {ref!r}; use conc_ng_ml, cv_pct or flags")


def validate(plan):
    if (
        not isinstance(plan, dict)
        or set(plan) != {"version", "title", "phases"}
        or plan["version"] != 2
        or not isinstance(plan["title"], str)
        or not plan["title"].strip()
        or not plan["phases"]
        or not isinstance(plan["phases"], list)
    ):
        raise ValueError("Expected a version 2 plan with a title and phases")
    names = {"operator_steps", "carrier", "history", "all_wells"}
    carriers = {"retracted"}
    for phase in plan["phases"]:
        if set(phase) != {"name", "steps"} or not isinstance(phase["name"], str) or not phase["name"].strip():
            raise ValueError("Each phase needs a name and a list of steps")
        names, carriers = validate_nodes(phase["steps"], names, carriers)
    if carriers:
        raise ValueError("Every successful path must produce a result")
    check_structured_references(plan)
    validate_cell(plan)


def generate(root: Path, slug: str, display_name: str, plan: dict) -> Path:
    validate(plan)
    if not re.fullmatch(r"w[0-9]{2}-[a-z0-9]+(?:-[a-z0-9]+)*", slug):
        raise ValueError("Invalid generated workflow slug")
    files = {
        "__init__.py": '"""Generated experiment workflow."""\n',
        "__main__.py": "import asyncio\n\nfrom .workflow import experiment_flow\n\n\ndef main():\n    asyncio.run(experiment_flow())\n",
    }
    imports = []
    calls = []
    for index, phase in enumerate(plan["phases"], 1):
        module = f"phase_{index:02}_run"
        fn = f"phase_run_{index:02}"
        name = f"{index:02}: {phase['name']}"
        files[f"{module}.py"] = (
            "from unitelabs.sdk import phase\n\nfrom shared.protocol.runtime import run_nodes\n\n"
            f"STEPS = {phase['steps']!r}\n\n\n"
            f"@phase(name={name!r})\nasync def {fn}(data: dict) -> dict:\n"
            "    return await run_nodes(STEPS, data)\n"
        )
        imports.append(f"from .{module} import {fn}")
        calls.append(f"    if 'result' not in data:\n        data = await {fn}(data)\n")
    files["workflow.py"] = (
        "import json\n\nfrom unitelabs.sdk import get_logger, workflow\n\n"
        "from shared.protocol.workcell_spec import ALL_WELLS\n\n"
        + "\n".join(imports)
        + f"\n\n\n@workflow(name={display_name!r})\nasync def experiment_flow() -> None:\n"
        + '    data = {"operator_steps": [], "carrier": [], "history": [], "workcell": {}}\n'
        + '    data["all_wells"] = list(ALL_WELLS)\n'
        + "".join(calls)
        + '    get_logger().info("RESULT " + json.dumps(data["result"], allow_nan=False))\n'
    )
    return write_workflow_package(root, slug, display_name, files)
