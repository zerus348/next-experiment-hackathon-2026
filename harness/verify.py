"""Independently verify the Level 1 result from a UniteLabs run log."""

import argparse
import json
import math
import re
from pathlib import Path
from statistics import mean

CONTRACT = Path(__file__).parent / "contracts" / "wash-check.json"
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


def verify(text: str, contract: dict) -> dict:
    results = RESULT_LINE.findall(text)
    if len(results) != 1:
        raise ValueError(f"Expected one RESULT line, found {len(results)}")
    result = json.loads(results[0], object_pairs_hook=unique_object)
    if not isinstance(result, dict):
        raise ValueError("RESULT must be a JSON object")
    if result.get("protocol") != contract["protocol"]:
        raise ValueError("Unexpected protocol")
    if result.get("wavelength_nm") != contract["wavelength_nm"]:
        raise ValueError("Unexpected wavelength")
    plate = result.get("plate")
    if not isinstance(plate, str) or not plate.strip():
        raise ValueError("Missing plate barcode")

    expected = {
        f"{row}{col}"
        for row in contract["well_rows"]
        for col in range(1, contract["well_columns"] + 1)
    }
    readings = result.get("readings")
    if not isinstance(readings, dict) or readings.keys() != expected:
        raise ValueError("Well IDs do not match the expected plate layout")
    if not all(map(finite_number, readings.values())):
        raise ValueError("Well readings must be finite numbers")

    threshold = contract["blank_threshold_od"]
    average = mean(readings.values())
    flagged = sorted(well for well, od in readings.items() if od > threshold)
    blank_passed = not flagged
    errors = []
    reported_average = result.get("mean")
    if not finite_number(reported_average) or not math.isclose(reported_average, average, rel_tol=1e-4):
        errors.append("Reported mean differs from the recomputed mean")
    reported_flags = result.get("above_threshold")
    if (
        not isinstance(reported_flags, list)
        or not all(isinstance(well, str) for well in reported_flags)
        or sorted(reported_flags) != flagged
    ):
        errors.append("Reported wells above threshold differ from the recomputed list")
    if result.get("passed") is not blank_passed:
        errors.append("Reported passed flag differs from the recomputed outcome")

    return {
        "result_consistent": not errors,
        "blank_passed": blank_passed,
        "plate": plate,
        "wavelength_nm": contract["wavelength_nm"],
        "well_count": len(readings),
        "blank_threshold_od": threshold,
        "mean": average,
        "above_threshold": flagged,
        "errors": errors,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    args = parser.parse_args()
    try:
        report = verify(args.log.read_text(), json.loads(CONTRACT.read_text()))
    except (OSError, ValueError) as error:
        report = {"result_consistent": False, "blank_passed": None, "errors": [str(error)]}
    print(json.dumps(report, indent=2))
    return 0 if report["result_consistent"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
