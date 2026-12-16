Closes issue 28 (`.scratch/dc-template-coherence-2026-12-10/issues/28-feeder-outage-in-monte-carlo.md`, owner decision DCCOH03-Q3-1) and takes in issue 21 (`…/issues/21-eh-review-feeder-bound-wording.md`).

## Changes proposed in this Pull Request

**The Monte Carlo now samples a must-stay-on pocket's feeder outage (issue 28).** Before this change, a pocket with supply of its own behind one feeder (for example an IT bus behind one site transformer) was a separate upper bound next to the LOLE. That held the readiness row at Warn on a second measure.

**How the sampling works (`mc.py`)**
- `MCInputs.pockets` holds one `PocketSpec` per sampled pocket: its feeders `(name, q, mttr)`, its load, and the names of its own units and stores.
- Each feeder runs the units' own two-state chain (`_unit_chain`), including the stationary restart per period.
- Each pocket's feeder streams come from the batch's own seed child, under `(_POCKET_STREAM_KEY, crc32(pocket name))`. So a pocket's draws do not depend on the other pockets or their order, and every unit stream and the ELCC common-random-numbers contract stay bit-identical. Tests pin this. With no pockets, the code path is unchanged.
- `PocketSpec` and `MCInputs` validate the pockets: feeder q in [0, 1), MTTR finite and > 0, load finite, non-negative and of length H, units and stores in the fleet and in one pocket only, names unique. Units resolve by name, so a rebuilt fleet (`common_cause.mc_inputs`) keeps its pockets.
- `elcc.baseline_key` hashes the pockets only when there are any.
- Per hour and draw, while every feeder is out (`_PocketRun`):
  - the pocket's load and units leave the hub's balance;
  - its stores serve only the pocket (zero power for the hub in those draws, with the same state of charge and order rule, no lookahead);
  - a short hour counts once with the hub's, as one union. The unserved MWh go into the EUE.
- So the expected value and its CI include those hours.

**Both kernels.** `mc_zonal.simulate_zonal_blocks` runs the same helper. The DC templates certify on the two-area path.

**Which pockets are sampled (`critical_feeders.mc_pocket_specs`).** A pocket is sampled when all of these hold:
- it has its own supply;
- it is not chained;
- every feeder is read and live;
- every unit or store at its buses is one the MC carries.

A load-side UPS gets no hourly credit under the MC's existing rule (`bess_roles.hourly_credit`, issue 07), so it does not block sampling. A pocket whose only own supply is such a UPS has nothing of its own an hour, so it stays composed in closed form (GK A E3).

Every other pocket keeps today's treatment and wording:
- no data, chained, or a must-take unit at the bus → still a bound, Warn;
- no supply of its own → still added in closed form.

**Departure from the issue's wording (GK A: option B accepted).** Pockets with nothing of their own are not sampled. The closed form is exact there, while a sampled rare outage reads 0 with a [0, 0] CI (a reliable feeder: 0.0876 h/yr closed form, 0.0 sampled at 200 draws). These pockets are already in the LOLE with no bound, so the row still has one measure.
- B1: a study with only such pockets is byte-identical to master. Its whole certification dict and note are pinned in `tests/fixtures/dc_coh_28_composed_only.json`, generated on `298c73bf`.
- B2: when both methods appear in one study, the note says the composed hours are added to both ends of the simulated CI, which covers only the sampled feeders.

**Readers.**
- `eh_study` passes the specs into the certification run only (loops and ELCC keep the copper plate), and checks the feeders' transition probabilities and MTTR against the horizon.
- New row model `sampled` with its note sentence; `loop_note` and the review's feeder remedy include it; the frontend type is updated.
- `grid_readiness.py` and `headline.ts` need no change: with no `feeder_bound` they already read one measure. A readiness test pins this.

**Issue 21 (`eh_review.py`).** The held-certification finding now matches the Guided verdict (`headline.ts` `feederHeld`): the expected shortfall against the goal first, then each pocket's hours that the study did not resolve. A pocket with no recorded bound gets no number ("its bound was not recorded"). **Visible sentence change**, so a UX review is requested. `plainWords.test.ts` has the new sample.

**Visible sentences, composed as the user reads them (UX 51).** Each one is plain sentences with no "; " chain. The finding's first sentence after its colon is the Guided verdict clause (`headline.ts` `feederHeld`) word for word, and a test pins that. Beside a sampled feeder, the note's other parts are sentences too. A study with no sampled feeder keeps today's note byte-identical (B1).

