"""Parse one structured result from a run log."""

import json
import math
import re

RESULT_LINE = re.compile(r"^(?:\d{2}:\d{2}:\d{2}Z\s+)?RESULT (.+)$", re.MULTILINE)


def unique_object(pairs: list[tuple]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def finite_number(value: object) -> bool:
    try:
        return type(value) in (float, int) and math.isfinite(value)
    except OverflowError:
        return False


def parse_result(text: str) -> dict:
    results = RESULT_LINE.findall(text)
    if len(results) != 1:
        raise ValueError(f"Expected one RESULT line, found {len(results)}")
    result = json.loads(results[0], object_pairs_hook=unique_object)
    if not isinstance(result, dict):
        raise ValueError("RESULT must be a JSON object")
    return result
