"""Evaluate the saved experiment plan against the result emitted by its run."""

import math
import operator
from statistics import mean

from harness.plan import ExperimentPlan, validate
from harness.result_log import finite_number, parse_result

COMPARE = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge, "==": operator.eq}


def check_result(log: str, plan: ExperimentPlan) -> dict:
    read = validate(plan)
    result = parse_result(log)
    if result.get("protocol") != plan.protocol or result.get("wavelength_nm") != read.wavelength_nm:
        raise ValueError("RESULT protocol or wavelength differs from the saved plan")
    barcode = result.get("plate")
    if not isinstance(barcode, str) or not barcode.strip():
        raise ValueError("RESULT is missing a barcode")
    readings = result.get("readings")
    if not isinstance(readings, dict) or readings.keys() != set(read.wells):
        raise ValueError("Measured wells differ from the saved plan")
    if not all(map(finite_number, readings.values())):
        raise ValueError("Readings must all be finite numbers")

    mean_wells = plan.mean_wells or read.wells
    metrics = {"mean_od": mean(readings[well] for well in mean_wells), "max_od": max(readings.values())}
    checks = [
        {
            **rule.model_dump(),
            "observed": metrics[rule.metric],
            "passed": COMPARE[rule.operator](metrics[rule.metric], rule.target),
        }
        for rule in plan.criteria
    ]
    errors = []
    for field in ("mean", "max"):
        value = result.get(field)
        if not finite_number(value) or not math.isclose(value, metrics[f"{field}_od"], rel_tol=1e-4):
            errors.append(f"Reported {field} differs from measured readings")
    passed = all(check["passed"] for check in checks)
    if result.get("passed") is not passed:
        errors.append("Reported passed flag differs from the recomputed outcome")
    flagged = None
    if plan.threshold_od is not None:
        flagged = sorted(well for well, od in readings.items() if od > plan.threshold_od)
        reported = result.get("above_threshold")
        if not isinstance(reported, list) or not all(isinstance(well, str) for well in reported):
            errors.append("Reported threshold exceedances must be a list of wells")
        elif sorted(reported) != flagged:
            errors.append("Reported threshold exceedances differ from measured readings")
    return {
        "result_consistent": not errors,
        "experiment_passed": passed,
        "plate": barcode,
        "wavelength_nm": read.wavelength_nm,
        "wells": read.wells,
        "mean_wells": mean_wells,
        "metrics": metrics,
        "criteria": checks,
        "above_threshold": flagged,
        "errors": errors,
    }
