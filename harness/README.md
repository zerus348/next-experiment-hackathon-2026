# Standalone experiment harness

Run from the repository root with Python 3.12+, uv, the event OpenAI key and the
team's UniteLabs credentials in a local `.env`. This CLI calls the OpenAI
Responses API directly. Set `OPENAI_MODEL` or pass `--model` to select a model
with Structured Outputs support. The default is `gpt-5-mini`.

## Run an experiment

```sh
uv run harness/lab.py prepare - <<'REQUEST'
Read the inert optical check plate from the bench at 492 nm. Read only A1, A2
and A3. I expect the mean optical density below 0.002 OD.
REQUEST

uv run harness/lab.py run <job-id>
uv run harness/lab.py resume <job-id> --data '{"barcode":"P-0042"}'
uv run harness/lab.py resume <job-id> --data '{"confirmed":true}'
uv run harness/lab.py status <job-id>
```

You can replace `-` with a text or Markdown path. Review the printed plan
before running. When the workflow pauses, perform the indicated action before
sending the input. If the CLI is interrupted, `run <job-id>` follows the saved
run. If the start request had an ambiguous outcome, it searches the platform
for the original run name and never submits a duplicate.

The first catalog handles a single prepared plate initially on the bench or
BioShake, optional mixing with manual loading if needed, a manual transfer, one read of selected wells at
492 nm and manual removal. Supported acceptance rules compare the mean or
maximum optical density against numerical targets. Unsupported operations
and parameters are reported during planning. When required data is missing,
include the answer in the request and call `prepare` again.

## Evidence and benchmark use

Each job saves its request, planner response, validated plan with acceptance
criteria, workflow and run identifiers, logs, report and token usage.
The job directory is `.lab-runs/<job-id>`; the generated workflow package is
`w00-experiment-<job-id>/`. Git ignores both. `report.json` distinguishes the
platform status, result consistency and the criterion verdict. A consistent
result that fails the experiment criterion is a successful verification.

For a scored level, a fresh checkout can use `prepare path.md --level 1
--key-owner "Participant Name"` to set the required platform display name and
usage metadata. Review and include only the generated package and the
credential-free evidence required by JUDGING.md when preparing a submission.
Any preexisting package with the same level display name must be handled before
generation.
