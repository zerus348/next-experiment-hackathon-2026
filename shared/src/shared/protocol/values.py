"""Evaluate the closed set of expressions that connect protocol actions."""

from operator import add, eq, ge, gt, le, lt, ne, sub
from statistics import mean

from .analysis import average_reads, blank_correct, linear_fit, quantify, relative_difference_pct

ANALYSIS = {
    "relative_difference_pct": (relative_difference_pct, 3),
    "average_reads": (average_reads, 2),
    "blank_correct": (blank_correct, 2),
    "linear_fit": (linear_fit, 2),
    "quantify": (quantify, 6),
}

BINARY = {"eq": eq, "ne": ne, "lt": lt, "le": le, "gt": gt, "ge": ge, "add": add, "sub": sub}


def evaluate(value, data):
    if isinstance(value, list):
        return [evaluate(entry, data) for entry in value]
    if not isinstance(value, dict):
        return value
    if "$ref" in value:
        root, *path = value["$ref"].split(".")
        result = data[root]
        for key in path:
            result = result[key]
        return result
    if "$fn" in value:
        args = evaluate(value["args"], data)
        match value["$fn"]:
            case name if name in ANALYSIS:
                return ANALYSIS[name][0](*args)
            case name if name in BINARY:
                if name in {"lt", "le", "gt", "ge"} and None in args:
                    return False
                return BINARY[name](*args)
            case "not":
                return not args[0]
            case "abs":
                return abs(args[0])
            case "mean":
                readings, *wells = args
                return mean(readings[key] for key in wells[0]) if wells else mean(readings.values())
            case "above":
                return [well for well, od in args[0].items() if od > args[1]]
            case "empty":
                return not args[0]
            case "coalesce":
                return next((arg for arg in args if arg is not None), None)
            case name:
                raise ValueError(f"Unknown expression: {name}")
    return {key: evaluate(entry, data) for key, entry in value.items()}
