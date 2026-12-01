# Standalone experiment agent

Give the agent a text or Markdown experiment description. It uses the OpenAI
Responses API to plan the experiment, generates a UniteLabs workflow from
validated device steps, runs it on the team's simulator, and checks the
recorded result against the criteria saved before the run. Codex CLI is
optional for development and is not a runtime dependency.

## Setup

From the repository root, install [uv](https://docs.astral.sh/uv/) and make sure
Python 3.12 or later is available. Then create the local configuration:

```sh
test -f .env || cp .env.example .env
```

Set `TEAM_NAME` and `DEVICE_SET` to your team assignment, `CLIENT_SECRET` to
the event platform secret, and `OPENAI_API_KEY` to your event key. The template
contains the platform and authentication URLs. Keep `.env` local. The agent
defaults to `gpt-6-luna`. Use `--model` or `OPENAI_MODEL` to select another model
that supports Structured Outputs.

## Describe and prepare an experiment

Give the agent the initial plate location, device actions and parameters, the
wells to measure, and an acceptance criterion. Pass an existing file or use
`-` to read from stdin. For example:

```sh
uv run harness/lab.py prepare - <<'REQUEST'
An optical check plate is on the bench. Read wells A1, A2 and A3 at 492 nm.
The mean optical density should be below 0.002 OD.
REQUEST
```

For the full Wash Check protocol, use the Markdown file. The demo display
name keeps the existing benchmark deployment distinct:

```sh
uv run harness/lab.py prepare challenges/level-1-wash-check.md \
  --display-name "Wash check demo"
```

Copy the job ID printed by `prepare` and review the saved plan. If the planner
prints `needs_input`, add the requested detail to the description and prepare
again. An `unsupported` response means the request is outside the current
device catalog and has no deployable plan.


To plan and run interactively in one terminal session, use:

```sh
uv run harness/lab.py execute challenges/level-1-wash-check.md --display-name "Wash check CLI demo"
```

The agent shows the plan and acceptance criteria, starts the run, and asks for
the barcode or confirmation at each operator pause. Press Enter on an empty
prompt to leave the saved run paused.

## Start and resume the run

Set `JOB` to the ID you copied, then start the workflow:

```sh
JOB='replace-with-the-job-id'
uv run harness/lab.py run "$JOB"
```

The CLI deploys the generated package using the event deployment script, saves
the platform run ID and follows the run. Whenever it pauses, perform the
operator action shown in the prompt and submit the indicated fields. Use each
command only at the corresponding pause:

```sh
# Transfer to the reader and enter the plate barcode
uv run harness/lab.py resume "$JOB" --data '{"barcode":"P-0042"}'

# Confirm a requested action, such as loading the BioShake or removing the plate
uv run harness/lab.py resume "$JOB" --data '{"confirmed":true}'
```

The Wash Check example starts on the bench, so its first pause asks you to
confirm loading the BioShake. Barcode entry and removal follow. Exit code 3
means the job is waiting for operator input. After a terminal or CLI
interruption, use `status "$JOB"` to inspect it or `run "$JOB"` to follow the
existing run. If a start request had an ambiguous outcome, the CLI searches
for the original run name before proceeding.

## Read the result

Look in `.lab-runs/<job-id>/` for the request, `plan.json`, `state.json`,
`run.log`, `report.json`, and `usage.json`. The generated workflow is in
`w00-experiment-<job-id>/`. Both output locations are ignored by Git.

- `run_status` records technical completion on UniteLabs.
- `result_consistent` says whether the log matches the plan and the
  independently recomputed values.
- `experiment_passed` says whether the measured outcome met the criterion.

For example, the Wash Check run can complete with a consistent result and
still fail the blank criterion when a well exceeds 0.005 OD.

## Supported experiments

The catalog supports one prepared optical plate, manual plate transfers,
consecutive timed BioShake mixes, one full or partial reader measurement at
492 nm, and comparisons against the mean or maximum optical density. A
request may specify a subset of measured wells for the reported mean. A
per-well blank limit applies across all measured wells.

For an eligible benchmark run, use a fresh checkout without a pre-generated
workflow of the same level. Pass `--level 1 --key-owner "Participant Name"` to
`prepare` to set the required display name and usage metadata. See
[JUDGING.md](../JUDGING.md) for what to include in the submission.
