"""Reusable, deterministic operations for prepared-plate optical data."""

from statistics import mean, stdev


def relative_difference_pct(first, second, wells):
    differences = []
    for well in wells:
        average = (first[well] + second[well]) / 2
        if average == 0:
            return None
        differences.append(abs(first[well] - second[well]) / average * 100)
    return mean(differences)


def average_reads(first, second):
    if first.keys() != second.keys():
        raise ValueError("Both reads must use the same wells")
    return {well: (od + second[well]) / 2 for well, od in first.items()}


def blank_correct(readings, blank):
    return {well: od - blank for well, od in readings.items()}


def linear_fit(readings, concentrations):
    points = [(expected, readings[well]) for well, expected in concentrations.items()]
    x_mean = mean(x for x, _ in points)
    y_mean = mean(y for _, y in points)
    variance = sum((x - x_mean) ** 2 for x, _ in points)
    if variance == 0:
        raise ValueError("Standards must include different concentrations")
    slope = sum((x - x_mean) * (y - y_mean) for x, y in points) / variance
    intercept = y_mean - slope * x_mean
    total = sum((y - y_mean) ** 2 for _, y in points)
    residual = sum((y - (slope * x + intercept)) ** 2 for x, y in points)
    return {"slope": slope, "intercept": intercept, "r2": 1 - residual / total if total else None}


def quantify(readings, fit, mapping, lower, upper, max_cv):
    output = {}
    for sample, wells in mapping.items():
        values = [(readings[well] - fit["intercept"]) / fit["slope"] for well in wells] if fit["slope"] else []
        average = mean(values) if values else None
        cv = stdev(values) / average * 100 if len(values) > 1 and average else None
        flags = []
        if average is not None and average < lower:
            flags.append("below")
        if average is not None and average > upper:
            flags.append("above")
        if cv is not None and cv > max_cv:
            flags.append("cv")
        output[sample] = {"conc_ng_ml": average, "cv_pct": cv, "flags": flags}
    return output
