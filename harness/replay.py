"""Recompute the result of a composed plan from its logged observations."""

import json
import math

from harness.result_log import parse_result
from shared.protocol.values import evaluate
from shared.protocol.workcell_spec import ALL_WELLS


def equal(left, right):
    if type(left) in (float, int) and type(right) in (float, int):
        return math.isclose(left, right, rel_tol=1e-4, abs_tol=1e-12)
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(equal(left[key], right[key]) for key in left)
    if isinstance(left, list):
        return len(left) == len(right) and all(equal(a, b) for a, b in zip(left, right))
    return left == right


def replay(nodes, data, events):
    for node in nodes:
        if "action" in node:
            action = node["action"]
            args = evaluate(node.get("args", {}), data)
            if action in ("set", "append"):
                value = args["value"]
            else:
                event = next(events, None)
                if event is None or event["action"] != action:
                    raise ValueError(f"Missing observation for {action}")
                if "args" in event and not equal(event["args"], args):
                    raise ValueError(f"Observed arguments differ for {action}")
                value = event["output"]
                if action in ("form", "confirm"):
                    audit = event["audit"]
                    if audit["step"] != args["label"] or audit["answer"] != value:
                        raise ValueError("Operator observation does not match the plan")
                    if action == "confirm" and value != {"confirmed": True}:
                        raise ValueError("Confirmation observation must record {\"confirmed\": true}")
                    data["operator_steps"].append(audit)
                if action in ("extend", "retract"):
                    audit = event["audit"]
                    if audit["action"] != action:
                        raise ValueError("Carrier observation does not match the plan")
                    data["carrier"].append(audit)
                if action in ("manual_move", "robot_move", "vspin_load", "vspin_unload"):
                    if action in ("manual_move", "robot_move"):
                        source, destination = args["source"], args["destination"]
                    else:
                        source, destination = "VSPIN_LOADER", f"VSPIN_BUCKET_{args['bucket']}"
                        if action == "vspin_unload":
                            source, destination = destination, source
                    if not equal(
                        {key: value[key] for key in ("plate", "from", "to")},
                        {"plate": args["plate"], "from": source, "to": destination},
                    ):
                        raise ValueError("Movement observation differs from the planned transfer")
                    data["history"].append(value)
                if action == "read" and (
                    not isinstance(value, dict) or set(value) != set(args["wells"]) or
                    any(type(v) not in (int, float) or not math.isfinite(v) for v in value.values())
                ):
                    raise ValueError("Reader observation does not match the planned wells")
            if "save" in node:
                if action == "append":
                    data[node["save"]].append(value)
                else:
                    data[node["save"]] = value
        elif "if" in node:
            arm = "then" if evaluate(node["if"], data) else "else"
            replay(node.get(arm, []), data, events)
        elif "repeat" in node:
            for _ in range(node["repeat"]):
                replay(node["do"], data, events)
                if "result" in data or evaluate(node["until"], data):
                    break
        elif "finish" in node:
            data["result"] = evaluate(node["finish"], data)
        else:
            raise ValueError("Observed a path expected to fail")
        if "result" in data:
            break


def check(log, plan):
    observed = parse_result(log)
    events = iter(json.loads(line.removeprefix("OBSERVATION ")) for line in log.splitlines()
                  if line.startswith("OBSERVATION "))
    data = {"operator_steps": [], "carrier": [], "history": [],
            "all_wells": list(ALL_WELLS)}
    for phase in plan["phases"]:
        replay(phase["steps"], data, events)
        if "result" in data:
            break
    if next(events, None) is not None:
        raise ValueError("Unexpected observations after the final result")
    consistent = "result" in data and equal(observed, data["result"])
    report = {
        "result_consistent": consistent,
        "experiment_passed": observed.get("passed") if consistent else None,
        "result": observed,
        "errors": [] if consistent else ["RESULT differs from the replay of the saved plan"],
    }
    if not consistent:
        report["recomputed_result"] = data.get("result")
    return report
