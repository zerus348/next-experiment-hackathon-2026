"""Typed experiment plans and offline validation against the simulator capabilities."""

import math
from typing import Literal

from pydantic import BaseModel, ConfigDict


class PlanModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class LoadShaker(PlanModel):
    kind: Literal["load_shaker"]


class Mix(PlanModel):
    kind: Literal["mix"]
    rpm: int
    duration_s: int


class Load(PlanModel):
    kind: Literal["load_reader"]
    source: Literal["bench", "bioshake"]


class Read(PlanModel):
    kind: Literal["read_absorbance"]
    wavelength_nm: int
    wells: list[str]


class Unload(PlanModel):
    kind: Literal["unload_reader"]


class Criterion(PlanModel):
    metric: Literal["mean_od", "max_od"]
    operator: Literal["<", "<=", ">", ">=", "=="]
    target: float


class ExperimentPlan(PlanModel):
    title: str
    protocol: str
    initial_location: Literal["bench", "bioshake"]
    actions: list[LoadShaker | Mix | Load | Read | Unload]
    criteria: list[Criterion]
    threshold_od: float | None
    mean_wells: list[str] | None = None


class PlanningResponse(PlanModel):
    status: Literal["ready", "needs_input", "unsupported"]
    message: str
    plan: ExperimentPlan | None


WELLS = tuple(f"{row}{col}" for row in "ABCDEFGH" for col in range(1, 13))


def validate(plan: ExperimentPlan) -> Read:
    """Check instrument bounds and plate state before generating a workflow."""
    if not plan.title.strip() or not plan.protocol.strip():
        raise ValueError("The plan needs a title and protocol identifier")
    location = plan.initial_location
    actions = plan.actions
    if actions and isinstance(actions[0], LoadShaker):
        if location != "bench" or len(actions) < 2 or not isinstance(actions[1], Mix):
            raise ValueError("Loading the BioShake requires a plate on the bench and a following mix")
        location = "bioshake"
        actions = actions[1:]
    while actions and isinstance(actions[0], Mix):
        mix = actions[0]
        if location != "bioshake":
            raise ValueError("Place the plate on the BioShake before requesting mixing")
        if not 100 <= mix.rpm <= 2500 or not 1 <= mix.duration_s <= 999999:
            raise ValueError("Mix speed must be 100–2500 rpm and duration 1–999999 s")
        actions = actions[1:]
    if len(actions) != 3 or not (
        isinstance(actions[0], Load) and isinstance(actions[1], Read) and isinstance(actions[2], Unload)
    ):
        raise ValueError("Reader actions must be load, read and unload in order")
    load, read, _ = actions
    if load.source != location:
        raise ValueError("Reader load source does not match the initial plate location")
    if read.wavelength_nm != 492:
        raise ValueError(f"{read.wavelength_nm} nm is unsupported on the event reader (492 nm installed)")
    if not read.wells or len(set(read.wells)) != len(read.wells) or not set(read.wells) <= set(WELLS):
        raise ValueError("Provide unique wells in the A1–H12 plate layout")
    if plan.mean_wells is not None and (
        not plan.mean_wells or len(set(plan.mean_wells)) != len(plan.mean_wells)
        or not set(plan.mean_wells) <= set(read.wells)
    ):
        raise ValueError("Mean wells must be a nonempty, unique subset of the measured wells")
    if not plan.criteria:
        raise ValueError("Specify at least one expected outcome to check")
    values = [criterion.target for criterion in plan.criteria]
    if plan.threshold_od is not None:
        values.append(plan.threshold_od)
    if not all(math.isfinite(value) for value in values):
        raise ValueError("Acceptance thresholds must be finite")
    return read
