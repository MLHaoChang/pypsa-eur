<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Assistant live tests

Role: tester of the in-app assistant with a real Claude model (owner decision ASSISTANT-TEST-1). Session `session_01G7qCuo9ocqTVCTQhez9caU`.

## Task and branches

- Findings: branch `claude/assistant-live-tests`, head `af455421e`. No PR, on purpose.
- Since 31 December the coordinator's order is: fix ALT-03 to ALT-07 as small PRs, put the runner into a PR, then repeat the failed turns, then round two, then the two-model comparison. ALT-01, ALT-02 and ALT-08 belong to session `session_01G7qCumeDMXRJNgTZxjhsx4`.

| PR | Fault | Branch | Head |
|---|---|---|---|
| #3633 | runner, spend cap, conversation file | `claude/assistant-live-runner` | `1d20d9f4b427bf317a9911c2175fefd50e2b48d3` |
| #3634 | ALT-07 | `claude/alt-07-growth-words` | `77e0a377ba360a67c1ac90f50eb1fde1145c13d9` |
| #3648 | ALT-03 | `claude/alt-03-energy-period` | `03f6c94f68257da465cac1d10b63b47550886ffd` |
| #3640 | ALT-06 | `claude/alt-06-class-overview` | `f03c892bede184ecf19e880d514fecb94666bfd3` |
| #3642 | ALT-04 | `claude/alt-04-template-source` | `2afdd920cab619a00b01a61729112bbe952b6e51` |
| #3644 | ALT-05 | `claude/alt-05-text-attachment` | `0acea20ce60aa1333b631a04ed142c5882d9ecaa` |

## Done

- Round one (see below) and its eight issue files.
- The six PRs above. Each fix has an offline test that failed before the change; `scripts/coord/prepush.sh` passed on each (its shuffled step was cut at its time limit on four of them, with no failure).
- Review asked on 31 December: GK app for all six, Security for #3644, #3633 and #3642. Second pass is not asked yet; ask it when GK app has answered.

## Unpublished

- Transcripts and the spend file are outside the repository on this session's machine (`~/.local/share/assistant-live-tests/`); they are lost with the container. The issue files quote what matters.
- Nothing else: every branch above is pushed.

## Next step, waiting for

- Waiting for CI and the verdicts on the six PRs; then `scripts/coord/premerge.sh <pr>` and `ready for batch <sha>` to the merge lead.
- No paid run before the fixes have landed and the ASSISTANT-TEST-1 row (PR #3623) is on master.
- Then, in this order: repeat the failed turns of round one (`tools/run_assistant_live.py --only <ids>`); round two, the other templates, one short conversation each, with a wait of about three minutes before the question on the grid study's results; the default model against `claude-opus-5` on six conversations.
- Not fixed by these PRs: the second half of ALT-07 (the study years are in the template's ledger rows that belong to no component; `get_eh_template` returns them, `why_this_number` does not).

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
