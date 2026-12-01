"""Execute validated protocol nodes from inside an SDK phase."""

import asyncio
import json
from datetime import datetime, timezone
from typing import Literal

from prefect.input import RunInput
from pydantic import create_model
from unitelabs.sdk import get_logger

from shared.protocol.values import evaluate
from shared.protocol.workcell import perform_device, require
from shared.protocol.workcell_spec import DEVICE_ACTIONS, WELL_IDS
from shared.steps.bioshake import mix_plate
from shared.steps.reader import extend_carrier, read_plate_absorbance, retract_carrier
from shared.utils.operator_input import ask_operator, operator_confirm

FORM_TYPES = {"text": str, "number": float, "boolean": bool}


async def perform(action, args, data):
    if action in DEVICE_ACTIONS:
        return await perform_device(action, args, data)
    if action == "confirm":
        asked = datetime.now(timezone.utc).isoformat()
        await operator_confirm(args["prompt"])
        result = {"confirmed": True}
        data["operator_steps"].append({
            "step": args["label"], "asked_at": asked,
            "answered_at": datetime.now(timezone.utc).isoformat(), "answer": result,
        })
        return result
    if action == "form":
        fields = {
            key: (Literal[tuple(spec)] if isinstance(spec, list) else FORM_TYPES[spec], ...)
            for key, spec in args["fields"].items()
        }
        form = create_model("OperatorForm", __base__=RunInput, **fields)
        asked = datetime.now(timezone.utc).isoformat()
        answer = await ask_operator(args["prompt"], form, description=args.get("description", args["prompt"]))
        result = {key: getattr(answer, key) for key in fields}
        require(result.get("confirmed") is not False, "Operator did not confirm the requested action")
        data["operator_steps"].append({
            "step": args["label"], "asked_at": asked,
            "answered_at": datetime.now(timezone.utc).isoformat(), "answer": result,
        })
        return result
    placements = data["workcell"].get("placements")
    if action == "mix":
        require(placements is None or "BIOSHAKE" in placements.values(), "No plate on the BioShake")
        return await mix_plate(**args)
    if action in ("extend", "retract"):
        await (extend_carrier if action == "extend" else retract_carrier)()
        data["carrier"].append({"action": action, "at": datetime.now(timezone.utc).isoformat()})
        return None
    if action == "read":
        require(placements is None or "READER" in placements.values(), "No plate on the reader")
        wells = args["wells"]
        if (
            not isinstance(wells, list) or not wells
            or any(not isinstance(well, str) or well not in WELL_IDS for well in wells)
            or len(wells) != len(set(wells))
        ):
            raise ValueError("Invalid runtime reader well selection")
        return await read_plate_absorbance(**args)
    if action == "wait":
        await asyncio.sleep(args["seconds"])
        return None
    if action == "log":
        getattr(get_logger(), args["level"])(args["message"])
        return {"level": args["level"], "message": args["message"]}
    if action in ("set", "append"):
        return args["value"]
    raise ValueError(f"Unknown action: {action}")


async def run_nodes(nodes, data):
    for node in nodes:
        if "action" in node:
            action = node["action"]
            args = evaluate(node.get("args", {}), data)
            value = await perform(action, args, data)
            if action not in ("set", "append"):
                event = {"action": action, "args": args, "output": value}
                if action in ("form", "confirm"):
                    event["audit"] = data["operator_steps"][-1]
                if action in ("extend", "retract"):
                    event["audit"] = data["carrier"][-1]
                get_logger().info("OBSERVATION " + json.dumps(event, allow_nan=False))
            if "save" in node:
                if action == "append":
                    data[node["save"]].append(value)
                else:
                    data[node["save"]] = value
        elif "if" in node:
            arm = "then" if evaluate(node["if"], data) else "else"
            await run_nodes(node.get(arm, []), data)
        elif "repeat" in node:
            for _ in range(node["repeat"]):
                await run_nodes(node["do"], data)
                if "result" in data or evaluate(node["until"], data):
                    break
        elif "finish" in node:
            require(not data["workcell"].get("hettich_door_open"), "Hettich door remains open")
            data["result"] = evaluate(node["finish"], data)
        else:
            raise RuntimeError("Protocol stopped because the required operator or device state was not confirmed")
        if "result" in data:
            break
    return data
