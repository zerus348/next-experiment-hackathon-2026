"""Check static plate placement and device state on each reachable plan path."""

from copy import deepcopy

from shared.protocol.workcell_spec import HETTICH_POSITIONS, VSPIN_BUCKETS


def require(condition, message):
    if not condition:
        raise ValueError(message)


def update(action, args, state):
    plates = state.get("placements")
    if action == "inventory":
        require(plates is None, "Inventory must be declared only once")
        state["placements"] = args["placements"].copy()
    elif action == "hettich_position":
        state["position"] = args["position"]
    elif action == "hettich_open":
        require(state.get("position") and not state.get("door"), "Position the Hettich before opening it")
        state["door"] = True
    elif action == "hettich_close":
        require(state.get("door"), "Cannot close a Hettich door that is already closed")
        state["door"] = False
    elif action == "hettich_spin":
        require(plates is not None and not state.get("door") and HETTICH_POSITIONS <= set(plates.values()),
                "Hettich spin needs a closed door and plates in both positions")
    elif action == "robot_home":
        state["homed"] = True
    elif action == "vspin_initialize":
        state["vspin"] = True
    elif action == "vspin_spin":
        require(plates is not None and state.get("vspin") and VSPIN_BUCKETS <= set(plates.values()),
                "Spin requires an initialized VSpin and plates in both buckets")
    elif action in ("extend", "retract"):
        state["extended"] = action == "extend"
    elif action in ("mix", "read") and plates is not None:
        location = "BIOSHAKE" if action == "mix" else "READER"
        require(location in plates.values(), f"{action} needs a plate on {location}")
    elif action in ("robot_move", "manual_move", "vspin_load", "vspin_unload"):
        if action in ("robot_move", "manual_move"):
            source, destination = args["source"], args["destination"]
        else:
            require(state.get("vspin"), "Initialize VSpin before moving a plate into or out of a bucket")
            source, destination = "VSPIN_LOADER", f"VSPIN_BUCKET_{args['bucket']}"
            if action == "vspin_unload":
                source, destination = destination, source
        if action == "robot_move":
            require(state.get("homed"), "Home the arm before its first transfer")
        require(plates is not None and plates.get(args["plate"]) == source,
                f"Planned source {source} does not contain plate {args['plate']}")
        require(destination in ("BENCH", "OPERATOR") or destination not in plates.values(),
                f"Planned destination is occupied: {destination}")
        if "READER" in (source, destination):
            require(state.get("extended"), "Extend the reader carrier before transferring a plate")
        for station in (source, destination):
            if station in HETTICH_POSITIONS:
                require(state.get("door") and state.get("position") == int(station[-1]),
                        f"Open the Hettich door at {station} before transferring its plate")
        plates[args["plate"]] = destination
    return state


def paths(nodes, inputs):
    states = inputs
    for node in nodes:
        following = []
        for state in states:
            if "action" in node:
                following.append(update(node["action"], node.get("args", {}), state))
            elif "if" in node:
                following.extend(paths(node["then"], [deepcopy(state)]))
                following.extend(paths(node.get("else", []), [state]))
            elif "repeat" in node:
                repeated = paths(node["do"], [deepcopy(state)])
                require(all(after == state for after in repeated),
                        "Repeat bodies must preserve device and plate state")
                following.extend(repeated)
            elif "finish" in node:
                require(not state.get("door"), "A finished run must close the Hettich door")
        states = []
        for state in following:
            if state not in states:
                states.append(state)
        if len(states) > 64:
            raise ValueError("Too many distinct device states at a branch")
    return states


def validate_cell(plan):
    states = [{}]
    for phase in plan["phases"]:
        states = paths(phase["steps"], states)
