"""VSpin workflow steps."""

from prefect.cache_policies import NONE
from unitelabs.sdk import step

from . import _helpers as h


@step(name="Initialize VSpin and Access2", cache_policy=NONE)
async def initialize_vspin() -> None:
    await h.initialize()


@step(name="Load VSpin bucket", cache_policy=NONE)
async def load_bucket(bucket: int) -> None:
    await h.load(bucket)


@step(name="Unload VSpin bucket", cache_policy=NONE)
async def unload_bucket(bucket: int) -> None:
    await h.unload(bucket)


@step(name="Spin on VSpin", cache_policy=NONE)
async def spin_vspin(speed: int, duration: int, acceleration: float, deceleration: float) -> None:
    await h.spin(speed, duration, acceleration, deceleration)