- Finding, one pocket: "Certification not decided: about 10.5 h/yr of shortfall expected, under the 25 h/yr goal. it_bus could add up to 43.8 h/yr while site_transformer is out. The study did not resolve these hours."
- Finding, two pockets (over the goal): "Certification not decided: about 30.0 h/yr of shortfall expected, over the 25 h/yr goal. it_bus could add up to 43.8 h/yr while site_transformer is out. The study did not resolve these hours. ups_bus could add up to 2 h/yr while ups_feeder is out. The study did not resolve these hours."
- Finding, a pocket with no recorded bound: "Certification not decided: no shortfall expected, under the 25 h/yr goal. it_bus could add up to 43.8 h/yr while site_transformer is out. The study did not resolve these hours. ups_bus could add more hours while ups_feeder is out. The study did not record a bound."
- Finding, no pocket data (chained feeder): "Certification not decided: about 10.5 h/yr of shortfall expected, under the 25 h/yr goal. mid_feeder cannot be bounded."
- Note, sampled feeder: "Must-stay-on feeders: sampled in the simulation for site_transformer. While every feeder of a must-stay-on bus is out, the bus runs on its own units and storage. Each feeder fails at its own outage rate and repair time. The bus's shortfall is part of the expected value and its confidence interval."
- Note, sampled beside closed form (GK B2): "Must-stay-on feeders: sampled in the simulation for site_transformer. While every feeder of a must-stay-on bus is out, the bus runs on its own units and storage. Each feeder fails at its own outage rate and repair time. The bus's shortfall is part of the expected value and its confidence interval. Added in closed form for ups_feeder: the loss of supply at a must-stay-on bus with no supply of its own is added to the expected shortfall, taking each feeder's outages as independent. Their expected hours are added to both ends of the simulated confidence interval, which covers only the sampled feeders. The interval does not cover the outage-rate inputs. The hub simulation still counts that bus's load as demand while it is cut off, so the hub's own shortfall is conservative in those hours."
- Row reason, sampled: "sampled in the simulation: while it is out, the must-stay-on bus runs on its own units and storage"

**Staged DC template (`eh_datacenter_staged`, weak_flexible pack, apply_pack + ens_solve + mc_certify + assemble, 2000 draws):**

| | before (`298c73bf`) | after |
|---|---|---|
| run time | 4.6 / 4.6 / 5.6 s | 4.8 / 5.4 / 5.6 s |
| peak memory (maxrss) | 399 MB | 398–400 MB |
| site_transformer | unsampled, bound 43.8 h/yr | sampled, no bound |
| verdict | fail (10.5 h/yr + bound) | fail, 57.8 h/yr, CI 43.7–72.0 h/yr |

The wide CI comes from the transformer's 72 h MTTR. Run time stays within the noise of the current budget.

**Tests**
- `test_adequacy_mc_pockets.py`, hand oracles within the CI:
  - no backup: q·Σw;
  - backup able to carry the pocket: q_f·q_b·Σw;
  - backup smaller than the load;
  - pocket battery: E[max(D−2, 0)] per outage;
  - pocket battery withheld from the hub;
  - two pockets as a union;
  - non-unit weights;
  - cut-off units leave the hub;
  - per-block pocket stores;
  - two-area kernel: cut-off units and battery;
  - CRN unchanged.
- `test_energy_hub_critical_feeder.py`:
  - backup sampled (fail on one measure, 87.6 inside the CI);
  - backup able to carry the bus → pass;
  - battery ride-through;
  - load-side UPS;
  - no-data feeder with backup keeps its bound and wording;
  - must-take unit keeps the bound (the old bounded tests moved onto it);
  - the staged DC samples its transformer on the two-area path;
  - the live DC tests updated.
- `test_adequacy_mc_pockets_gk.py` (GK A conditions):
  - C2 islanding with a fixed cut-off path: a pocket surplus never helps the hub; a short pocket relieves the hub by the same amount; an hour both are short counts once with the MWh summed;
  - S1–S3 exact ride-through: 10 MWh at η 0.5 carries 2.5 MW for 2 h; a store drained by the hub before the cut covers 1 h; no recharge from the hub across a cut, recharge once the feeder is back;
  - C1 streams: unit capacity identical, pocket order, per-batch, reproducible;
  - S5 / C1(d): a zero-capacity unit and a zero-power pocket battery have ELCC 0; a pocket battery lowers the LOLE;
  - C3 key: 9 distinct keys across field changes, no-pocket key unchanged;
  - C4 reordered fleet;
  - C5 every validation refusal.
- `test_energy_hub_critical_feeder.py`, also:
  - C6 per excluding case keeps today's bound, wording and held verdict: plain Store, uncounted storage unit, must-take, no data, chained;
  - B3: a reliable sampled pocket under the floor gives the floor verdict;
  - B4: composed beside sampled, closed-form add = the composed pocket's 87.6 h/yr only, union inside the CI;
  - B1 golden.
