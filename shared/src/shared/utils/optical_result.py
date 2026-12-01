"""Compare measured optical density against a structured acceptance criterion."""

from operator import eq, ge, gt, le, lt

COMPARATORS = {"<": lt, "<=": le, ">": gt, ">=": ge, "==": eq}


def criterion_matches(rule: dict, metrics: dict[str, float]) -> bool:
    return COMPARATORS[rule["operator"]](metrics[rule["metric"]], rule["target"])
