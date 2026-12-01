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
that supports JSON mode in the Responses API.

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

Copy the job ID printed by `prepare` and review the saved plan. If the planner
prints `needs_input`, add the requested detail to the description and prepare
again. An `unsupported` response means the request is outside the current
device catalog and has no deployable plan.


To plan and run interactively in one terminal session, use:

```sh
uv run harness/lab.py execute experiment.md --display-name "Optical check demo"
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

The first pause depends on the experiment description and the generated plan.
Exit code 3 means the job is waiting for operator input. After a terminal or CLI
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

The run can complete with a consistent result and still fail an acceptance
criterion specified in the experiment description.

## Supported experiments

The planner assembles reusable operations into named phases. Plans support
typed operator forms, branching on values, bounded repetitions, waits and
structured result objects built from named outputs. The validator checks
reader carrier state, workcell occupancy and centrifuge interlocks before
deployment. A protocol review checks the validated plan against the request.
The planner can ask for clarification or return unsupported when a request
falls outside the capability catalog.

The catalog combines BioShake mixes, manual plate transfers, reader
measurements at 492 nm, prepared-plate analysis, Hettich, VSpin with Access2,
and PF400 transfers between supported teach points. The compiled workflow
uses the team's simulator devices. It records observations that the harness
replays to verify the final result.

Use `--display-name` to choose the workflow name shown on the platform and
`--key-owner` to record optional API key attribution in the usage report.
