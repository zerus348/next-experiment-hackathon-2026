"""Execute device actions with explicit plate occupancy and interlock checks."""

import math
from datetime import datetime, timezone

from prefect.input import RunInput
from unitelabs.sdk import get_logger

from shared.protocol.workcell_spec import HETTICH_POSITIONS, VSPIN_BUCKETS, validate_device_args
from shared.steps.hettich import (
    acknowledge_hettich_cycles, close_hettich, configure_hettich, open_hettich, position_rotor, spin_hettich,
)
from shared.steps.robot import home_robot, robot_transfer
from shared.steps.vspin import initialize_vspin, load_bucket, spin_vspin, unload_bucket
from shared.utils.operator_input import ask_operator


class TransferConfirmed(RunInput):
    confirmed: bool


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


async def move(action, plate, source, destination, args, data):
    cell = data["workcell"]
    placements = cell["placements"]
    require(placements.get(plate) == source, f"Plate {plate} is not at {source}")
    require(destination in {"BENCH", "OPERATOR"} or destination not in placements.values(),
            f"Destination is occupied: {destination}")
    if "READER" in (source, destination):
        require(data["carrier"] and data["carrier"][-1]["action"] == "extend", "Reader carrier is not extended")
    for station in (source, destination):
        if station in HETTICH_POSITIONS:
            require(cell.get("hettich_door_open") and cell.get("hettich_position") == int(station[-1]),
                    f"Hettich door does not expose {station}")
    if action == "robot_move":
        require(cell.get("robot_homed"), "Home the arm before moving plates")
        await robot_transfer(source, destination)
    elif action == "manual_move":
        answer = await ask_operator(args["prompt"], TransferConfirmed)
        require(answer.confirmed, "Operator did not confirm the plate transfer")
    elif action == "vspin_load":
        require(cell.get("vspin_initialized"), "VSpin must be initialized")
        await load_bucket(args["bucket"])
    else:
        require(cell.get("vspin_initialized"), "VSpin must be initialized")
        await unload_bucket(args["bucket"])
    placements[plate] = destination
    return {"plate": plate, "from": source, "to": destination, "at": datetime.now(timezone.utc).isoformat()}


async def perform_balanced_spin(settings):
    await configure_hettich(settings)
    acknowledged = False
    try:
        await spin_hettich()
    except Exception as error:
        # SDK 0.23 preserves the connector's defined error identifier.
        identifier = getattr(error, "identifier", "") or ""
        if identifier.rsplit("/", 1)[-1] != "MaxCyclesPassedError" and type(error).__name__ != "MaxCyclesPassedError":
            get_logger().error(f"Hettich spin failed; stopping without further device actions: {error}")
            raise
        get_logger().warning("Hettich rejected the start at its cycle limit; acknowledging and retrying once")
        await acknowledge_hettich_cycles()
        acknowledged = True
        await spin_hettich()
    return {
        "rcf": settings["target_rcf"], "runtime_s": settings["runtime"],
        "ramp": settings["ramp"], "brake": settings["brake"],
        "time_at_speed": settings["time_at_speed"], "brake_cutoff_speed": settings["brake_cutoff_speed"],
        "max_cycles_acknowledged": acknowledged,
    }


async def perform_device(action, args, data):
    validate_device_args(action, args)
    cell = data["workcell"]
    if action == "inventory":
        require("placements" not in cell, "Inventory can only be declared once")
        cell["placements"] = args["placements"].copy()
    elif action == "robot_home":
        await home_robot()
        cell["robot_homed"] = True
    elif action == "hettich_position":
        await position_rotor(args["position"])
        cell["hettich_position"] = args["position"]
    elif action == "hettich_open":
        require(cell.get("hettich_position") and not cell.get("hettich_door_open"), "Position the Hettich before opening")
        await open_hettich()
        cell["hettich_door_open"] = True
    elif action == "hettich_close":
        require(cell.get("hettich_door_open"), "Hettich door is already closed")
        await close_hettich()
        cell["hettich_door_open"] = False
    elif action == "hettich_spin":
        weights = (args["sample_plate_g"], args["counterweight_g"])
        require(all(type(weight) in (float, int) and math.isfinite(weight) and weight > 0 for weight in weights),
                "Provide valid measured weights before spinning")
        require(abs(weights[0] - weights[1]) <= args["max_difference_g"], "Hettich load is not balanced")
        require(not cell.get("hettich_door_open") and HETTICH_POSITIONS <= set(cell.get("placements", {}).values()),
                "Close the door and place plates in opposite Hettich positions")
        return await perform_balanced_spin(args["settings"])
    elif action == "vspin_initialize":
        await initialize_vspin()
        cell["vspin_initialized"] = True
    elif action == "vspin_spin":
        require(cell.get("vspin_initialized") and VSPIN_BUCKETS <= set(cell.get("placements", {}).values()),
                "VSpin requires two plates in opposite buckets")
        await spin_vspin(**args)
    else:
        if action in ("vspin_load", "vspin_unload"):
            source, destination = "VSPIN_LOADER", f"VSPIN_BUCKET_{args['bucket']}"
            if action == "vspin_unload":
                source, destination = destination, source
        else:
            source, destination = args["source"], args["destination"]
        entry = await move(action, args["plate"], source, destination, args, data)
        data["history"].append(entry)
        return entry
    return None
