Closes GridSpine coherence issue 10 (`.scratch/gridspine-coherence-2026-12-22/issues/10-planning-study-drops-batteries-and-process-links.md`).

## Changes proposed in this Pull Request

A planning → dynamics study of a solved project dropped batteries, stores and process links without a message, and the load flow took their power from the external grid.

```text
dispatch_from_network
  tables_from_network
    battery, store or link exchanges > 0.1 MW   -> refused by name, bus, MW and hour
    demand solved != demand stated
      one factor per load and investment period -> note (growth, or a uniform edit)
      anything else                             -> refused: load, hour, both values
    generation - load - branch losses > 0.1 MW  -> refused: hour, period, MW
  record -> manifest + dispatch_balance.json -> panel "About the dispatch source"
  dispatch stage refuses -> the tables of an earlier run of the same inputs go too
resume_from_dispatch
  carries the record over, with the digest of the project behind it
    another solve since         -> the app refuses a new run (409); the earlier run's status: note, "stale"
    project cannot be found     -> note, freshness "unknown"
    source run has no record    -> note, unless it shows that no project fed it
```

- A unit, load, battery or link that is not in service counts as 0 MW. PyPSA leaves an earlier solve's values in the file.
- Losses come from PyPSA's `loss` series. `buses_t.p` is generation minus load, so it closes every gap.
- The app finds the project behind a reuse through the stored `config.json` of the studies in the chain, never through a path in a manifest: a project bundle brings its own manifest. So a reuse of a reuse made before the balance record says "Not checked", also when a generated run started the chain.
- When that project now holds another solve, a new run of the reuse is refused with a 409, as #3081 does for a study of the project itself. The earlier run keeps its files, and its status says that the project changed. A run still writes that note in two cases: a reuse of a reuse from before `solve_check.json`, and a project saved again with the same solve. Issue 35 joins the two ways of finding the project.
- A run made before the balance record says so in its own panel.
- `from_dispatch` is fingerprinted with the source's `dispatch_balance.json`. A run recorded before that reads as having seen none: `stale` once its source has one, else unchanged.
- A link between two grid buses that is out of service but still has saved power is listed as not checked, because the balance cannot see it. A battery in that state would leave a gap, so the closed balance settles it and it keeps the plain note, but only when it is the only element, unit or load out of service with saved power. The two links of a DC line leave no gap together.
- The project's digest is taken before its file is read. A project saved while its study runs then reads as changed.
- Text in a run's files that UTF-8 cannot hold (half a surrogate pair) is shown as `?`. Before, the status route answered 500.
- A balance refusal names the largest gap among the refused hours.
- A stage before a failed one reads "done". Before, "Ingest" read "running" on a study refused in the dispatch stage.
- A solve with losses whose file does not hold them is reported as "not checked".
- Carrying these elements through the study is follow-up issue 30.

## Evidence

- **Before:** on the 39-bus template at one evening hour, an 800 MW battery moved the study's grid import from 244 to 870 MW, and the study ended "completed".
  **After:** refused by name, `refused-light.small.png`.
- Shots, in `.scratch/gridspine-coherence-2026-12-22/shots-10/`: `left-out-light.small.png`, `left-out-dark.small.png`, `refused-light.small.png`, `reused-light.small.png` and `project-changed-light.small.png` (the last two and the refusal retaken for this round).
- The plain study's tables are byte-identical to master (24 h, SHA-256):

| Source | dispatch.csv | loads.csv |
|---|---|---|
| project | `8f3fac66…9323773b1` | `4941d97b…883b358e` |
| generated | `623bb517…ad40cd2f` | `ba589630…84e42c5de` |

- Growth per carrier, losses on and then off, and an AC power flow after the solve are tested through the app's own solver, saved and reloaded.
- `prepush.sh`: passed on 8666ab44, with its random-order step cut off at 600 s and no failure until then.
- Mutants on the changed lines of the five modules: 291. **269 killed, 1 timed out, 21 survived.** The timeout is the guard against a circle of reuses: without it the run never ends. Kills were not repeated on the final head: 26 are from before c5daa233, on lines that have not changed, and the rest from c5daa233 on. Only tests and issue 30 have changed since then.