- `test_adequacy_mc_pockets_zonal.py` (GK A Z conditions, two-area kernel):
  - Z1: an area with a 40 MW surplus and a large store gives a cut-off pocket nothing. The pocket is 20 MW short for 3 h, which is exactly 3 h and 60 MWh, and the hub stays served. The trace's support MWh shows support reaching only the hub deficit. A hand-made mutant that routes area support to the pocket is killed. The import Link does not reach a cut-off pocket either.
  - Z2: the two kernels give bit-identical results, not just results within the CI. Both draw the pocket stream from the same seed sequence. This holds for `_simulate_blocks` and for the whole `mc_adequacy` dict, with a never-failing Link and with one at q = 0.05.
  - Z3: `_POCKET_STREAM_KEY` lies outside the grid and common-mode key ranges. Area and link paths, common-mode draws and every hour's offer are bit-identical with and without a pocket.
  - Z4: S1, S2, S3 (a store drained by the hub before the cut; recharge only once the feeder is back), S4 (a never-failing pocket feeder changes nothing, trace included), S5 (a zero-power pocket battery changes nothing; a pocket battery lowers the LOLE), B3 (the kernel floor case reads inconclusive through `below_floor`) and B4 (an hour short for both counts once).
  - B5: a whole-dict golden from `298c73bf` (`tests/fixtures/dc_coh_28_zonal_no_pocket.json`). It covers per-period LOLE and EUE, the trace, and the full `zonal_mc_adequacy` dict for a sampled Link, hub units, a battery, a sampled grid with its own store, and a common-mode event.
- Ride-through test fix: the old 10 MW battery is derated by the pack to 9.8 MW. On a 10 MW bus each outage hour then stayed 0.2 MW short, so only the EUE moved and the test failed. The battery is now 12 MW / 48 MWh: the CI's upper end sits under the bare bus's 87.6 h/yr, and the LOLE sits under a load-side UPS of the same size.
- Review tests: one pocket, two pockets, a pocket without a bound, no expected value, goal fallback. One readiness test: sampled feeder, pass or fail on the CI alone.
- Affected tests: 99 files pass (`.scratch/claude-dc-coh-28-feeder-mc/affected-tests.txt`).

**GK A NOT OK @92e35aad: E1–E3 and the harness pilot.**
- E3 (engine): a pocket whose only own supply is a battery the MC credits no hourly discharge (a load-side UPS) is no longer sampled. `mc_pocket_specs` keeps it composed: the exact closed form, no bound. Otherwise a reliable feeder would read 0 with a [0, 0] CI. Tests: a load-side UPS on the 0.01 feeder is composed at 87.6 h/yr and fails; on a 1e-5 feeder it is composed at 0.0876 h/yr, `mc_pocket_specs` returns no spec, and the row has no reason. The mutant dropping the check is killed (by hand). The single-area DC fixture, whose IT bus has only a sub-hourly UPS, is now composed at 43.8 h/yr. It still fails on one measure with no bound. The staged DC template on the two-area path still samples its transformer, so the Z5 table stands.
- E1: `test_mc_pocket_specs_never_samples_a_chained_feeder` runs on the function's own contract (the same pocket with a carried backup is sampled unless its row is chained), and the mutant is killed. Through the study a chained pocket never reaches `mc_pocket_specs`, since `pocket_series` drops chained rows. So a study-level test (`test_a_chained_pocket_with_its_own_units_is_not_sampled`) could not kill it alone.
- E2: `test_e2_an_elcc_excluded_unit_in_a_pocket_gives_it_nothing` (q = 0 and q > 0): an excluded pocket unit adds nothing to the hub or to the pocket. The `if included else []` guard was redundant (both uses of `mine` already sit under `if included:`), so it is removed and the equivalent mutant no longer exists.
- Non-blocking ask, done: `_check_pockets` refuses one feeder in two pockets (a C5 case; its mutant is killed).
- Harness pilot (coordinator decision A). `test_pilot_envelope_mode_reaches_the_hand_off` runs the generic eh_site template. Its critical bus hangs on one feeder (0.005, 72 h), so sampled it is now an honest "Not certified" (about 43 h/yr against 2 h/yr), a high finding that stopped the run at the result gate. On master it was "inconclusive" under the 43.8 h/yr bound. The pilot checks the harness hand-off, not this template's verdict, so `_reliable_critical_feeder` gives only the pilots' own site a feeder as reliable as two such feeders in parallel (unavailability 0.005² → 0.22 h/yr). It is the same Link, so every other input, the investment case's asset ledger included, stays the template's; a twin Link was tried first and the v4 investment case refused it (`cod_missing`). Every test that runs the template to the hand-off uses it: the envelope and stepwise pilots, the v3 pilots, the v4 pilots and the trajectory pilot case. A sweep of all `test_harness_run_*` and `test_trajectory_evaluation` tests and the `smoke/accept_harness_pilot.py` driver pass locally. Its strictness is unchanged: completed, no blockers. `test_the_generic_site_template_fails_certification_on_its_one_feeder` keeps the template's finding: sampled, fail, 43.8 inside the CI. Follow-up: issue 29 (`.scratch/dc-template-coherence-2026-12-10/issues/29-generic-site-single-critical-feeder.md`, needs-triage, GK A and UX).

