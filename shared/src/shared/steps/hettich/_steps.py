"""Hettich atomic workflow steps."""

from prefect.cache_policies import NONE
from unitelabs.sdk import step

from . import _helpers as h


@step(name="Position Hettich rotor", cache_policy=NONE)
async def position_rotor(position: int) -> None:
    await h.select_position(position)


@step(name="Open Hettich door", cache_policy=NONE)
async def open_hettich() -> None:
    await h.open_door()


@step(name="Close Hettich door", cache_policy=NONE)
async def close_hettich() -> None:
    await h.close_door()


@step(name="Configure Hettich spin", cache_policy=NONE)
async def configure_hettich(settings: dict) -> None:
    await h.configure_spin(settings)


@step(name="Spin on Hettich", cache_policy=NONE)
async def spin_hettich() -> None:
    await h.start_spin()


@step(name="Acknowledge Hettich cycle counter", cache_policy=NONE)
async def acknowledge_hettich_cycles() -> None:
    await h.acknowledge_cycles()
