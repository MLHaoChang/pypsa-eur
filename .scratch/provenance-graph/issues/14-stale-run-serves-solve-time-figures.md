# A stale run serves the figures it was solved with

Status: ready-for-agent
Model: claude-opus-5-5
Review: GK A + UX
Blocked by: none
Size: L
Model tier: opus.
Gated: GK, UX.
Likely files:
- `pypsa-gui/backend/routers/results.py` (`_dispatch_ready`, `_not_solved`, the results readers)
- `pypsa-gui/backend/services/asset_results/compute.py`, billing, value flows
- the solve's saved inputs (a snapshot of the static inputs or of the derived tables at solve time)
Type: feature

After issue 13 a value edit keeps the last run, which reads `stale`; its results readers withhold their figures with a typed "out of date, re-run" (`X-Results-State: out_of_date`), because the kept dispatch (`_t` tables) would otherwise be recombined with the edited static inputs (KPI system cost 3500 against a run objective of 2800, a loss no run produced, a moved load keeping the old flow). The owner chose withholding (owner decision PG13-STALE-1) and asked for the real fix as a follow-up.

## What to build

Serve the run's own figures, computed from the inputs at solve time, with the stale label, so a user can still read what the last run said after editing a value. Either snapshot the static inputs the readers use at solve time, or snapshot the derived tables; the readers (about ten results routes, billing, value flows, asset results) then read the snapshot while the run is stale.

## Acceptance criteria

- [ ] After a value edit (marginal cost) and a topology edit (a load's bus), the KPIs, asset economics, lines and energy flows serve the last solve's figures, labelled out of date; none reads today's static inputs.
- [ ] A re-run serves current figures again; the snapshot is saved with the project and survives a reopen.
- [ ] Remove the withholding added by issue 13 for the readers that serve the snapshot.
- [ ] Real app, IPP template: edit the battery's max power, Results shows the last run's numbers with the "Out of date" band.

## Comments

GK A (46) plan GO, with conditions S1–S8 (verbatim):

- S1 One source per response: _results_run resolves the run once (snapshot or live) and every figure in that response comes from it. The label goes only on a 2xx other than 204 that actually served the snapshot (GK A (41) #2217). Reads go through ctx_read (409 network_busy during a gated write).
- S2 Never mixed: the snapshot holds the static tables AND the _t dispatch, and readers never touch the live n while serving it. Any reader input that lives outside the network (project commercial/tariff/finance settings, billing, asset-economics parameters, the PPA spec, etc.) is either snapshotted with the solve too, or that reader keeps withholding on a stale run. List each of the ~30 readers in the PR body with its disposition. A test edits one such outside setting after the solve and shows no mixed figure.
- S3 The snapshot is read-only: readers get it without mutating it. Test: two reads of the same routes give identical bytes, and a digest of the snapshot (static + _t) is unchanged after a pass over every reader. If any reader mutates its network (dependent values, caches), give it a copy or fix the reader.
- S4 Lifecycle: replace the snapshot only on a successful solve, under the same lock as _record_solve_inputs. A failed, aborted or infeasible solve, or anything that clears dispatch, drops it (no snapshot from solve k served beside the record of solve k+1). The fingerprint tag equals the recorded solve fingerprint at serve time, or it is not served. Tests for the failed-solve and clear-dispatch cases.
- S5 Persistence: solve_snapshot.nc is written staged (unique temp, then rename) and carries its fingerprint tag. On load, activate or bundle import it is served only if the tag equals the loaded project's recorded solve fingerprint; otherwise it is discarded and withholding applies. A fork or bundle copy must not serve a parent's snapshot against the fork's own record unless the tags match (GK A (44) #2347). Test: a mismatched snapshot.nc on disk is not served.
- S6 Writers keep refusing a stale run, as in your item 4, with a test per writer you listed.
- S7 Byte-identity: a fresh run's responses are unchanged (no header, same bytes as master) on one KPI and one lines route against a literal or master's function. With no snapshot, the PG13-STALE-1 withholding is unchanged.
- S8 Cost disclosed: the memory and disk per solve on the largest template (measure it). If you add a size cap, an over-cap run withholds, never serves partial.

UX (42) on the band: wording "Out of date: these figures are from the last run, before your latest edits. Run again to update them."; the band visible wherever the figures can be read (every Expert tab, Guided cards); exports of stale figures say "Out of date" or are blocked. Built: CSV exports (client and `energy_flows.csv`) carry a first "Out of date" line and an `_out_of_date` file name; the results workbook keeps refusing a stale run (409 `results_workbook_stale`).
