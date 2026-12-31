<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# P5: evidence navigation and honest process UI

Status: ready-for-agent; slices S1–S5 merged by 2026-11-27 (#2027, #2029, #2032, #2035, #2045, #2046, #2050), S6a (#2987), S6b (#3004, Economics, Products) and S6c (Island, Grid-forming) since; the scope still open is named under "Close-out (2026-11-27)" and filed as issues 28–31; partly done (#2027, #2029, #2032, #2035, #2045, #2046, #2050, #2987, #3004, #3021, #3037), checked 2026-12-30; left: Some tabs still check only what is on screen, and browser journeys and keyboard and screen-reader checks are missing.
Progress: Evidence card, CSRF-bound /ui-ack and the Load flow join shipped; per-family displayed-data proof, browser journeys for every mapped view, the real stage trail and accessibility journeys remain
Type: task
Blocked by: 04 (only for the A5.4 failure/retry trail; 03 and 05 are done); live-voice issues 03/06 for exact historical UI

Read the [spec](../spec.md), [test matrix](../test-plan.md),
[plan](../../../docs/superpowers/plans/2026-10-10-assistant-answer-assurance.md)
and harness README. Design status/review is in the plan; readiness is subject to
the listed dependencies and reviewed contract, not implementation certification.

## Done (evidence)

Found in code and tests on master `504b9b3f` by reading them; not re-run in this audit. The "#119" in the old Status was truncated and no PR matches it (`git log --grep` finds nothing; history of these files starts at the re-home PR #1904), so no PR is named.

- **A5.2 ACK (backend)**: `pypsa-gui/backend/harness/navigation.py` issues an owner/project/input/turn/generation-bound action and `/chat/ui-ack` in `routers/chat.py` takes it with CSRF. Tests: `backend/tests/assurance_acceptance/test_p5_navigation.py` (`test_unissued_or_mismatched_ack_does_not_create_navigation_success`, `test_missing_csrf_is_rejected_before_ack_processing`); `test_results_source_navigation.py` (`test_source_ack_requires_exact_rendered_evidence_and_is_idempotent`, `test_boolean_alias_cannot_forge_a_typed_source_ack`, `test_mounted_target_with_stale_result_cannot_complete`); `test_loadflow_navigation.py` (`test_ack_with_changed_highlight_mismatches`, `test_window_ack_fails_after_a_resolve_changes_that_window`, `..._after_a_project_switch`, `..._after_a_newer_turn`); `test_sc07_site3d_ack.py` (`test_ack_with_another_target_is_refused`).
- **A5.2 displayed-data proof, load-flow only**: v2 ACKs record `verification: browser_displayed_data` (`navigation.py:318`, checked at `:395`). `test_navigation_join.py` covers the join (same solve and window, unconfirmed display opened only, other window/project/tab not joined, inputs changed after display named).
- **A5.2 browser side**: `frontend/src/utils/verifiedNavigation.ts:56` posts `/chat/ui-ack`; `verifiedNavigation.test.ts` and `ChatPanel.pastRunRace.test.tsx`.
- **A5.1 (partial)**: typed Load flow, results-source and Site 3D navigation, and the retained-view refusal with a missing section (`test_retained_projection_never_reads_live_results_and_missing_section_refuses`, `test_issue_refuses_typed_when_the_view_is_gone`).
- **A5.3**: `frontend/src/components/CheckedEvidenceCard.tsx` with `CheckedEvidenceCard.test.tsx` (cost basis, unavailable slots and retained scope, malformed metadata refused, clarification without a checked badge, required warning slots). Download is a same-origin `/api/chat/answers/<id>/export?format=zip` link (`:59`), hidden for clarifications. Unapproved artifact links are refused (ledger A5.3).
- **A5.4 (partial)**: `ChatPanel.assuranceAcceptance.test.tsx:220` ("P5: checking progress is visible without exposing planner reasoning") renders the `answer_progress` `checking_claims` stage with no reasoning text.
- **A5.5 (minimal)**: polite live regions exist (`ChatPanel.tsx:1072`, `:4127`, `role="status"` at `:1240`, `:3701`); no test drives them.

## Remaining scope

- **A5.1**: a real browser state journey for every mapped result tab/panel and window/run selection in Expert and Guided; unavailable historic view shows the exact source link. Popup/complex navigation is pending.
- **A5.2**: displayed-data revision proof for every result family other than load flow (they still ACK as `browser_mounted_view`, which is not numerical proof). Owner decision AA02-SCOPE-1 splits this with live-copilot LC-03 per-family adapters. Also: closed-tab and newer-user-navigation cases through the stream, not only the ACK API.
- **A5.3**: external-URL, XSS and injected-markdown cases on the card and artifact cards (only unapproved-artifact-link refusal is tested); assurance type/source/time/units/limitations shown on every card kind.
- **A5.4**: the full stage lifecycle (only actual transitions and tool outcomes), plus the failure and retry trail, and a test that no fake percentage or reviewer step is rendered.
- **A5.5**: keyboard, screen-reader and mobile operation; polite, deduplicated status updates; no focus or navigation takeover. Component and Chromium tests (the owner notes the app is desktop-first, so mobile is advisory).

## Test-first acceptance

Required case groups: **A5.1–A5.5** in the shared test matrix, cut to the remaining scope above. Start with a failing public-seam tracer, implement minimally, run green and relevant regressions. Use independent numerical fixtures and isolated authorized projects; preserve provider-neutral handlers, ordinary safety gates and cumulative budgets. Record every remaining case as executable/passed/red/pending with a reason. Opt-in skip or schema reachability is not behavior coverage. No paid APIs are needed.

## Completion and handoff

Done only when the required behavioral cases and dependencies pass, every
affected public channel uses the same approved contract, and regression/style/
schema/UI checks pass. Append commands, exact red/green counts, policy version,
remaining blockers and next runnable tracer to [handoff](../session-handoff.md).

## Comments

### Proposed reliability revision

P5 must visibly preserve required-slot limitations, per-metric validity and partial-scope warnings from tickets 09–10; a generic passed badge cannot conceal unavailable requested results.

See the [reliability contract](../reliability-contract.md). Original approval
does not cover these additions; review/freeze them before implementation.

### 2026-10-11 — shared harness implementation

The evidence card now exposes requested metrics, coverage/unavailable reasons, retained/current scope, review limitations and authenticated downloads. Supported full-page navigation issues an owner/project/input/turn/generation-bound action; a visible mounted page/tab triggers an authenticated browser ACK, while stale/superseded actions remain submitted. Popup/complex navigation, displayed cached-data revision proof and full browser/device/accessibility journeys remain pending.

See [implementation status](../implementation-status.md), [contracts](../harness-contracts.md) and [coverage ledger](../coverage-ledger.md). The whole ticket remains open; no independent review verdict is inherited by this extension.

Networkless study contexts have no network revision adapter: their view action
remains submitted without issuing an ACK rather than failing navigation or
fabricating a fingerprint. The new regression and all eight existing navigation
cases pass.


### User-facing checked pilot (2026-10-11)

The user selected an explicit chat opt-in. The control reads current server
capabilities, requests the existing strict publication contract and retains
checking through retry/edit/clarification/queue/Live paths. It cannot disable
server-required strict mode or silently downgrade after rollback. Unavailable
checked history has a conservative retry requirement without approval; async
rewinds reject changed generations, including project round trips.

Final source integrates master `baa3a95e`. The selected shared backend gate
passes 1,097 / seven skips; complete frontend passes 3,686 / 313 files. Native
Chromium with mocked API responses checks keyboard/SSE/digest/rollback at a
380-pixel panel width. Build, 229-tool inventory and touched-file style pass.
See [validation](../checked-opt-in-validation.json), [coverage ledger](../coverage-ledger.md)
and [activation/rollback](../checked-opt-in-runbook.md). No paid calls, full-backend
fresh run, independent domain approval or full-device/calibration release claim.
Global deployment remains disabled and this whole phase issue stays open.

### 2026-11-04 — displayed-data revision proof moved here from 02

Owner decision AA02-SCOPE-1 moves the "displayed-data revision proof" from [02](02-evidence-identity-and-access.md) to this issue (A5.2), with live-copilot LC-03 building the per-family adapters. Today the v2 `/ui-ack` `source_binding` re-reads the load-flow view and records `verification: browser_displayed_data`. Every other result family ACKs as `browser_mounted_view`, which is not numerical proof of what was shown.

### 2026-12-22 — S6d plan verdicts (Electrical design, then Grid code)

S6d-1 is the Electrical design tab (`claude/aa06-s6d-electrical-design`). S6d-2 is the whole Grid code tab, both project kinds, while it stays under about 1,500 changed lines; past that it splits by project kind, and `grid_code` flips to `displayed_data` only in the second PR.

GK B (112), plan GO, conditions E1–E9:
- E1: the `gate` tuple keeps single-name callers byte-equal (S6a/S6b/S6c suites). An unreadable gate part is served with its states, never 204. A gate part that is not run gives 204 even with the other part shown. Each case has a killing test, with mutants on the tuple handling.
- E2: every file each part reads is bound. The PR body lists them per part, with the call chain, for `ce.get_state` and `equipment_schedule.for_project`. A library outside the project is hashed too. Each file joins `_CAMPUS_FILES` (run-changed, same-mtime and removed cases). A folder that cannot be listed never gives a 500.
- E3: the schedule's no-run answer is pinned by a case table. Its unreadable state has its own backend and frontend case.
- E4: `run_job` / `run_in_progress` are held in memory "in this server session". A run that starts between display and ack makes the ack refuse with its stale kind.
- E5: the parts are byte-equal (==) to the old `GET /campus-electrical/{p}` and `/equipment-schedule` responses.
- E6: SwitchgearRatingTable with `shown` makes no fetch of its own. An unreadable schedule says "could not be read", never an empty table. The run-poll keeps polling the new route. An "unreadable" freshness never renders as a plain current run (vitest).
- E7: `read_ref` on the state part resolves through the real `campus_get_study` tool, and a wrong-part mutant is killed. Binding-keys, route-parity and golden fragments are added, with the policy, manifest and smoke checks at the trial merge.
- E8: mutants on `results_displayed` and `displayed_adapters`. Each survivor is listed, and one called equivalent gets a probe.
- E9: the PR body's Skipped section names anything left unbound.

UX (58), plan GO: per-part wording ("The electrical design could not be read. Try again in a moment." / "The equipment schedule could not be read. Try again in a moment."). A read failure never shows the "Not run yet" gate, and an unreadable part never hides the whole tab (tested). The banners keep their words. The schedule link keeps its › (U+203A). Light and dark .small shots of shown, whole-tab unreadable and schedule unreadable, plus Guided shots unless the tab is Expert-only.

## Audit (2026-11-25)

Re-audit done case by case; results are in "Done (evidence)" and "Remaining scope" above.

## Close-out (2026-11-27)

**Merged.** S1 #2027 (displayed adapters), S2 #2029 (Emissions, Grid risk), S4 #2032 (cards and announcer), S3a #2035 (Energy flow, Load shape, Curtailment), S3b-1 #2045 (Prices, Capacity expansion, Storage), S3b-2 #2046 (Dispatch, Overview, master df206ed7) and S5 #2050 (Chromium result journeys, master 96ccce9a).

**Still `browser_mounted_view` (A5.2).** These ACK as mounted, not as displayed data:
- Results tabs: summary, lostload, fmea, economics, products, exports.
- The campus and GridSpine study-run tabs.
- Investment, asset and reports.

**S5 findings**
- **Guided set gap.** The backend views with a Guided label are summary, flows, loadshape, adequacy, fmea, grid_risk and products. The frontend's `tabsFor('guided', …)` gives summary, flows, loadshape, adequacy and fmea, and adds grid_risk and products only when there are process units or products. Nothing checks that the backend applies the same gate.
- **Multi-period window bug.** Positions 2–5 come back as 2–29 ([32](32-multi-period-loadflow-window.md)). The journey checks the window on single-period networks only (GK B2 ruling).
- **Focus with the dock unpinned (Q5a).** Focus drops to the page. This is untested and unfixed ([31](31-unpinned-dock-focus-drop.md), with UX 31's ruling on where focus goes).
- **SVG `NaN` from the topology canvas (fixed in #2050).** The journey logged SVG `NaN` attribute errors on `<circle>` (cx, cy, r) and `<pattern>` (x, y), first at c410aa0c (expert/multi), then at eba55aff (expert/single, Summary). Cause: master's TopologyCanvas ran an animated first fit on the hidden (display:none, 0×0) pane after Results opened. #2050 makes the first fit unanimated and skips fits and pans on a 0×0 pane (`topologyFit.ts` and its test). Residual risk (GK B2): a user-clicked animated fit can still race a full-screen tab switch; untested.
- **Hand-listed routes (GK B2 N1).** `TAB_ROUTES` in `result-navigation-mocks.mjs` is a hand list. A new tab route missing from it is printed, not failed.

**Follow-ups**
- The ACK binds the default view; bounded summary reads and Storage's SoC read can only say "opened" ([33](33-navigation-ack-default-view.md)).
- Prices drivers and the Dispatch parts fail as one view (UX 31 ruling A). If one part fails alone in practice, the follow-up is a null part.
- 33 S1-line mutant survivors in `harness/displayed_adapters.py` have not been rechecked against `test_aa06_displayed_adapters.py`.
- The `source_not_available` toast skip goes by error kind, not by route.
- UX 31's chat-wording follow-ups from #2032 ([34](34-ux31-chat-wording-followups.md)).
- A5.4's failure and retry trail is blocked on issue 04.
- A5.3's external-URL, XSS and injected-markdown cases, and A5.5 on real screen readers and devices, were not re-audited in this close-out.

**2026-12-18 audit (still open).** Slices S1-S5 merged; issues 28, 29, 31 are done but 30 is not. Still `browser_mounted_view` only: Results tabs ~~summary, lostload, fmea~~ (S6a, below), ~~economics, products~~ (S6b, below), exports (unbound, S9 below); the campus and GridSpine study-run tabs; Investment, asset and reports. Also open: A5.4 failure/retry trail (blocked on issue 04), A5.3 external-URL/XSS/injected-markdown cases, A5.5 real screen readers and devices.

**S6a (2026-12-19, branch `claude/aa06-s6a-displayed-adequacy`).** Summary, Lost load and FMEA now ACK as `browser_displayed_data`. Each view is in `routers/results_displayed.py` (`summary_view`, `lostload_view`, `fmea_view`) with its adapter in `harness/displayed_adapters.py`. The tests are in `tests/test_aa06_displayed_s6a.py`. GK B's conditions:
- **Summary (S1).** Six parts, each bound by hash and state (`shown`, `not_run`, `unreadable`). A card whose source could not be read says so and never says "none".
- **Lost load (S2).** The window is bound and checked against the solved snapshots (`window_out_of_range`, 422). The adequacy report's state is bound, so an unreadable report never reads as "no target".
- **FMEA (S3).** The computed modes and the project worksheet are both bound. The tab merges the worksheet's manual rows and mitigability overlays into the rows shown (`FmeaTab.tsx` `mergeWorksheet`), so a worksheet edit after display is refused.
- **Run changed (S4).** Each view re-checks the run after its reads and answers 409 `<tab>_run_changed`.
- **Shared keys (S6).** `frontend/src/utils/displayedBindingKeys.json` pins the binding keys for both test suites, and the frontend ACK whitelist is built from it.
Still `browser_mounted_view` after S6a: economics and products (bound in S6b, below), then the campus and GridSpine study-run tabs, and Investment, asset and reports.

**S6b (2026-12-20, branch `claude/aa06-s6b-economics-products`).** Economics and Products now ACK as `browser_displayed_data`. Each view is in `routers/results_displayed.py` (`economics_view`, `products_view`) with its adapter in `harness/displayed_adapters.py`; the tests are in `tests/test_aa06_displayed_s6b.py`.
- **Economics.** Two parts, the asset economics and the LCOH section, each bound by hash and state. 204 only when both are not run (GK B E1). A failed LCOH read says so under the table (it used to hide), and a failed view says "could not be read" (it used to read as not solved).
- **Products.** Three parts, the process view (only the route's own no-data answer is "not run", GK B E2), the LCOH and the LCOA. 204 only when all three are not run; every part unreadable is served with its states.
- **Words.** A `get_results` read of `asset_economics` or `lcoh` names that Economics part; a `get_process_view` read names only Products' process view. No read claims Products' LCOH or LCOA.
- **Run changed.** `economics_run_changed`, `products_run_changed` (409), including a same-input network copy swapped in mid-read.
Still `browser_mounted_view`: the campus and GridSpine study-run tabs (Island and Grid-forming are bound in S6c, below), and Investment, asset and reports. Exports stays unbound (below).

**S6c (2026-12-21, branch `claude/aa06-s6c-control-tabs`).** Island and Grid-forming, the Control study tabs, now ACK as `browser_displayed_data`. Each view is in `routers/results_displayed.py` (`island_view`, `grid_forming_view`), with its adapter in `harness/displayed_adapters.py`. The tests are in `tests/test_aa06_displayed_s6c.py`. These tabs read the open hub project's campus files, not the results run, so each view guards with its own campus digest: the open project, the island study's file, the campus run's manifest, the campus freshness and the grid-forming recommendation's file. The routes never answer 204, so a part that is not run keeps its own "nothing yet" payload and is bound with the state `not_run`. Island answers 204 only when all three parts are not run. Grid-forming never answers 204: its sections still render the not-run words and actions.

The plan GO came from GK B (110) on 2026-12-21, with these conditions:
- **S1 (204 gate).** Each part gets a case where it is the only part not `not_run`: Island has three parts (study, report, cuts), Grid-forming two (gfm, control strategy).
- **S2 (run changed).** Each component of the digest gets its own case: project_id, study_at, the campus run/fingerprint, freshness and gfm recommended_at. The view answers 409 `island_run_changed` / `grid_forming_run_changed`. A cut applied or taken back after display refuses the ACK. So does an ACK from another open project.
- **S3.** A shown part is never shown as "not run": when any part is shown, the tab renders every section under its binding mark.
- **S4.** An unreadable part says "could not be read" under its own section. There is one case per part in both the backend and Vitest.
- **S5.** "The report shows a result" is pinned by one case table, `tests/fixtures/aa06_island_report_cases.json`, read by both suites. The tab no longer computes it; it follows `report_state`.
- **S6.** A project that is not a hub gets exactly `/island`'s own answer from the real route (409 `campus_wrong_project_kind`).
- **S7.** Each chat read names only its own part. `campus_island_config` names the island study. `campus_island_gfm_settings` names gfm, and its ref drops only `job`. Nothing claims the report, the cuts or the control strategy. MOUNTED stays on investment until investment is bound. The key table is checked both ways.
- **S8.** Before merge: parity, inventory and the control matrix; the error-kind manifest; disposition, acl, write-surface lock and golden coverage; the adapter, S6a and S6b suites; and mutants on the new code.

Still `browser_mounted_view` after S6c: Grid code and Electrical design (S6d), then Investment, asset, bill and contracts, and reports.

**Exports (S9).** It renders no result figure, so there is nothing to attest and it has no `RESULT_VIEWS` entry. It shows only format choices and file names, plus two non-result numbers: the export's elapsed seconds while it prepares (`ExportsTab.tsx:192`) and, for the results workbook, the run's start date and time (`layout/sidebar/ResultsWorkbookPicker.tsx:70`, `WorkbookRunNote`). GK B (109) ruled in S9 (option 1): neither number is a result figure, so Exports stays unbound and is N/A in S6b. If Exports later renders a figure read from a result route, it needs a binding.
