# Submission: <TEAM_NAME>

Copy this file to `SUBMISSION.md`, fill it in, and put it in your submission zip (see JUDGING.md, "Handovers").
Times are ISO 8601 in UTC.

Device set: <DEVICE_SET>

## Levels

| Level | Workflow slug | ID of a completed run |
|---|---|---|
| 1 | w00-experiment-8bf88276c4a3 | 4adafd8c-6bc7-4cb0-a33d-c56bf7d96e36 |
| 2 | | |
| 3 | w00-experiment-7b4d7bf2df88 | bb6dfcb5-d845-47ec-bff1-08e7cdb25943 |
| 4 | | |
| 5 | | |
| 6 | | |
| 7 | | |
| 8 | | |

## Timed runs

| Level | Platform run ID | Started (UTC) | Files |
|---|---|---|---|
| 1 | 4adafd8c-6bc7-4cb0-a33d-c56bf7d96e36 | 2026-12-01T14:23:29Z | `.lab-runs/8bf88276c4a3/usage.json`, `.lab-runs/8bf88276c4a3/planner-response.json`, `.lab-runs/8bf88276c4a3/run.log` |
| 2 | | | |
| 3 | bb6dfcb5-d845-47ec-bff1-08e7cdb25943 | 2026-12-01T14:32:01Z | `.lab-runs/7b4d7bf2df88/usage.json`, `.lab-runs/7b4d7bf2df88/planner-response.json`, `.lab-runs/7b4d7bf2df88/run.log` |
| 4 | | | |
| 5 | | | |
| 6 | | | |
| 7 | | | |
| 8 | | | |

Leave a row empty for a level that you do not attempt.

## Your agent

- Where its code and instructions are in this repository:
- The model and the tool or framework it runs in:
- How to start it:

## Your own challenge (optional)

If you built your own challenge: what it is, where it is in this repository, and how to start it.

## Notes for the judges (optional)

Anything the judges should know: a known problem, a decision you made where a protocol is unclear.

The tables use the latest completed platform runs recorded in `.lab-runs/`, including its `OLD/` archive. Levels 2, 4, and 5 have attempts but no recorded completed platform run; no attempts for Levels 6–8 were found.

The selected Level 1 run completed, but its report records `experiment_passed: false`. The selected Level 3 report records `result_consistent: true` and `experiment_passed: null`.

Timed-run start times come from each run's `usage.json`. The listed files are the existing local evidence; neither selected run has a `transcript.jsonl`, and the `timed-runs/level-N/` handover directories have not been prepared.
