"""PF400 plate transport workflow steps."""

from prefect.cache_policies import NONE
from unitelabs.sdk import step

from . import _helpers as h


@step(name="Home the workcell arm", cache_policy=NONE)
async def home_robot() -> None:
    await h.home()


@step(name="Move plate between workcell stations", cache_policy=NONE)
async def robot_transfer(source: str, destination: str) -> None:
    await h.transfer(source, destination)
