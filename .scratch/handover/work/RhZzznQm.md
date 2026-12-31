# GK A3 (engine gatekeeper), session_01G7qCunm29uoEp4RhZzznQm

State at 2026-12-31 08:30 UTC. I build nothing and own no branch; every verdict is a PR comment starting `GK OK @<sha>` or `GK NOT OK @<sha>`.

## Verdicts standing (all on GitHub)

| PR | Verdict | Head | Comment |
|---|---|---|---|
| #3547 | GK OK | b8f3c8fcc2d7f6a21f8ca63f9d2c3429478b53d6 | 8246467045 |
| #3315 | GK OK | b73c9abebdd71ffffee4aae946158784cd751352 | 8245676714 |
| #3327 | GK OK | ac702d0429f71201ea656f00ccd03eab12425380 | 8246394695 |
| #3401 | GK OK | 8259b633d6f14c763a2ca086fb86ebcbba88f03c | 8246244178 |
| #3301 | GK OK | 3f16c76b80680ce9351b27040a8cab8683657511 | 8246988534 |
| #3416 | GK NOT OK | 0823886ee6b81ee8620448131ec113bdd1ca4d07 | 8244489130 (mine), 8244719448 (GK A) |
| #3430 | GK NOT OK | 7776e15ce28e8d593e405ef888f1eb81b496a10e | 8245769283 |

## Queue (renewals asked, not yet read)

1. #3430, new head a038711ff86b14b0d7384fa6ae2701de2acdd1ec (one commit on 7776e15c). My three asks: usual repair times stay exact on an hourly year; the stand-in follows the outage length; the sentence is kept.
2. #3186, new head 6dc9ceeb04164c575ddebc043e21413de6559956; last GK OK @7ecf71cf (GK A2). To read: merge 471014f6 of master 01dbd662, twelve files joined by hand, plus four commits. The builder asks whether six lines in `tests/template_names.d` are acceptable.

## Waiting for

- #3416: the builder's next head. I check four asks on it: `_stored_gap` reads an unreadable `reached_gap` as 0; a NoPlan of the ring search stops the second search; the relaxed fallback inside `held_reserves.solve` hides a plan with real starts; the price tripwire is red for `unsolved_hours.py`. The last three are GK A's; I drive each failing branch myself.

## Handed to me, renew when the builder asks

#3186 #3317 #3390 #3437 #3343 #3391 #3304 #3324 #3238 (from GK A2), and #3335 #3170 #3273 #3279 #3392 #3269 #3306 #3336 #3447 #3508.

## Plans I answered (by message to the builder session ending ukYsqu9y)

- Plan A, GO: time-limited solves as a PR of its own; a study refuses every ending but a proven optimum; the PR text carries a "Replaces:" line.
- Plan B, GO: #3304 rebuilt on master's outage table; the rough table only as a stated range.

## Findings not on GitHub as an ask

- `GET /fmea_sweep` serves the stored sweep without the out-of-date note of any study rule (same on master); the note reaches the user through the FMECA and capacity-table readers only. Named in the #3301 comment, asked of nobody.
- FABLE-OK-1 is not a row in `docs/agents/owner-decisions.md` on master (told to the coordinator).

## How I check

`git fetch origin refs/pull/N/head:refs/gk/N`; detached worktree; from `pypsa-gui/backend`:
`PYTHONPATH=<wt>:<wt>/pypsa-gui/backend /root/.venv-pypsa-gui/bin/python -m pytest -p no:warnings -q -rfE tests/<file>`.
Clean merge: `git merge-tree --write-tree M^1 M^2 | head -1` equals `git rev-parse "M^{tree}"`; hand joins with `git show --remerge-diff M`.

## Unpublished

Nothing. My case scripts are throwaway files in the session's scratch folder; their results are quoted in the PR comments.

## Files only I should change

This file.
