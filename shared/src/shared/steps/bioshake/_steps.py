"""Atomic plate mixing."""

from prefect.cache_policies import NONE
from unitelabs.sdk import get_logger, step

from ._helpers import get_shaker, release_clamp, secure_clamp, shake


@step(name="Mix plate on BioShake", cache_policy=NONE)
async def mix_plate(rpm: int, duration_s: int) -> None:
    shaker = await get_shaker()
    get_logger().info(f"Mixing plate at {rpm} rpm for {duration_s} s")
    await secure_clamp(shaker)
    try:
        await shake(shaker, rpm, duration_s)
    finally:
        await release_clamp(shaker)
    get_logger().info("Mix complete and clamp released")