| Tests added for survivors | Mutant each one kills |
|---|---|
| `test_an_old_manifest_that_names_no_source_is_not_vouched_for` | `"dispatch_source" not in manifest` removed |
| `test_a_run_with_half_its_tables_says_nothing_about_them` | "both tables are there" as `or`, and with either half removed |
| `test_a_project_that_is_not_known_cannot_be_compared` | `project is None` removed |
| `test_a_record_without_tables_is_no_record` | `None in tables` removed |
| `test_an_unusable_record_is_none`, new row `("project", "")` | the check of an unusable `project` removed |
| `test_a_demand_refusal_counts_the_other_loads` | `others > 1` as `>= 1` |
| `test_the_status_answers_whatever_text_the_runs_files_hold`, nested deeper | the depth limit removed |

| Survivors left | Why |
|---|---|
| 10: `>` against `>=`, `<=` against `<` on a tolerance in MW | only a value exactly on the tolerance differs |
| 2: the same on the size limit of a record and on the depth limit | one byte, one level |
| 2: `mw > 0` and `mw >= 0` in a sentence | the first is reached only above 0.1 MW; the second changes one word for a gap of exactly 0 |
| 1: `p.empty` in the "not solved" check | the column check beside it refuses an empty table |
| 1: "stated demand is not 0" in the cause of a demand refusal | matters only when the solved value is missing; the project is refused either way |
| 1: `note in unchecked` in `with_project_note` | without it the same note is taken out and put first again |
| 2: `run = Path(run)` | every caller tested passes a `Path` |
| 1: `"path" in source` in `project_of` | matters only for a manifest that no run writes |
| 1: `same_dir(...)` in `begin_run` | **a gap that was there before.** No test I ran covers a run that switches to another run's dispatch and must drop its own old tables. This PR only renamed the function on that line. The missing test gets an issue of its own. |

- "(not solved yet)" beside a project in an earlier screenshot came from the screenshot setup, which wrote no `metadata.json`. With the file written, the source list shows the same projects without it.

## Merge Danger

**Door:** two-way.

**Blast Radius:** planning studies fed by a project. Some that ran before are now refused; that is the purpose.

- A project with a growth factor of 0 in a period is refused. The message says to set a factor above 0, solve again and save.
- A project solved without losses that still holds transformer losses from an earlier solve is refused when its lines have no resistance. The message says to solve the project again and save it; the app clears the old losses then.
- A project that is saved again makes every study that reuses its dispatch `stale`, also when the edit changes nothing in the dispatch. A study fed by the project itself already behaves so.
- `fresh` in the assistant's workflow summary (`workflow_tools._study_state`) does not use the new check. It compares file times, as before.
- A refusal in the dispatch stage is stored as its sentence, without `ContractError("...")`. Other stages keep it.
- An imported run with other wrong types in its files, such as an error file that is not an object, can still make the status fail. That is not new, and affects only the project that holds the file.
- Not covered: demand response, time-varying switches, and a link between two grid buses that was removed after the solve. The file no longer names that link, and the balance closes without it.
- PyPSA itself cannot solve a network whose stores are all switched off.
- GridSpine 01 (#3081) also edits `dispatch_from_network`; this PR is merged onto it by hand.

## Checklist

**Required:**
- [x] Changes are tested locally and behave as expected.
- [x] Code and workflow changes are documented.
- [x] A release note is added as a new file under `doc/release-notes.d/`; `doc/release_notes.md` is not edited directly.
- [ ] The description is human-written and any AI-generated content is marked. (AI-generated.)

Session: session_01G7qCukzSzCfAJiSXBWmkj4

---
_Generated by [Claude Code](https://claude.ai/code)_
