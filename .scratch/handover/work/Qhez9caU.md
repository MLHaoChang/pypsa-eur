<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Assistant live tests

Role: tester of the in-app assistant with a real Claude model (owner decision ASSISTANT-TEST-1). Session `session_01G7qCuo9ocqTVCTQhez9caU`.

## Task and branch

- Branch `claude/assistant-live-tests`, head `af455421e` (three commits). No PR, on purpose: findings only, no fix.

## Done

- `pypsa-gui/backend/tools/live_spend.py`: one spend cap for all processes; every request is reserved before send and settled to the reported usage. `tests/test_live_spend.py`: 6 tests, offline.
- `tools/run_assistant_live.py`: a script plays the user; `--count` is free (token counts only). Questions: `tools/assistant_live_scenarios.json` (14 conversations).
- Round one, `claude-sonnet-5`, templates `eh_datacenter` and `eh_microgrid`, Guided and Expert; each failing conversation repeated once.
- Results: `.scratch/assistant-live-tests/README.md`; eight issues `issues/01` to `08`, all `needs-triage`.
- Report sent to the coordinator (results, cost, one security finding by message only).

## Unpublished

- Transcripts and the spend file are outside the repository on this session's machine (`~/.local/share/assistant-live-tests/`); they are lost with the container. The issue files quote what matters.

## Next step, waiting for

- Waiting for the ASSISTANT-TEST-1 row (PR #3623) on master before any further paid run.
- Then round two: the other templates, one short conversation each; add a wait of about three minutes before the question on the grid study's results (not tested in round one).
- Then the default model against `claude-opus-5` on six conversations.
- After the faults are fixed: repeat round one.

## Findings not on GitHub elsewhere

All in `.scratch/assistant-live-tests/` at `af455421e`. Shortest form:

- ALT-01 Guided: change previewed, never applied, user sent to a card that does not exist (2 of 2).
- ALT-02 A denied card is asked again and blamed on a per-turn limit that does not exist (2 of 2).
- ALT-03 Year-weighted energy reported as the week's (3 of 3).
- ALT-04 Source of assumed values: template ledger not read (2 of 2).
- ALT-05 Plain-text uploads cannot be read.
- ALT-06 `list_components` gives three rows a page; answers from the first pages (1 of 2).
- ALT-07 Growth setting found in one run only; study years never given.
- ALT-08 415 tool declarations are 138,149 of 144,784 input tokens of a request.

## Measurements, with the command (from `pypsa-gui/backend`)

- `/root/.venv-pypsa-gui/bin/python -m pytest -p no:xdist -o addopts= -q tests/test_live_spend.py`: 6 passed.
- `/root/.venv-pypsa-gui/bin/python tools/run_assistant_live.py --count`: about 145,000 input tokens for a first request.
- Round one and repeats: 251 requests, 23 conversations; input 0.84 M, cache write 0.59 M, cache read 37.2 M, output 0.11 M tokens. Usage reported by the app and by the API agreed in every conversation.
- The grid study (`campus_run_study`) on `eh_datacenter` finishes in about 170 s.

## Files only I should change now

- `pypsa-gui/backend/tools/live_spend.py`, `tools/run_assistant_live.py`, `tools/assistant_live_scenarios.json`, `tests/test_live_spend.py`, `.scratch/assistant-live-tests/`.
