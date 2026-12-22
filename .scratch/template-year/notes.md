# Notes: issue 32 (template year). No hand-off (STAY-OPEN-1).
- Parent/coordinator session_01G7qCume5QucSBEEycvVWxS (this brief). Plan -> planning lead session_01G7qCukW1hawXxkvn3ud7Yq, then GK A2 (14) session_01G7qCukHXsgV2UEkGxhWdJd. Others: 2nd pass (18) session_01G7qCuo2Nt1LAKgWndJ6jns, UX (68) session_01G7qCujqkKtcD8jjoJiBoJm, Merge lead (7) session_01G7qCujeeqpxzhbrTjaevGt ("ready for batch <full sha>").
- Branch: claude/template-year (plan in .scratch/integrated-design/template-year/plan.md). Measuring harness: scratchpad/m/yr.py, results m/*.out.
- #3098 (records, session_01G7qCuk7z95TmMCjNFNnQgm) has TimeBasis(hours, scaled_to_year, same_all_year, reason): accepts 52 copied weeks at 8760 unscaled -> needs field; I supply detector.
- Weather: PVGIS offline until 4 Jan; Open-Meteo 429; NASA POWER 2024 hourly OK, no gaps (51.2,10.4 wind CF .321, coast 53.6,8.5 .467, 54.2,7.9 .589; lowest 14 days .084/.190/.244). SMARD + Energinet 2024 prices already in eh_ipp_hybrid/sources (same year!). VERIFY POWER licence text.
- Design: year series ship as project data (sidecar), one transform week/window->year, no recipes in engine; test: transform(concentrator window)==build(time_base="year").

## 22 Dec, plan sent
- Plan pushed 77cbade0 on claude/template-year, sent to planning lead (6). Next: its answer -> GK A2 (14).
- Staged year ipm: dc 1753 s/2.96 GB, microgrid 4531/5.29, h2 6373/3.04. ammonia + concentrator still running (m/*.year.ipm.out); then fill table. Hybrid not measured.
- NASA POWER: no licence named on pages read; series not into public repo until clear.
- TimeBasis field: still to agree with session_01G7qCuk7z95TmMCjNFNnQgm before slice 1.
- ty/pypsa-gui/frontend/node_modules is a symlink to the main checkout (needed by prepush).
- Lead (6) OK with 7 points (issue 32 end, c1c02e98). Worked in, plan 53d4eb0e, sent to GK A2 (14); field question sent to P0 (repeated_series tuple, optional).
- Weather licence OK: CC BY 4.0 by AWS registry. Budget max 6 staged year solves/24 h. Slice 1 builds on #3101 + #3111 (both open 22 Dec).
- To do: measure one staged solve ALONE on 4 cores + hybrid plant, once ammonia/concentrator end (b2hq2bfxu). Fetch SMARD 2024 consumption (course for households).
- Wait for GK A2's OK, then slice 1 (tests first).
- P0 agreed: TimeBasis.repeated_series REQUIRED (no default), raise SCHEMA_VERSION, names via _texts, refusal in Result._check_validated, build on #3119. Package G (session_01G7qCujKhJyNruVNoRFeUQT) also adds a Product field: second to merge raises version again. Plan edited locally, NOT yet committed (goes with final solve times).
## 22 Dec 17:37 GK A2 (14): GO slices 1+2 (on 53d4eb0e). Slice 3 needs 5-7 with numbers before its PR.
Q1 repeated: weather series (gen availability, inflow, temperature) + market prices need >=50 different weeks of 52, all-zero weeks don't count as copies; loads >=12; contract schedules (ToU tariff, hourly import cap, delivery interval) exempt AND NAMED; one weekly shape w/ changing level = ok for word + note. Refusal text says how to fix (load a year).
Q2 repair vs modelled hours: NOTE not refusal; say why: repair longer than modelled time is cut at end, batteries/tanks start full again; without store yearly hours right on average, with one can be too low.
Q3 microgrid: coast. Q4 ok. Q5 one weather year in fixed list "the same year in every period".
Cond: 1 per load say peak or energy kept (their choice: stated peak), table shows both. 2 one clock (SMARD local DST, NASA UTC/solar): test sun highest same hour Jan/Jul; no doubled/missing price hour. 3 weekday jump after 28 Feb: tariffs/demand charge/maintenance use the SERIES' weekdays; test weekend tariff. 4 ipm with crossover or shown same cost 1e-6 + sizes on one staged year. 5 wind level: check Staffell&Pfenninger 2016 (they quoted from memory), bias-correct to sourced real yield; same for solar kWh/kWp. 6 ammonia commitment dropped only if measured run >24 h; name it. 7 every set in the result gets reliability run on the YEAR; how dispatch obtained: settle with lead (6) before slice 3. 8 tests: 13 weeks x4 refused for wind+price; ToU tariff not.
## Slice 1 (22 Dec ~18:15)
- Branch claude/year-basis in /home/user/ty (= origin/master + #3111 + #3119 merged). Local commits, NOT pushed. services/year_basis.py (reader), contracts.TimeBasis.repeated_series + SCHEMA 2, eh_study.repair_note, evidence row, tests, release note. year_snapshots NOT moved (slice 2). #3101 not needed: no shared file.
- plan.md edit is in `git stash` of ty (from claude/template-year): pop there and commit with final times.
- Mutants in /home/user/ty-mut (mut1.out). Related suites rel.00/01.out; 2 failures in 00 to look at.
- Ammonia (56 min in) and concentrator year solves were KILLED by memory at 17:48-17:53 (ran beside tests). Concentrator starts 3 worker processes x 2.5 GB (commitment check, process_uc pool) -> peak ~10 GB; rerun ALONE. To rerun: dc_staged alone (4 cores), ammonia, concentrator, hybrid.
- Limits on cables (LIMIT) count as schedule on a year only; on a part-year they refuse (they may have a season): tell GK A2.
- Slice 1 at 084d23ea (not pushed). Two reviews done, findings worked in (12 spec cases + HOURS_A_YEAR import, release note wording). Running: muts.sh (mut1-3.out), related suites rel.00/01.out. Do not edit /home/user/ty until the suites end.
- Tell GK A2 in PR: (a) rates/limits/outages exempt by few held levels (<=12 values, >=4 h), on a year only; (b) one wind/price week scaled = refused, load = note; (c) copies of non-week runs found; (d) delivery interval covers Loads on the bus + shortfall slack; (e) monthly table load ok.
- Not carried: notes (schedules, one shape) are on YearBasis, not in TimeBasis: P0/screen slice 4. Fingerprint test "one changed hour" -> slice 2.
- Then: prepush, push, PR (mention #3111, #3119 underneath), GK A2 (14), second pass (18). Then lone solves.
## Extra tasks from the coordinator (22 Dec 19:01), accepted: E4-06 then E4-10
- Findings on claude/coordinator-v104-1797911074 .scratch/engine-check-2026-12-22/{issues,repro/e4}. Each own PR from master, before/after nine templates, plan to GK A2 first.
- E4-06 plan sent to GK A2 (feeder MW per hour via activity.py; enumerate states in pocket_terms; MC pocket: alone when F==0 or gap>F, lacks gap-F; 0-MW feeders stay named; >12 feeders no pass). P0 told. WAIT for GO.
- E4-10 idea: weight window by share of year (two runs on same draws, mixed), refuse w/ reason else; contiguity per stage. Plan not sent yet.
- E4-10 plan sent to GK A2 too (states of units out, mixed per draw by share of year; ELCC refused). WAIT for GO on both. eh_study mutant survivors to close: periods=() fallback, grid-area storage -> note says stores.
- P0 (E4-06): reads rows' name+model only; promised own model 'no_capacity' for 0-MW feeders; must send P0 final value + function name for its PR 2. #3119 gets a new head: merge.
- session_01G7qCuk3U2uW1Dzu6ubSdNa (branch claude/switched-off-loads) edits pocket_series' LOAD LOOP in critical_feeders.py, rbd.py, mc.transition_probs: leave those alone; redo E4-06 table after its merge.
- Slice 1: merged master 5e64adbe + #3119 7bde2c98; bg task b0tat2gpq = prepush+push claude/year-basis; mutants rerun -> mut1b/mut3b.out. PR body draft pr1.md (@@MUT@@ to fill). Then open PR, send to GK A2 (14) + second pass (18) session_01G7qCuo2Nt1LAKgWndJ6jns, subscribe.
## GK A2 GO on E4-06 and E4-10 (22 Dec 19:51)
E4-06 conditions: a) MC part in this PR. b) from master; merge #3111 and #3136 once merged. 1 states respect feeders failing together (common_mode_rate, physical_connection or what master reads); if not modelled: keep independent product, NAME it, no pass where two feeders of one pocket share a tag. 2 cap CHARGING of pocket stores at F-gap while connected; bit-for-bit holds when each single feeder covers gap+charging power; test both sides. 3 pocket->hub export unlimited / one-way link: name in text and VALIDATED-1 fixed list. 4 "supplied" and "0 MW" judged PER PERIOD. 5 rows hours+energy 8.76/702.6/876/876 MWh. 6 #3136 rare-outage line: wording "the feeders that are left carry less than the load"; second to land does it, test 2x6 MW. 7 old studies: next ENGINE_REVISION (engine_revision.py is in #3111) marked when critical pocket has >=2 feeders or a feeder smaller than its load or unreadable.
E4-10 conditions: ELCC refused naming full year ok. 1 "unweighted" = weight equals time to next step (3-h year on dates); test. 2 several stretches in a stage (4 weeks) -> refuse w/ reason unless app records. 3 rare-outage line + interval mixed over states per draw. 4 say number of runs before start; time 12 states on largest template. 5 unit in maintenance uses its random numbers; test. 6 "week has no season" on VALIDATED-1 fixed list for a run with window. 7 no ENGINE_REVISION.
Cost side: 1 bay per feeder, any fault takes whole feeder out (fits).
## 22 Dec 20:54 coordinator: option 2 = STAY (STAY-OPEN-1, ignore the context hook's hand-off request; replaced by #3044)
Order: push plan+notes (bg buvlf9mrb), slice 1 push (bg b0tat2gpq) + PR, E4-06, E4-10. Don't wait for #3111/#3119/#3136 to write E4-06. Lone solves one at a time, nothing beside; if one doesn't fit, write down the peak memory. Check notes against GitHub before each push.
E4-06 worktree /home/user/ff (branch claude/critical-feeder-mw, master 5e64adbe). Both kernels share mc._PocketRun (mc._simulate_blocks, mc_zonal). No physical_connection on master; common_mode_rate applied to import Links only.
