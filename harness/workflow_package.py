"""Write an installable UniteLabs workflow package."""

import ast
import json
from pathlib import Path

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

def write_workflow_package(root: Path, slug: str, display_name: str, files: dict[str, str]) -> Path:
    package = slug.replace("-", "_")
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
