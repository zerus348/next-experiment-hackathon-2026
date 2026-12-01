"""Render validated plans into standalone UniteLabs workflow packages."""

import ast
import json
import re
from pathlib import Path

from harness.plan import ExperimentPlan, LoadShaker, Mix, validate

PYPROJECT = """[project]
name = {slug}
version = "0.1.0"
description = "Generated experiment workflow"
requires-python = ">=3.12"
dependencies = ["shared", "unitelabs-sdk[automate]~=0.23.0"]

[project.scripts]
workflow = "{package}.__main__:main"

[tool.unitelabs.workflow]
display_name = {display_name}
entrypoint = "workflow.py:experiment_flow"
tags = []

[[tool.uv.index]]
name = "unitelabs"
url = "https://gitlab.com/api/v4/groups/1009252/-/packages/pypi/simple"
authenticate = "auto"

[tool.uv.sources]
shared = {{ path = "../shared", editable = true }}
unitelabs-sdk = {{ index = "unitelabs" }}

[build-system]
requires = ["uv_build>=0.4,<0.10"]
build-backend = "uv_build"
"""

READ_PHASE = '''"""Load, read and return the plate."""

from statistics import mean

from prefect.input import RunInput
from unitelabs.sdk import phase

from shared.steps.reader import extend_carrier, read_plate_absorbance, retract_carrier
from shared.utils.operator_input import ask_operator, operator_confirm
from shared.utils.optical_result import criterion_matches

WELLS = {wells!r}
MEAN_WELLS = {mean_wells!r}
WAVELENGTH_NM = {wavelength}
CRITERIA = {criteria!r}
THRESHOLD_OD = {threshold!r}


class PlateLoaded(RunInput):
    barcode: str


@phase(name="{number:02}: Read and return plate")
async def phase_read() -> dict:
    await extend_carrier()
    answer = await ask_operator({load_prompt!r}, PlateLoaded)
    await retract_carrier()
    try:
        readings = await read_plate_absorbance(WELLS, WAVELENGTH_NM)
    finally:
        await extend_carrier()
        await operator_confirm(
            f"Remove plate {{answer.barcode}} from the extended reader carrier and confirm it is empty."
        )
        await retract_carrier()

    metrics = {{"mean_od": mean(readings[well] for well in MEAN_WELLS), "max_od": max(readings.values())}}
    result = {{
        "plate": answer.barcode,
        "protocol": {protocol!r},
        "wavelength_nm": WAVELENGTH_NM,
        "readings": readings,
        "mean": metrics["mean_od"],
        "max": metrics["max_od"],
        "passed": all(criterion_matches(rule, metrics) for rule in CRITERIA),
    }}
    if THRESHOLD_OD is not None:
        result["above_threshold"] = [well for well in WELLS if readings[well] > THRESHOLD_OD]
    return result
'''


def generate(root: Path, slug: str, display_name: str, plan: ExperimentPlan) -> Path:
    if not re.fullmatch(r"w[0-9]{2}-[a-z0-9]+(?:-[a-z0-9]+)*", slug):
        raise ValueError("Invalid generated workflow slug")
    read = validate(plan)
    package = slug.replace("-", "_")
    load_shaker = isinstance(plan.actions[0], LoadShaker)
    mixes = [action for action in plan.actions if isinstance(action, Mix)]
    has_mix = bool(mixes)
    phase_number = 2 if has_mix else 1
    read_module = f"phase_{phase_number:02}_read"
    source = "the BioShake" if load_shaker or plan.initial_location == "bioshake" else "the bench"
    files = {
        "__init__.py": '"""Generated experiment workflow."""\n',
        "__main__.py": (
            "import asyncio\n\nfrom .workflow import experiment_flow\n\n\n"
            "def main() -> None:\n    asyncio.run(experiment_flow())\n"
        ),
        f"{read_module}.py": READ_PHASE.format(
            wells=read.wells, mean_wells=plan.mean_wells or read.wells, wavelength=read.wavelength_nm,
            criteria=[rule.model_dump() for rule in plan.criteria],
            threshold=plan.threshold_od, protocol=plan.protocol, number=phase_number,
            load_prompt=f"Move the plate from {source} to the extended reader carrier. "
                        "Orient A1 at the back left and enter the plate barcode.",
        ),
    }
    if has_mix:
        operator_import = "from shared.utils.operator_input import operator_confirm\n" if load_shaker else ""
        load_call = (
            '    await operator_confirm("Move the plate from the bench onto the BioShake and confirm it is seated.")\n'
            if load_shaker else ""
        )
        mix_steps = "".join(
            f"    await mix_plate(rpm={mix.rpm}, duration_s={mix.duration_s})\n" for mix in mixes
        )
        files["phase_01_mix.py"] = (
            "from unitelabs.sdk import phase\n\nfrom shared.steps.bioshake import mix_plate\n"
            f"{operator_import}\n\n"
            '@phase(name="01: Mix plate")\nasync def phase_mix() -> None:\n'
            f"{load_call}{mix_steps}"
        )
    mix_import = "from .phase_01_mix import phase_mix\n" if has_mix else ""
    mix_call = "    await phase_mix()\n" if has_mix else ""
    files["workflow.py"] = (
        "import json\n\nfrom unitelabs.sdk import get_logger, workflow\n\n"
        f"{mix_import}from .{read_module} import phase_read\n\n\n"
        f"@workflow(name={display_name!r})\nasync def experiment_flow() -> None:\n"
        f"    get_logger().info('Starting experiment')\n{mix_call}    result = await phase_read()\n"
        '    get_logger().info("RESULT " + json.dumps(result, allow_nan=False))\n'
    )
    for name, contents in files.items():
        ast.parse(contents, filename=name)
    workflow = root / slug
    destination = workflow / "src" / package
    workflow.mkdir()
    destination.mkdir(parents=True)
    (workflow / "pyproject.toml").write_text(
        PYPROJECT.format(slug=json.dumps(slug), package=package, display_name=json.dumps(display_name))
    )
    for name, contents in files.items():
        (destination / name).write_text(contents)
    return workflow
