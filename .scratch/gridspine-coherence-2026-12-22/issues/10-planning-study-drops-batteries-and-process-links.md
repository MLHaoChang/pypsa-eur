<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 10 The planning study drops batteries and process links, and never checks the balance

Status: ready-for-agent (in progress on claude/gridspine-coherence-10-batteries-links, PR open)
Size: S
Review: GK A
Source: GridSpine coherence review 2026-12-22, master f11b1555
Evidence: CONFIRMED, a2 re-run by the review: `repro/A/a2_study.py`, `a7_e2e.py`
Related: 23, 26

## What

`tables_from_network` reads generators and loads only. An 800 MW battery (StorageUnit, or Store plus Links) leaves no row and no message: the load-flow slack goes to 870 MW against 31 MW of import in the plan. A 500 MW electrolyser Link gives -148 against +294 MW. The study ends "completed".

## Fix and acceptance

Refuse by name an element that injects or draws power and has no row, and check generation against load per hour. Mapping them to injections is a later slice.

- [x] Each case is refused, naming the elements
- [x] The plain IEEE 39-bus study is unchanged
- [x] An hour whose imbalance exceeds losses is refused, naming the hour and MW

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/` or `.scratch/`.

`gridspine/producers/pypsa_nodal.py:610-659`

## Comments

**2026-12-22 · GridSpine gatekeeper, plan GO with conditions.** Verbatim:

> 1. **Idle elements must be visible.** The manifest ledger alone does not tell the user: `LedgerSection` in `GridspinePanel.tsx` shows the counts and the template edits, never the entries' text. Show the names where the user reads the run (one line in the panel, and in the study workbook if it lists the ledger). That is a small frontend change, so it needs UX.
> 2. **Idle is not the same as no effect.** A connected battery or link with a rating above 0 that happens to sit at 0 MW still counts for short circuit, strength and N-1. Its line says the study leaves out its fault contribution and its outage. "Switched off" and "built at 0 MW" get their own wording, because those really have none.
> 3. **A missing column is idle only on a solved network.** For an element with no p column, check that the network is solved for its component type. An element added after the solve also has no column: if you can't tell the two apart, the line says "no solved power" and not "idle". A NaN in any port or p column refuses.
> 4. **The balance message states facts, not one cause.** Unserved load (load shedding) whose slack generator was taken out after the solve gives the same gap as demand edited afterwards. Say generation, load, losses and the gap, then the possible causes. Test the shedding case as the GUI saves it.
> 5. **Name the hour in the user's terms.** The table's hour is a running index and periods are flattened (issue 20), so give the snapshot label, and the period on a multi-period network, beside the index.
> 6. **Tolerance.** 0.1 MW per element and 0.1 MW for the balance are fine. Pin both at the boundary, on each side. Several elements just under 0.1 MW that add up to more must still be caught by the balance; test that.
> 7. **Static `p_set`.** `to_loads_table` has a second caller, `dispatch_year` (`year_study.py:255`). I checked that the ieee39 template gives the same columns, order and values both ways, so nothing should move there; pin loads.csv byte for byte for both callers. With the dense read, a load at 0 MW on a bus the grid does not know is still refused or accepted as on master: say which, with a test.
> 8. **Losses term.** Test it with `transmission_losses` on, with Transformers as well as Lines, and with a branch that has no p column (all zero).
> 9. **Order of checks.** The named refusal comes before the unit identity check too, or you show that a battery project never hits "unknown units" first with a message that hides the battery. Store + Links on an extra bus is the case to test.
> 10. **Error file.** Put the refused names in `StageError.element_ids` if you can do it without changing the other stages; today it is always []. The cause reads as a sentence in the panel, not as `ContractError('...')`; if that is existing behaviour, name it in the PR and leave it.
>
> Your questions:
> a) `resume_from_dispatch`: do not refuse, but do not stay silent. New runs record the balance result in `dispatch_source` (checked, largest gap, hour). On a resume, carry that record over from the source run's manifest. When there is none, the new manifest and the panel say that the source run predates this check, so batteries and links may be missing, and give the largest hourly gap between generation and load, noting that it may be losses. Test it with a run folder made by master's code.
> b) External client tables: agreed, not in this PR. File it as a follow-up; the same one-line gap would fit there.
> c) Agreed: a follow-up issue for the mapping, linked to 23. It lists what each element needs downstream (load flow, fault contribution, strength, N-1, RAW/DYR), so the refusal can be lifted type by type.

**2026-12-22 · Builder, where the build differs from the plan.**

- 3: a saved network cannot tell an idle element from one added after the solve, for any type, so the line always says "no solved power".
- 7: a 0 MW load on a bus the grid does not know is refused, as on master.
- 8: losses come from PyPSA's `loss` series of Lines and Transformers, not from `p0 + p1`. PyPSA 1.1.2 charges the losses of Transformers but writes only those of Lines into `p0`/`p1`, so the 39-bus template solved with losses showed a false gap of about 8.5 MW. The bus injections (`buses_t.p`), used at first, are generation minus load and closed every gap.
- a: the record is also kept beside the tables, in `dispatch_balance.json` with both files' digests. A study that reuses its own directory has already lost its manifest by then.
- b: client tables already have a balance check (`producers/external._check_balance`, which records `max_imbalance_mw`), so no follow-up was filed.
- c: issue 30.

**2026-12-22 · Builder, faults an independent review found, fixed.** `repro/10/t4_app_solves.py` solves each case through the app.

- The balance check was circular (see 8), and passed a switched-off unit's or load's old power. Every solved series is now read as 0 where the element is not in service.
- A battery or link switched off and solved again was refused, for the same reason.
- A project with load growth over several periods was refused with untrue causes. The study now takes the demand that was solved.
- A reuse of a reuse, and a generated run that ended before its manifest, were told that batteries may be missing. (The chain was then followed to its first run; see the next entry.)

**2026-12-22 · GridSpine gatekeeper, on the demand that was solved.** Option B of three, with conditions:

> 1. Multi-period: accept a ratio that is constant over the period, per load. The note names the load (or its carrier), the period and the ratio, and says it is load growth OR a uniform change made after the solve, because the saved file cannot tell them apart. It says the study uses the demand the project was solved with. Show the note in the panel, not only in the manifest.
> 2. Single-period: any ratio other than 1 beyond a stated tolerance is refused, naming the load, the ratio and the hour.
> 3. Growth scales only the loads with a `loads_t.p_set` column. A load with a static `p_set` whose solved demand differs is refused in both cases.
> 4. Judge the ratio only on hours where the stated demand is not 0. Stated 0 with solved demand above the tolerance is refused, as is the reverse on an active load. A load that is inactive in a period is left out of the comparison there. A load with no `loads_t.p` column is refused as not solved, never read as 0.
> 5. Build the multi-period test by a real solve through the app's load scalers, then save and reload. Include two carriers with different factors, and one period at factor 1.0 that gives no note.
>
> If a lossy solve comes back without [the loss tables], the balance reads "not checked", never closed. After an AC power flow, show that the check still reads the optimisation's figures, or refuse.

The tolerance in 2 is 0.001 MW per load and hour (`DEMAND_TOL_MW`).

**2026-12-22 · Builder, faults the second pass and the security review found, fixed.**

- A reuse did not notice that the project behind it was edited. The balance record now holds the digest of the project's file, and a reuse takes it over. The app finds the project through the stored `config.json` of the studies in the chain, and the status and the run compare the two. "Changed" reads `stale`; a project that cannot be found reads `unknown`. Both have a note. (What a new run of such a reuse does: see the last entry.)
- Nothing that a manifest names is opened, because a project bundle brings its own manifest. So a reuse of a reuse made before the balance record is no longer followed to its first run: it says "Not checked".
- A run made before the balance record says so itself. When the dispatch stage refuses, the tables of an earlier run of the same inputs go too.
- `from_dispatch` is fingerprinted with the source's balance record. A run recorded before that reads as having seen no record: `stale` once its source has one, else unchanged.
- A link between two grid buses that is out of service but still has saved power is listed as not checked: the balance cannot see it. For a battery the balance settles it, so it keeps the plain note, but only when no other element, unit or load that is out of service has saved power: the two links of a DC line leave no gap together, though each would alone.
- The digest of the project is taken before its file is read. A save while the study runs then reads as a change of the project.
- Text in a run's files that UTF-8 cannot hold is shown with `?`. Before, the status route answered 500.
- A record of another shape, too large or too deep counts as no record. The lists name five elements and count the rest.

**2026-12-22 · GridSpine gatekeeper, on the merge with issue 01 (PR 3081).** When the project behind a reused dispatch was saved again with another solve, the app refuses a new run of the reuse, as it does for a study of the project itself. The earlier run's files stay as they are, and its status says that the project changed. A run still writes that note in two cases: a reuse of a reuse from before `solve_check.json`, and a project saved again with the same solve. Issue 35 joins the two ways of finding the project.
