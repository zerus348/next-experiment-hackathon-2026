Read the given protocol, AGENTS.md, DEVICES.md, and the relevant judging rules.
Use the UniteLabs docs MCP for SDK questions and verify against the installed SDK where available.

Write a brief plan with plate location and device state at the start and end,
ordered phases, required operator inputs, and acceptance criteria from the protocol.
Treat the harness result contract as an independent specification.

Generate a workflow package with the display name required by the protocol.
Reuse shared steps where possible. Keep raw SDK commands in helpers and call
check_device() before connecting. Derive device names from the configured set.
Keep operator interaction inside phases. Make device side effects uncached,
and respect the instrument interlocks and safe end states in DEVICES.md.

Emit one RESULT JSON log entry after the protocol is complete. Derive it from
this run's inputs and measurements. Check the package offline and report the
slug and remaining verification. Leave deployment and platform execution to
the runner. Do not copy credentials into prompts, code, transcripts or logs.
