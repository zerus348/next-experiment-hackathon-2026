"""Carrier movement and absorbance measurements."""

import math

from prefect.cache_policies import NONE
from unitelabs.sdk import get_logger, step

from ._helpers import extend, get_reader, read_absorbance, retract


@step(name="Extend reader carrier", cache_policy=NONE)
async def extend_carrier() -> None:
    get_logger().info("Extending reader carrier")
    await extend(await get_reader())


@step(name="Retract reader carrier", cache_policy=NONE)
async def retract_carrier() -> None:
    get_logger().info("Retracting reader carrier")
    await retract(await get_reader())


@step(name="Read plate absorbance", cache_policy=NONE)
async def read_plate_absorbance(wells: list[str], wavelength_nm: int) -> dict[str, float]:
    get_logger().info(f"Reading {len(wells)} wells at {wavelength_nm} nm")
    raw = await read_absorbance(await get_reader(), wells, wavelength_nm)
    pairs = list(zip(raw["WellIds"], raw["Absorbances"], strict=True))
    readings = dict(pairs)
    if len(pairs) != len(wells) or readings.keys() != set(wells):
        raise ValueError("Reader returned unexpected well IDs")
    if raw["Wavelength"] != wavelength_nm or not all(math.isfinite(od) for od in readings.values()):
        raise ValueError("Reader returned an unexpected wavelength or non-finite readings")
    return readings