**Mutants** (`scripts/coord/mutants.py`, base `298c73bf`):

`mc.py`: 30 of 44 within budget, 7 survivors:
- `:1093` ×2, `:1004` ×3: the any-series filter and keep rule on zero-power stores. Keeping a 0 MW store, or skipping the filter without series, gives identical arrays, so they are equivalent.
- `:1097` (`> 0` → `>= 0`): killed after the per-block test was strengthened (checked by hand).
- `:1117` `or ()`: equivalent, since the field defaults to `()`.
- `:206` `q <= 0` → `q < 0`: equivalent; a q = 0 chain never goes down.

`mc_zonal.py` (20 mutants on the changed lines, rerun against the zonal file): 18 killed, 2 survivors:
- `:367` `or ()`: equivalent, since `MCInputs.pockets` defaults to `()`.
- `:435` `>` → `>=` at `SHORTFALL_TOL`: a boundary; a deficit exactly at the tolerance does not occur.
- The no-pocket dispatch line (`:425`) is now killed by the B5 golden.

`critical_feeders.py`: 13 of 81 within budget. Survivors are the `df is None / empty` and `ldf` guards in `_carried_supply`, which are defensive and equivalent on any network with those tables.

`eh_review.py`: 16 of 29; the `:208` goal fallback has been killed since by a new test.

`eh_study.py`: 6 survivors, all `getattr(frozen, "mc_pockets", ()) or ()`: equivalent.

`eh_stages.py`: no mutable lines.

**Code review (mp-code-review), findings kept**
- The finding title rounds the expected value to 0.1 and compares the rounded value, as `headline.ts` does. A mean in (24.95, 25] would print "25.0 … under the 25 h/yr goal". The finding only appears when the CI upper bound is within the goal, so the mean is never over it. I kept parity with the Guided sentence; fixing both belongs in one change.
- `PocketSpec.feeders` stays a plain `(name, q, mttr)` tuple. The `if run is not None` branches stay explicit so the no-pocket path is byte-identical to before.
- `mc_pocket_specs` updates the rows and Pockets it is given in place, as `_critical_pockets` already does for `lole_h`. Its docstring says so.

**Freshness (C9).** Feeder q and MTTR come from the network's own Link columns (`outage_rate_value`, `mttr_hours` via `resolve_outage_params`), not a sidecar, so the EH record's network basis already covers them.

**Two-area path (GK A B5, revised: answer A).** This PR also samples pockets on the two-area path, because the DC templates certify there and the issue's template resolves only that way. With no sampled pocket the output is byte-identical: the pocket path is guarded, and a whole-dict golden from `298c73bf` pins it (`tests/fixtures/dc_coh_28_zonal_no_pocket.json`). Conditions Z1–Z4 are under Tests.

**Skipped, and the risk it leaves**
- Supply that reaches a pocket through a Link's `bus2` or later port is not read by `_carried_supply` (it reads `bus1` only). Such a pocket would be sampled without that supply, which overstates its shortfall. No template has one.
- A must-take unit at a pocket bus keeps the pocket bounded (it is netted into the residual and cannot be attributed).
- Pockets on the two-area path see no grid support while cut off, which is correct: the feeder is out.

## Checklist

**Required:**
- [x] Changes are tested locally and behave as expected.
- [x] Code and workflow changes are documented.
- [x] A release note is added as a new file under `doc/release-notes.d/` (see its `README.md`); `doc/release_notes.md` is not edited directly.
- [x] The description is human-written and any AI-generated content is marked. (AI-generated: this PR was written by Claude Code.)

Review: GK A (lead, adequacy engine); UX (the eh_review finding title is a visible sentence).

Session: session_01G7qCukEdFdbejSgDbDRnhV

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCukEdFdbejSgDbDRnhV
