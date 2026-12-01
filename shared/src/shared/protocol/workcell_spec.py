"""Device action names, hardware limits and location identifiers."""

import math

ALL_WELLS = tuple(f"{row}{column}" for row in "ABCDEFGH" for column in range(1, 13))
WELL_IDS = frozenset(ALL_WELLS)

ROBOT_STATIONS = {"IN_1", "IN_2", "OUT_1", "OUT_2", "BIOSHAKE", "READER", "VSPIN_LOADER"}
HETTICH_POSITIONS = {"HETTICH_POSITION_1", "HETTICH_POSITION_2"}
VSPIN_BUCKETS = {"VSPIN_BUCKET_1", "VSPIN_BUCKET_2"}
LOCATIONS = ROBOT_STATIONS | HETTICH_POSITIONS | VSPIN_BUCKETS | {"BENCH", "OPERATOR"}
HETTICH_SETTINGS = {
    "rcf_mode", "target_rcf", "target_speed", "runtime", "ramp", "brake", "brake_cutoff_speed", "time_at_speed",
}

DEVICE_ACTIONS = {
    "inventory": {"placements"},
    "manual_move": {"plate", "source", "destination", "prompt"},
    "robot_home": set(),
    "robot_move": {"plate", "source", "destination"},
    "hettich_position": {"position"},
    "hettich_open": set(),
    "hettich_close": set(),
    "hettich_spin": {"settings", "sample_plate_g", "counterweight_g", "max_difference_g"},
    "vspin_initialize": set(),
    "vspin_load": {"plate", "bucket"},
    "vspin_unload": {"plate", "bucket"},
    "vspin_spin": {"speed", "duration", "acceleration", "deceleration"},
}


def validate_device_args(action, args):
    if action == "inventory":
        placements = args["placements"]
        if not isinstance(placements, dict) or not placements or any(
            not plate or location not in LOCATIONS for plate, location in placements.items()
        ):
            raise ValueError("Inventory requires plate identifiers and known locations")
        exclusive = [v for v in placements.values() if v not in {"BENCH", "OPERATOR"}]
        if len(set(exclusive)) != len(exclusive):
            raise ValueError("Two plates cannot share the same device position")
    if action in ("manual_move", "robot_move"):
        allowed = ROBOT_STATIONS if action == "robot_move" else LOCATIONS - VSPIN_BUCKETS
        if not isinstance(args["plate"], str) or args["source"] not in allowed or args["destination"] not in allowed:
            raise ValueError("Plate moves require literal plate IDs and supported locations")
        if args["source"] == args["destination"]:
            raise ValueError("Move source and destination must differ")
        if action == "manual_move" and (not isinstance(args["prompt"], str) or not args["prompt"].strip()):
            raise ValueError("Manual moves must explain the move to the operator")
    if action == "hettich_position" and (type(args["position"]) is not int or args["position"] not in (1, 2)):
        raise ValueError("Hettich position must be 1 or 2")
    if action in ("vspin_load", "vspin_unload") and (
        type(args["bucket"]) is not int or args["bucket"] not in (1, 2) or not isinstance(args["plate"], str)
    ):
        raise ValueError("VSpin movement requires a plate ID and bucket 1 or 2")
    if action == "vspin_spin":
        if type(args["speed"]) is not int or not 1 <= args["speed"] <= 1875:
            raise ValueError("VSpin speed must be from 1 to 1875 rpm")
        if type(args["duration"]) is not int or args["duration"] < 1:
            raise ValueError("VSpin duration must be positive")
        if any(type(args[key]) not in (int, float) or not 0 < args[key] <= 1 for key in ("acceleration", "deceleration")):
            raise ValueError("VSpin acceleration and deceleration must be in (0, 1]")
    if action == "hettich_spin":
        settings = args["settings"]
        if not isinstance(settings, dict) or settings.keys() != HETTICH_SETTINGS:
            raise ValueError("Hettich spin requires every supported setting")
        ranges = {"target_rcf": (1, 4615), "target_speed": (50, 6300), "runtime": (1, 59999),
                  "ramp": (1, 9), "brake": (1, 9), "brake_cutoff_speed": (50, 6300)}
        if any(type(settings[key]) is not int or not lo <= settings[key] <= hi for key, (lo, hi) in ranges.items()):
            raise ValueError("Hettich settings are outside allowed bounds")
        if settings["brake_cutoff_speed"] > settings["target_speed"] or any(
            type(settings[key]) is not bool for key in ("rcf_mode", "time_at_speed")
        ):
            raise ValueError("Invalid Hettich brake cutoff or mode")
        threshold = args["max_difference_g"]
        if type(threshold) not in (int, float) or not math.isfinite(threshold) or threshold <= 0:
            raise ValueError("Hettich balance tolerance must be finite and positive")
