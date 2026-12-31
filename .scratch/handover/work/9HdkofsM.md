# GK merge rules (3): closed

- **Session:** session_01G7qCuiPdRtbxXd9HdkofsM. Reviewed gate files (merge scripts, CI workflows, journey scripts, decision log). Pushed no code.
- **State:** 31 December 2026, about 11:15Z. Closed on the wrap-up order. Nothing half read, nothing unpublished. **SP18 takes over.**

## Verdicts, each for the exact head only
| PR | Head | Verdict | Still to come |
|---|---|---|---|
| #3603 | a4c3cfba03be5c16f672cf817b51ea227afbe9e4 | GK OK | lands in a batch |
| #3609 | 1bd096dbc937d663d88ded6435c4e1e07e1a3e20 | GK OK | contains #3603, so not before it. The batch's Integration run is the first real test of the new cache steps |
| #3611 | dc005063d45e639cb703383850d34a89121800f9 | GK OK | one manual run on real Macs; performance issue 07 stays open until then |
| #3614 | 6f2d5907184372cda40d63fa2fbb92782eea27cf | gate-file part fine; GK app gave the verdict | - |
| #3623 | 60c4a92dbd1395b3687aa9ad39a9b26ed25f65b1 | GK OK | - |
| #3630 | 8be44e44a9289ac2cd86ac6190182416f407b031 | GK OK | holds #3623, so not before it |
| #3656 | 82082a04dff704eb549f88c6cc91b1854628264c | gate-file part fine; GK A2 gave the verdict | browser journeys never ran on this head |

**Open: #3600.** The builder asked for template-journeys.mjs at 2a32f2e6; the head is now a42376cb. **Not read.** Only owner-decisions.md at 4444e3bf was read (fine). It changes the same script as #3656, so read it after that one is merged in.

## How gate files are judged
- An OK counts on the exact head only, not even across a clean merge of master. `gate_files.py <base> <head>` lists them; take the script from master, not from the PR.
- Full coordination suite before **every** OK, renewals too, on the head and on its merge with current master: `python -m pytest --noconftest -q test/test_coord_*.py test/test_ci_*.py`, split over 4 processes, then `pypsa-gui/backend/tests/test_coord_scripts.py`. Last result, on #3656 merged with master 20b89ef8: 1130 passed, plus that file.
- A merge of master is clean if `git merge-tree --write-tree <parent1> <parent2>` gives the head's tree.
- For each new check: put a fault in and see its own test turn red. Ask "what passes that should not?" before "what fails?".
- Where another gatekeeper holds the verdict on the PR, start the comment with "Gate-file part ...", not with "GK OK": `verdicts.py` would count it for the whole PR.
- Merge scripts: replay old and new version over all open PRs and compare the results.

## Points for later, none blocks
- **Nightly full journeys, red since 30 December:** nine templates stop at "decide: save a goal of 2 h/yr in section 8", `hub-goal-lole` does not appear within 8 s (job log 163763889724). Last green aa2b44ff, first red 87926ac9. First suspect, not proven: the integrated design's goal card, 6d43e22f.
- template-journeys.mjs: the default limit is 900 s, so the staged microgrid's own 900 does nothing, and the concentrator's 480 is tighter than the default (228 and 301 s measured).
- template-journeys.mjs, gap 05, can still hide a lost mode click.
- build-macos.sh: no test notices if `git diff --quiet HEAD` loses `HEAD`; untracked test files are not refused.
- test.yaml: the comment above the data cache is no longer exact for the Swiss file (a dead link does not show).
- `tests/test_coord_brief.py` (folder `tests/`) fails twice on master and no CI job runs it: repair or remove.
- TEST-TIME-1, later parts (split of test_built_rings, shard_times.json): each needs a plan before code.
