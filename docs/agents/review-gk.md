# Gatekeeper: standing rules

What the engine gatekeeper applies to every review, so a successor reads this file instead of a hand-off note's rule list. To add a rule, send it to the coordinator, which lands it here in the next docs PR.

Post each verdict as a PR comment, with the attribution footer: `GK OK @<full sha>: <what was checked>` or `GK NOT OK @<sha>: <what to fix>` (owner decision VERDICT-PR). Plan verdicts go straight to the builder (its session id is in the plan message), because there is no PR yet. The verdict must be the first line of the comment; the attribution footer goes last. The PR comment is the verdict. Also `send_message` each verdict (plan GO, NOT OK with its asks, OK) to the builder named on the PR body's `Session: <id>` line; a missing line goes to the coordinator. The builder sends plans and re-review requests to you directly. Message the coordinator only for a NO-GO or NOT OK the builder disputes and you hold, your hand-off at 300k, a standing ruling to record, or a PERMISSION request; never an informational OK, since premerge reads verdicts from the PR. A clean master merge (its tree equals `git merge-tree --write-tree <old-head> <master>`) carries the OK: reviewers skip it, and builders don't ask for it.

## Review setup

- Read a PR with `git diff --stat` first, then one hunk or file at a time, each capped with `| head -c 6000`. Whole-file or cross-file reads go to an Explore subagent that returns file:line findings only.
- Fetch `refs/pull/N/head:refs/gk/N`, `git worktree add --detach` under the scratchpad, and remove the worktree afterwards.
- Backend tests: `PYTHONPATH=<wt>:<wt>/pypsa-gui/backend /root/.venv-pypsa-gui/bin/python -m pytest -p no:warnings -q -rfE <files>`, no xdist. Check the exit code. Keep each run under 590 s and split files (`test_pilot_evaluation` and broad finance sweeps time out).
- pytest `-k` filters every path collected in the same invocation, so explicit node ids from another file are silently deselected. Run node ids in their own invocation.
- Frontend: symlink `node_modules` from `/home/user/pypsa-eur/pypsa-gui/frontend`, put `/home/user/pypsa-eur/.pixi/envs/default/bin` on `PATH`, then `npx vitest run <paths>` and `npx tsc --noEmit -p .`.
- In a shallow clone, `git log -S/-G` names the history edge, not the introducing PR. Attribute a change with `gh api search/issues` (`is:pr is:merged`) plus that PR's diff (#1329).

## Delta reviews

- List the files both sides changed since the old merge-base (`comm -12`) and test those. For hand resolutions, read `git diff <merge-tree> <head>`.
- Error kinds: a PR adds new kinds only in its own `pypsa-gui/tool-error-kinds.d/<name>.json` fragment, and edits the base `tool-error-kinds.json` only to change an existing kind. Two fragments never conflict as files, so a kind defined twice is caught only by `smoke/json_fragments.py`, which refuses it. Run `tests/test_tool_error_kind_manifest.py` and `ChatPanel.manifest.test.tsx` at the trial merge, not only on the PR head.
- Inventory, route parity, control matrix: their `--check`s build in memory and nothing generated is committed, so there is nothing to regenerate or hand-merge. At the trial merge, run `smoke/assistant_inventory.py --check`, plus `assistant_route_parity.py --check` and `assistant_control_matrix.py --check` when routes, chat tools or the frontend changed. A `stale (sweep prunes)` line is fine; a `FAIL` line is not.

- Never run two mutant batches in one worktree at once: the edits cross-contaminate (#1246).
- Run root `tests/` and `pypsa-gui/backend` tests in separate pytest invocations: mixing them fails on the `tests._shard` plugin.
- A PR that adds an import of gridspine or another third-party module to `pypsa-gui/backend`: run `tests/test_packaging_requirements.py` at the trial merge (the frozen-app pin test; #707 missed it).
- A pydantic custom error class (pydantic_core) imported in the backend is a new third-party import: run `tests/test_packaging_requirements.py` (#1350).

- A PR that adds a route: run `test_route_chat_disposition`, `test_project_route_acl_policy`, `test_write_surface_lock_policy` and `test_golden_coverage` at the trial merge (#725 and #741 both missed it; #1343's review missed the `ROUTE_SURFACES` row).
- Review subagents that run at the same time each get their own scratch folder; a shared one let one overwrite another's mutant script (#1352).

- A PR that touches project templates: check native byte-identity. Load `eh_templates` by path, `write_sidecars` into a temp dir per `TEMPLATE_META` id, and `filecmp` each file against `project_templates/<id>/`.

- A plan or PR that hooks "user writes to `_user_ts`": list the writers with `git grep -nE "user_ts\[[^]]*\]\s*=[^=]"` and check each is hooked.

- A plan that adds fields to `SolverConfig`: check whether they feed `workflow_tools._network_input_fingerprint` and the investment-case digest. Inert fields (goal settings that change no LP input) must be excluded, with a test that changing them leaves both unchanged.

- A PR that widens which fields a bulk or preview path can write: check that it runs the same validators as the single-edit path (`update_component`'s `_check_investment_parts` was the #738 case).

- Byte-identity against master's tests: copy master's test file into the PR worktree and run it there (a recording pytest plugin can capture rows). Running it from the master worktree imports master's code even with PYTHONPATH on the PR, because the rootdir wins.
- A merge commit M has no hand resolution when `git merge-tree --write-tree M^1 M^2` equals `M^{tree}`.
- A delta that only adds a test can still collide in CI order. Run the colliding files in CI's order without randomisation: red with the old file, then green at the head (#1311).
- A test-only delta that "carries the OK" still gets a check of the files its PR renamed or moved code out of: grep the tests for frame names and monkeypatch targets of the moved functions (#1345: CI found `test_project_settings_autonomy` keyed on `_save_context`).

## Known container-only failures

`test_harness_provider_parity`, `test_workflow_provider_parity[*-anthropic]`, `test_profile_gen_atlite_source` (atlite is not installed), tests that need `tsam` (not installed) and `test_openpyxl_parses_uploads_with_defusedxml_in_this_environment`.

## Test quality

Probe tests that monkeypatch `_probe` can hide dispatcher-signature bugs: ask for a test against the real signature.

When a PR changes a validation guard, confirm by mutation that its test fails for the guard, not for a downstream check (#807's decoy case); the same for any test covering a guard: mutate that guard, not a neighbour (#807, #1091).

`test_json_fragments`' real-file assertion must not depend on any declaration list being non-empty.

A test never asserts a value a known defect produces as if it were correct. Assert the parts that are right, leave the wrong field to a `_pending` manifest row that names the ticket, and keep any identity that holds before and after the fix. No xfail, no skip, and no fixture chosen to hide the defect (#890, ticket 30).

A stacked or full-file mutant run can hang when the mutant lets a real solve or restudy run. Run the single targeted test with -x and a timeout.

You may start from the PR body's survivor list and `scripts/coord/mutants.py <src> <test>`. It does not replace mutating the guards the PR changes and checking which test kills each (it misses multi-line statements, decorators and non-`.py` guards).

A family-manifest PR flips a variant to `_covered` only for what its tests check. Each untested or defective annex item gets its own `_pending` row, with a ticket when it is a defect: a family whose only variant is covered reads as `evidenced` (#918, #920).

A `pytest.raises(Exception)` on a refusal is checked for what actually raises. An incidental library error (#918's pandas `InvalidIndexError`, a 500) is a defect, not a guard.

A plan keyed by a version that readers check for equality needs a test that every reader accepts each contract version (#1132 F1).

An autouse conftest fixture patches through its own `pytest.MonkeyPatch.context()`, never the test's shared `monkeypatch` (#1132).

A redundant guard layer is mutated together with its sibling when the sibling also enforces the rule; a mutant of one layer alone survives and proves nothing (#1127 M10).

A read-back that compares frames after an IO round trip normalises dtype, index names and NaN/None. It is tested on an edited network and an in-memory one, never only on a fixture loaded by the same reader (#1175 E1).

A guard whose failure is also caught downstream with a different reason still needs its own test asserting its own reason (#1225 P7).

Each part of an equality guard needs its own killing case: a mutant that drops one compared field survives a test that only changes another (#1257 F1a).

A test that compares bytes of two separately rendered .docx (or any zip) exports pins the zip clock, or compares the members: python-docx stamps each member with the current time to 2 s, and the test flakes on a tick (#1267 F1).

A "no conversion" unit test uses real rescaled units (GW for MW, kt for t), never a made-up prefix like "kMW", which a parser rejects for the wrong reason (#1271 F1).

A declared per-metric basis table ("none" vs a column) is checked both ways: a "none" claim must show the value is the same under every column (#1265 F1).

A test module that imports another module's pack-copy helper (`_copy_with`) also needs that module's cache-clear fixture: an autouse fixture applies only in its own module (#1281: `loader._cached` leaked into test_library_reference_apply).

A staleness or "unchanged" check also covers the legacy writers that recorded no input, including Library reference applies (status customised + approved_by), not only pack prices (#1281 T5-3).

A batch of mutants that runs whole suites can exceed the background limit: run each surviving or slow mutant against its targeted test with -x and a timeout (#1255).

A broken-dependency test builds its inputs before injecting the fault; otherwise the fixture raises and the code under test never runs (#1290 F1, GK A (19)).

A "never swallowed" test injects the module's own error class (e.g. `DefaultsPackError`) as well as a foreign one: a narrow `except` survives a RuntimeError-only test (#1290 F2, GK A (19)).

Pydantic `Field(ge=…)` refuses NaN but accepts inf. Check every unbounded float for `Finite` (#1320 F1).
- A cleanup that reads a render-time ref after unmount acts on stale state; read the store at cleanup (#1328 F5).
- A fingerprint or "leaves the inputs alone" test reads the session's own context, never `get_active_context()` from the test thread, and is shown red under a writing mutant (#1353).
- A unit guard compares the asset's real (bus) unit, never the catalogue unit with itself. A list, a card and the drawer show the same unit for the same field (#1347, #1353).

## Rulings

- `profile_location_missing` skips uploaded and network_native profiles (`readiness.profile_kind`).
- A project-scoped result-view read carries `project_id` = the active project, and 404/409 count as `no_data`.
- A source tag is read for what it means, keyed narrowly. gridspine's transformer_loading row is tagged `assumed` but its limit is the unit's own rating, so it counts under D3 only when check and clause ('equipment rating') both match; anything else fails closed. A pass that rests on recommended measures shows them and says whether the IC costs them (#1172).
- A run profile whose approval envelope lists `run_sensitivity_sweep` or `run_eh_study` needs its own GK review. A sweep's cases[].changes create child projects with arbitrary edits that no edit bound limits; admit such a run only with per-case bounds or a card per case. An envelope admission must also refuse any `*project*` argument that is not the run's own project (#875).
- Builders record a GK plan GO's conditions in the issue file's `## Comments`, so a rotation does not drop them.
- A plan GO for work over one reviewer area or about 1,500 changed lines (excluding generated files, shots and fixtures) names the slices, one PR each (PR-SIZE-1).
- A PR that changes a stored format (e.g. the run manifest MAC): existing readers see byte-equal output (strip the new field on read), and a pin test shows the other MAC domains are unchanged.
- A "covered" manifest row that says something is refused needs a test of each tool it names (#922 claimed "unknown asset moves nothing", and two tools emitted frames).
- Measure a cap raise downstream: #927 found `_assurance` cut from long checked results; it now goes first, like `_edit_receipt`.
- A chat tool that wraps a route handler through `_route` and turns a non-error status (204) into a refusal needs a test of that refusal: #939's mutant dropping the 204 guard saved a 0-byte .xlsx and passed every test.
- A PR that adds custom (non-PyPSA) component columns the LP reads adds them to `_network_input_fingerprint`, appended only when present so existing fingerprints stay byte-identical, with a pin test (AS-02).
- A new defaults-pack version becomes `load_defaults_pack()`'s default for every unpinned caller: the PR lists those callers and tests that the previous version's rows are byte-equal (AS-02).
- An exception subclass that narrows a refusal kind (#971's ProjectDeleted under AccessRevoked) is checked against every caller of the raising function: only the intended handler tells the two apart, so no existence oracle opens.
- A runner that solves a private network copy binds `PyPSAService.solving_context(<private ProjectContext>)` around the transforms, the solve and the restore; otherwise `mark_transient` and `clear_transient` hit the project ctx (#992).
- A test that skips without tsam uses `pytest.importorskip("tsam")`; cloud containers have no tsam.
- A browser journey that flips a manifest row to covered waits on a locator specific to each screen effect it claims, not on text that may already be visible (#998).
- A route that sizes or solves a named project's network reads its solver config through `routers/projects.py::_solver_config_from_dict` (pack-only import-cap strip, lpf coercion, invalid-goal drop) and never forks it. An unbuildable saved config is a 422, never a silent default (#1009).
- An X/R-dependent verdict never passes on an assumed X/R alone; while X/R is assumed, a pass also needs the X/R-free bound (AS11B-RVC-1).
- Voltage-form direction depends on the P/Q mix: hand-check with both P and Q > 0, not only P.
- A typed refusal needs a fail-closed test at the catching site, with a base-class mutant that the test kills.
- An inflow-fed unit keeps its charge side at 1.0 even with a pump.
- The split-storage reverse mapping is exact only for the migrate layout; a hand-built or add_split_storage layout is refused, not approximated (SPLIT-COST-1).
- A gate that infers deployment shape from argv or env fails closed behind a process-exclusive lock: `python -m uvicorn`, `gunicorn -c` and `GUNICORN_CMD_ARGS` are invisible to argv (#1051).
- A deadline exit (timeout, grace period) settles with its own timer and a boot sweep, never only on the next touch, and the boot sweep honours the replica pin and lease (#1058).
- A capture that reads a shared live slot (`_state[key]`) checks the identity of the record it publishes, under the slot's lock (#1038).
- "Fail closed" names a cross-process mechanism (`durable.file_lock`), never an in-process `threading` lock (#1070).
- A requirement or bound check counts "cannot read" and an incomplete or truncated card as a violation, never as no constraint (#1079).
- A fill or admission whose value could come from the model is bound to a source fixed at the grant; a set of several candidates (tariffs) is the user's choice, on a card (#1072).
- A callback under a process-global store lock never takes a project lock; the order is mutation, then solver_state, then store, with a two-thread timed test shown red (#1079).
- A capture verifies that unlisted inputs are ABSENT, not only that listed ones match; a "not applied" flag counts only when it is exactly True (#1083).
- A compare-then-write against files whose writers share no lock re-checks after the write and settles not-applied on change (#1083).
- A cross-process ledger write also checks lease ownership; a file lock alone does not stop a stale process whose peer saves without it (#1088).
- A `Thread.start` check does not pin "before the registry insert": pin the publish point itself, by wrapping `solver_state` and recording at the insert (#1077, #1085).
- A unit-precedence rule (explicit unit vs catalogue) needs a case where the two disagree, e.g. a tonne-catalogue carrier with an explicit MW (#1057).
- The frontend types a server field from the server's own return shape; a fixture of the wrong type can pin a defect (#1060 `unavailable_member`).
- An engine loop's solve count is `solves_used` + `probe_solves` + any restore-final re-solve. The h/yr LOLE goal goes through `reliability_goal.loop_goal` with `metrics.horizon_years(n)`, never `eh_study`'s nyears (SH-05).
- A combined pytest run of the tornado route suites takes ~630 s: run them per file.
- A registry that changes what an unlocked reader sees registers only when the caller owns the mutation lock, counted re-entrantly by depth (#1133).
- A name derived from a user-capped name is never truncated: cap the input, or refuse the collision (#1127).
- Provider stop reasons map to "truncated" through an allow-list, so an unknown reason reads truncated. An echo bound keeps a spoken answer from its start, and a verified-outcome block goes first in a tool result (GK B (25)).
- A revalidation or outcome stamp that compared nothing never reads current or completed; it gets its own state (#1170, unanchored).
- A check compares only the fields its independent read supplies, and names the rest as uncompared (#1170, revision).
- A read-back lists a field as uncompared (model-facing only) only when the apply does not write it; a field the apply writes and the independent read can supply is compared (#1275: detach and undo_detach write group memberships, which the scene read supplies; refines #1170).
- A "done" count includes only rows the call changed, never rows already present or left as they were (#1175 E2, the S2 W1 analogue).
- A reader of the island sidecar states whether it takes the raw or the validated config, and its caller passes that one (#1172).
- An adequacy proof and its cost leg describe the same fleet. An extendable candidate with no size reads `not_shown`, never `fail` (#1172).
- A grant freezes only what the card showed; a field the card did not show stays outside the grant (#1257 F1).
- A 409 detail that changes from a string to an object is checked against every frontend consumer of that route (#1261 R1).

- A directory close (`.closing`) covers every lock under `reports/`, including new report ids and side stores such as `_charts`; no writer under it uses `mkdir(parents=True)` (#1373 D1, #1378 K1, GK B (46)).
- A test for a ticketed defect asserts only what holds under every fix the ticket allows, "refuse" included (#1372 L1, GK B (46)).
- A card shows every value its approval digest binds; a list or series is never summarised as a count (#1379 F2, GK B (46)).
- An apply-then-read with nothing moved reads fresh; stale compares against what was recorded at approval (#1375 D1, GK B (46)).
- A linked quantity clashes with a ledger stream only when that stream prices the same quantity. A served load meets the bill (grid import) but not an EaaS fee (the same delivery). The bill must stay import-only, pinned by a test (BC-04 F1, GK B (47)).
- A test's expected value is never built from the table under test. Expected units and labels come from the backend source of truth, or the mutant survives (#1379 PATH_WORDS units, GK B (47)).
- A lease guard has a killing test for each of its parts: owner, an unexpired lease (a stalled holder writes nothing before settlement), and the claim's queued status (#1389 G1, G2, GK B (47)).
- An access check that runs before a read is repeated at write time for every link the write records (#1389 G3, GK B (47)).
- A persisted mark or record that readers branch on is normalised by one reader. A malformed shape reads as the fail-closed state, never a 500, a character split or a silent default (#1390 F2, GK B (47)).
- An "is current" or no-op flag is an exact compare, with a server test at a value equal only after rounding. A mocked client flag pins nothing (#1386 A3, GK B (47)).
- A solve-like check's revision and its network copy are read under one lock, with a test where an edit lands right after the lock is released (#1384 N1, GK B (47)).
- A reader of saved settings it cannot parse (non-dict JSON, wrong-typed fields, [] or null) names them as unreadable, never as empty or "nothing on" (#1384 N2b, GK B (47)).
- A check that must run under a lock (no check-then-act window) has a test that sets the condition at lock entry (wrap the lock). The test is shown red with the check moved above the lock: a test that sets the condition beforehand passes either way (#1378 K1b, GK B (48)).
- A difference or ratio of two finite figures is checked for a finite RESULT too (a tiny divisor, opposite extremes), not only for finite inputs. Under allow_nan=False an inf is a 500 (#1392 T2, GK B (48)).
- A survivor called "equivalent" because two quantities "never equal" is checked against what the guard actually compares (e.g. a clamped min(), not the raw value). A card sentence behind such a guard is pinned both absent and present (#1398 A1, GK B (48)).
- A scheduled trigger that checks "not yet fired" and then creates a job carries a unique fire key, or takes the check and create under one cross-process lock. A one-live-job index does not stop a second job once the first settles. Test the race (#1401 T1, GK B (48)).
- A PR that adds or renames run-profile levers runs `test_harness_run_monitor` at the trial merge. Its envelope-words test catches a lever name with no NAME_WORDS entry (#1398, GK B (48)).
- A check whose total compared nothing (zero rules, no site named) never reads covered or pass; it reads gap or not_evaluated (#1409 F1, SH-33, GK B (49)).
- "Stated targets" coverage means evaluated, not met: a failed warn rule stays covered (#1409, GK B (49)).
- A digest gate enters a map or flag only when it changes an outcome, never on non-empty input (#1411 F1, GK B (49)).
- A per-file exemption in an AST guard is keyed on the function or node, never the whole file (#1410 F4, GK B (49)).
- A no-map or fallback selection by stream refuses whenever an asset-sourced slack line could be the same quantity (#1411 R, GK B (49)).
- Finance never books volume beyond what a solved LP period served. A per-year volume factor scales the cost lines tied to dispatched volume together with the revenue lines, never revenue alone, and a line whose volume class is unknown refuses (fail closed) (homer-parity 04, GK B (50)).
- A KPI never reads a value the solve did not produce. A component missing from its dispatch frame (added after the solve) reads None, never p_set, 0 or an inference from neighbours. Fixtures model a solved network rather than the KPI guessing (#1424 A1–A5, GK B (51)).
- An outcome or extra-edit allowance is as narrow as what the write path writes: a cell write owns only its own provenance store entry (#1431 @191e64ed, GK B (51)).

- A gate that reads a product shortfall uses `process_products.shortfalls` with the run's own solve's `last_lost_load`, never `product_role_generators(n, "shortfall")`. Role-only misses a solve-time capture slack and fails open. A flagged entry (name fallback, stale or missing capture) is no evidence (#1429, GK A (24)).
- A sign<0 component that can inject (p_min_pu<0, static or series) is counted on its injecting side gross, through an aux y ≥ −p scaled by |sign|, in both the LP row and the KPI. A warning alone is fail-open (#1424 R1, G4, GK A (24)).
- A KPI fallback for a missing dispatch column fails closed (None). It never substitutes p_set or a sum over neighbouring components, since each guessed probe misread either way (#1424 B1–B3, GK A (24)).
- A test that only bounds a value (`>= target`) does not pin a guard: assert the exact value at binding, or the classification, so a mutant that loosens the guard fails (#1424 G2, GK A (24)).
- An over-bound refusal for a wildcard lever is tested per instance, and the wildcard is checked against the built template so no never-lever matches (#1429 B1, GK A (24)).

- A per-kg premium or incentive on the same served quantity is not a sale. Never link it beside the main sale: its share sums into f and drops the whole lost-production line (#1436 F1, GK B (52)).
- No capex line sits in two maintenance-category share bases (insurance exempt), and a share base is never only a replacement lump (#1436 F3/G2, #1441 H3, GK B (52)).
- A typed volume that earns revenue (a premium, GOs) is the verified volume expected, never above what the results show served (#1436 G1, #1441 H2, GK B (52)).
- Moving a short-circuited compare into an evaluate-all verdict can add IO under a lock: keep the order and stop at the first break (#1443 K3, GK B (52)).
- A no-promote lease release must not leave a pending utterance that a later admission then promotes (#1440 O5′, GK B (52)).
- A table-edit compare is per cell, never a multiset (LC-43a T1, GK B (52)).

- A detection that reads a bus's supply (mainland, supply bus, unattributed source) leaves out slack Generators (`slack_generator_mask`, `is_slack_name`). A persistent load-shedding or DSR slack is not a supply (#1461 S1, GK A (25)).
- A fleet split at a trusted import Link (hub_side) carries its grid-side asset set into every comparison against a copper-plate payload. Such rows are left out by scope and named, never counted as an absent-row mismatch, and never silently dropped (#1456 C1, GK A (25)).
- A refusal for a never-failing (firm-block) unit says that its credit would restate the assumption. It never says that nothing can be removed (#1456 C2, GK A (25)).
- A pre-solve network repair is pinned as not-an-edit (fingerprint, revision, undo), with a mutant writing a non-default value. Every solve call site is covered by an AST guard keyed on (file, function) (#1457, GK A (25)).
- A verdict "within tolerance of the goal" is computed from the draws and weights that produced the estimate, never from the requested draws or network weights. Its resolution is one more draw as heavy as the heaviest used draw, floored at one shortfall hour at the heaviest snapshot. A new loop status gets an explicit mapping in every status reader (adequacy-loops 04 D1, D3, D7, GK A (25), (26)).
- A spy test that pins "the draws actually used" runs at least 2 batches with an early stop, n ≠ requested draws, and the heaviest draw in an earlier batch. A single-batch run cannot tell the used count from the requested count (#1463 F1, GK A (26)).
- A new terminal loop status is tested at the runner level (restore flag, final/nearest, verdict copy), not only in the controller (#1463 F3, GK A (26)).
- A date answered at model-period resolution discloses its true window: [earliest, reported]. earliest is the start of the earliest earlier period that was partly energised (max > 0) while load was in service, clamped by the first COD and the project start. Otherwise the date is exact. Never "up to a period earlier" (#1474 R1/R2, GK A (26)).
- A thread-local handoff is cleared by its consumer on every outcome, success, refusal and raise alike (#1477 F1, GK B (54)).
- A bulk write applies its side effects per target, never through one shared coerced dict (#1466 D1, GK B (54)).
- A bulk write that touches derived-input columns (composite cost parts) re-derives per target through the same derive as the single edit, so the network-input fingerprint and the LP agree (TCU 08; extends #1466 D1 and #738, GK B (58)).
- A plain-text refusal keeps a structured kind; the mutant that widens the check to the base class in `isinstance` is killed (#1466 D2, GK B (54)).
- When a bounded-try lock is busy, a read says "network busy" without comparing, never stale (PG-09 Y1, GK B (54)).
- An evidence or probe record that a later gate will trust binds a digest of the exact configuration that gate checks, plus the code version (#1483 F3, GK B (55)).
- A lock test that wraps lock entry pins only "the read comes after entry". When the property is "held across the whole read-modify-write", a second writer hooked inside the read must be shown to wait (#1479, GK B (55)).
- A parity or "unchanged vs master" fixture compares exactly (==); a relative tolerance on values that should be bit-equal hides drift (#1466 F1, GK B (55)).
- A `not_via_chat` word that is also a component name (`store`) counts only in its verb position; the component asks are tested as non-hits (#1480, GK B (56)).
- A persisted timestamp or number that a gate compares is checked with `isfinite`: `NaN > limit` is False, so the gate fails open (#1505, GK B (56)).
- A template's committed sidecar hash is written only by its generator, and native byte-identity holds (#1492, GK B (56)).
- A cache keyed on a revision is safe only if every writer of a hashed input moves the key after its write. A bump before the handler lets a poll cache the pre-edit state (#1464 F1, GK B (53)).
- A polled freshness read never blocks on the mutation lock, and never reports stale only because the lock was held (#1464 F2, GK B (53)).
- A typed refusal's status code is pinned by test wherever a manifest row claims it (#1452 I1, GK B (53)).
- A broad `except` that turns parser failures into a 4xx logs the traceback, because it also covers our own mapping code (#1452 I2, GK B (53)).
- An admission check that a worker repeats must be repeated under the lock where the effect (a solve) happens (#1454 F1, GK B (53)).
- A per-step marker set around a dispatch is cleared in `finally`, with a test that includes a raising dispatch (#1454 F2, GK B (53)).
- A preset note never prices a cost that a linked row also prices (#1462 F1, GK B (53)).
- A key-scoped restore makes the outcome check compare only the restored keys (UM10 K3, GK B (53)).
- A solver-config write that touches only fields in `reliability_goal.NOT_LP_FIELDS` need not bump the network revision, provided the fields are dropped from `goal_free_config` with a pin test that the fingerprint, adequacy hash and IC digest are unchanged, and every reader of those fields keys its staleness on its own inputs hash, with a test. Any other solver-config write still bumps (refines LC40-COUNTER-1; owner LC40-COUNTER-2; #1467 C1, GK B (54)).
- A gate that compares session-scoped evidence for a project refuses with a typed reason when that project is not the session's open one; it never compares across projects (#1514 F1, GK B (57)).
- A new guard on one entry point covers every entry point that sets the same state (`start_task`'s run path and `resume_task` as well as the switch path; #1515 F2, GK B (57)).
- A tool-error-kind fragment with surface "banner" adds its frontend `TOOL_ERROR_BANNER_KINDS` and `KIND_COPY` entries in the same PR (#1515 F1, GK B (57)).

## Engineering rules

- Grid source impedance derived from an entered S_k'' carries the IEC 60909 voltage factor c (Z = c·Un²/S_k''; S_sc2 = S_k''/c), in every screen: unbalance, the flicker note, the impedance scan.
- TDD and other ratio screens (Isc/IL) use the entered S_k'' without the c factor; `td.STRICTER` is only for a band computed from S_sc,min.
- A shipped demo limit that is an IEC planning level says so in its clause: "planning level, not an emission limit allocated to this installation".
- A new scorecard input read from a component is registered as an editable field end to end (FieldSpec, model, schemas, attrs_doc, fieldLabels, fixture) in the same PR.
- E1 growth placeholders: setting `nh3_delivery_tpd` converts t/d to MWh_NH3/h (× 5.166/24), with a test.
- A handler that `pd.concat()`s user-uploaded series survives members that cannot be aligned (a tz-aware index next to a naive one, a repeated timestamp) and reports a gap, never a 500 (#868). Test both.
- A smoothing tier's latency has one source, `spectrum.store_latency`: a given override, then the store's `control` column, then the technology default. AS-07's sheet and AS-09's tier split both read it (AS-15).
- A trace-sourced latency band uses max(1/T, f_c), never f_c alone: a trace's f_c can fall below 1/T and loosen the check (#988).
- A solve-like runner that bypasses `run_simulation` solves the project's own LP through the shared wrap-chain helper (`solver_service.build_lp_chain`, from AS-06 #992), and names per setting any pre-solve step it does not reproduce (island apply, commercial PoC writer, user code); a blanket note is not enough.
- A runner that defers transform restores restores per round; it never holds every solved copy at once (#992).
- A guard that refuses on "not a DatetimeIndex" is probed with an integer-index (RangeIndex) upload; RangeIndex-snapshot networks are valid (#997).
- Every solver-config write (routes, loop holds) bumps the network revision; a loop's own hold re-captures its record's revision, and the hold path has its own test (#1001, #1008).
- `goal_free_config` hashes finance and commercial: they belong in `_network_input_fingerprint` (#1001).
- A storage availability rule treats inflow-fed hydro separately: an inflow-fed StorageUnit keeps dispatch-only availability and is named in `storage_notes` (#1010).
- A PR that rewords an exception message runs `git grep "<old text>"` for substring matches on it; a change to `adequacy/levers.py` also runs the EH suites (#1010).
- A split-storage reader handles a split whose charger and discharger sit on different buses; `storage_inventory.results_splits` keeps such splits out (#1012).
- A report job is tied to a harness run (run_binding, charged to the run's budget) only by the harness's own explicit launch; the route and the chat tool never infer a run from state (SH-07). A human request is never strict. The assistant's own chat report tools run strict (AA-05 S4 P1) through an in-process switch no route field reaches, without a run binding.
- Pin the publish point, not `Thread.start` (#1077, #1085).
- A unit-precedence rule needs a case where the units disagree (#1057).
- Frontend types follow the server's return shape (#1060).
- An engine loop reports its solve count; LOLE goes through `loop_goal(horizon_years(n))`. Run the tornado suites per file.
- An engine loop's solves = solves_used + probe_solves + the closing re-solve whenever it ran, on every path (`_restore_closing` runs on all of them, not only restore "final") (#1123 Q1).
- A `runs` entry that lists a tool for the harness's own step must not admit the same tool on a model turn; probe `_refusal` with the grant (#1123: run_margin_loop admitted, its solves uncounted).
- A record identity check (started_at) needs a test with the activity bindings cleared (after takeover); otherwise the binding's origin check masks the mutant (#1123).
- A flag borrowed to reach an existing code path (eh_process on a gas boiler) also enrols the component in every other reader of that flag; list the readers before accepting it (#1142).
- For a wording-only or ruff-only delta, compare ASTs with strings blanked rather than re-running mutants (#1142).
- A multi-term credit cap needs a test per term: each term alone binds the cap while the others do not.
- An energy or tonne sum needs a test with non-unit `snapshot_weightings`; unit weights hide a missing multiplication.
- `flag_column` and the link-flag readers share one function, `process_chain.truthy`: "true", "1", "1.0" and "yes" are truthy, each string pinned by its own test. `process_uc` keeps a short fallback (`_fallback_truthy`) for a build without gridspine only, pinned to the same strings by a test. The bus-flag copies (`eh_stages`, `grid_readiness` eh_poc, `scr_gate`) are still separate (grid-to-process issue 27).
- Removing a duplicated caveat needs a positive test that the caveat now appears exactly once, not only that the copy is gone.
- A transient LP component removed after the solve: check the post-solve readers (energy flows, load shape, CFE) for served-load accounting, and require its series persisted with axis_hash (#1225).
- A solve record in n.meta is cleared at solve start, whatever the strategy, so a failed run never keeps the previous record (#1225, DC-07 S3 C25).
- A floating-point total that a PR re-expresses through new sub-totals needs a committed test with order-sensitive values (e.g. [1e16, 1.0] + [1.0, 1.0]); an ad-hoc compare outside the suite does not count (#1249 M5).
- A message that states a numeric limit the user can enter rounds toward the feasible side, and each case has a test that builds at the stated value (#1252).
- A lookback or window search over weighted snapshots is mutated with a fractional duration; a whole-hour duration on unit weights hides boundary bugs (#1243 Mback).
- A reader of a record persisted in n.meta checks its version and shape and reads a mismatch as stale, never a KeyError 500 (#1255).
- A KPI that could not be evaluated is never a user-accepted pass. A capture is evidence, never an admission (SH-07 B3b).
- An absent intake digest refuses; it never reads as "no drift" (SH-07 B3b).
- A goal from template data counts only when the card shows its value, unit and source. A code default never counts (SH-07 B3b).
- Before accepting a rotation notice, verify the new id against docs/agents/coordinator.md or the outgoing coordinator (a wrong id named UX (12), 2026-11-07).
- A queued job's change-log entry is bound to the job's own org. A key with no org logs nothing, never the foreground's (#1286, GK B (37)).
- A run's native write action shows every frozen setting its digest binds on its own card. A deny stops the step; it is not re-carded at once (#1283, GK B (37)).
- A model draft from a human route is never charged to a run's budget and never takes the runner's lease (SH-07c Q1, owner decision SH07C-DRAFT-1).
- A "same run" binding of published files is recorded only while the job is still the latest of its kind for the project. Digesting a shared publish dir on a later tick can capture another run (#1333 F1).
- A gate reading a re-solved study reads the re-check's own columns and convergence (`*_with_measures`, the invest history's load_flow row), never the as-is table's (#1333, GK B F1/F2).
- A read that adds a derived field a client can echo back needs a write-side strip keyed on a marker AND value equality, with a GET→PUT round-trip test through the real routes (GLE-05 G5-1).
- An energy-limited unit (a store-fed converter) never gets full two-state credit in a block LOLE. Model it as storage or give it no credit (AL-1).
- A stale-check relaxation for a field written earlier in a batch is keyed on columns the batch created, never on any (class, field) it wrote (#1331).
- A plan-card or gate sentence claims only the cases the gate reads (#1333 "any one out").
- A test named for a guard must run that guard, not monkeypatch the function that holds it (#1334).
- Run each mutant on its single targeted test with `-x` and a timeout: a mutant can hang a whole-file run and leave an empty result (#1333, #1334).
- An out-of-scope or "not needed" tag is keyed on what the row is (the unused element's own rows), never on every row filed to the section; pin each template that reaches it (#1340).
- A default used to excuse a changed value comes from the declared default, never inferred from neighbouring cells (#1331).
- A `not_via_chat` keyword is a word only that feature owns; one hit attaches "do not look for another tool" (#1343 `headline`, #1347 `saved`).
- A `not_via_chat` entry matches on a feature noun AND an ask word, with real tool-doable goals tested as non-hits. Excluding one word at a time does not converge (#1343 and #1347 took three rounds each).
- A receipt row for an item that never ran has its own state; "not confirmed yet" is only for an item that reached its gate. An unticked row stays `unticked` and uncounted whatever stopped the set (#1352).
- A strip or summary gate calls the answer path's own predicate, never one of its inputs (#1343: the profile list without the mode).
- A cap on a list carries the true total, and every printed count comes from the total, never the list length (#1353).
- A read-only route that reuses chat-path readers catches the chat path's exception set per item, so one busy lock degrades one card (#1343).
- A PR that makes a lock's hold longer re-checks every waiter's bound on that lock (#1345).
- A reviewer rule for visibility ("admin sees a nominated item") is not reused as a rule for use (#1347).
- A solver ending is judged on its termination CONDITION, never on linopy's status: linopy maps time_limit, iteration_limit, suboptimal and imprecise to status "ok". Test with a real time limit, not a mocked ("warning", …) (#1361 F1).
- A fuel-fed firm unit is bounded per input BUS: sum the draw of every port on one bus before dividing its fuel, and check every input port (bus0 and each busN with negative efficiencyN), not only bus0 (#1341 F1/D1).
- A check that needs "the mainland" or "the island" defines the island from its own buses, never from a tag on one external bus (#1361 F3).
- Review through a subagent: it reads the diff, runs the trial merge, tests and mutants, and returns file:line findings; the gatekeeper reads only the hunks those point at (GK B (42) and (43) each reached 300k in about 80 minutes).
- One subagent per PR with a 30–40 line report costs about 10–15k of the gatekeeper's context per review. Re-review rounds are what add up, so ask the builder for one push and give the property plus the test, not the fix (GK B (44)).
- A share or ratio over weighted snapshots needs a fixture with uneven weightings inside one period: uniform per-period weights cancel in a ratio, so a dropped-w mutant survives (#1411 B2, #1424 B1).
- A per-hour clip mutant on a slack is killed on a multi-load bus; on a one-load bus the share is 1 whatever the clip (#1411 B1).
- A test that names a physical feature (a "store-bearing bus") has that feature read by the code under test; a decorative component proves nothing (#1411, GK B (49)).
- A new module-level gridspine import in `pypsa-gui/backend` is guarded with the existing pinned fallback (`process_uc._fallback_truthy`), never a new copy; run `tests/test_packaging_requirements.py` on the PR head too (#1388).
- A variable term on the relaxing side of a ≤ row (a draw that raises the allowance) needs an upper bound; the gross-aux z ≥ p trick tightens itself only on the binding side (#1424).
- A metric that classifies sources fails closed: any non-renewable energy it can neither count nor rule out makes the value None with a reason, never a clean number (#1423 F1′/F1″, #1424 F1/R13).
- Test fixtures for a follower or reader use the record shape the real writer saves, never a hand-made shape (#1427 F1/F3).
- A share s that scales a linked revenue line scales that bus's lost-production drop by the same s (f × s, capped at 1, summed per bus): a shortfall counts once, and s = 0 means no link (#1430 P4, GK B (51)).
- `linked_share` is a commercial sold share only. A year-varying share used as physical lease-up is a volume factor under ruling 6: it is refused, or never offered, until the dispatched-volume cost lines scale with it (#1430 F2, GK B (51)).
- A spy test that pins "the draws actually used" runs at least 2 batches with an early stop, n ≠ requested draws, and the heaviest draw in an earlier batch. A single-batch run cannot tell the used count from the requested count (#1463 F1, GK A (26)).
- A new terminal loop status is tested at the runner level (restore flag, final/nearest, verdict copy), not only in the controller (#1463 F3, GK A (26)).
- A date answered at model-period resolution discloses its true window: [earliest, reported]. earliest is the start of the earliest earlier period that was partly energised (max > 0) while load was in service, clamped by the first COD and the project start. Otherwise the date is exact. Never "up to a period earlier" (#1474 R1/R2, GK A (26)).
- A "tie open" or "off-grid" decision reads the network's own connection, as SH 40's structural PCC rule does (`_open_tie_rating` / `pcc_tie_open`): only Links at the PCC, all held at 0, no Line or Transformer, and a grid generator decides only when no Link touches the PCC. It never reads a label, and never an `all()` over a set that may be empty (#1516 N1/N2, GK A (27)).
- A sizing or loop runner that reports a cost derived from the objective reverses the objective scale the way `run_simulation` does (`_rescale_results_for_objective`), with a test under auto scale and a user scale ≠ 1 (#1466 A2-1, GK A (27)).
- A per-unit LP share whose exact form is a ratio of variables uses the share over the fixed units only (conservative) and gives extendable units the aggregate row only. The screen still judges them per unit, and the facts name the gap (#1486 R1, GK A (27)).
- Loss data from an autotransformer source, applied to a unit whose winding type is unknown, is scaled by the co-ratio, states "autotransformer assumed" and discloses the two-winding multiple (#1500 C1, GK A (27)).
- A route that writes to a project's live network matches `ctx.loaded_project == proj.name` exactly. The `in (None, name)` form is for reads only (#2136 M1, GK A (40)).
- A refusal that guards a project's writes against a running study checks that project's own resident context (`get_context(registry_key)`), not only the active one (#2091 delete, #2136 M2, GK A (40)).

## Standing rulings (GK B 59, recorded 2026-11-17)

- A raw edit of composite investment parts moves the network-input fingerprint. A test pinning the opposite is a defect pin (#1547; extends #1533 T3).
- After a discount-rate change, any write to a priced composite row re-derives it from its parts. That is intended: the stored cost becomes true, and the staged LP is bit-identical either way (TCU 09 N3).
- A bit-identity claim is tested with an inexact operand pair (e.g. 0.187/0.4), exact `==`, at every site. Replacing `x / y` with `x * (1/y)` is not bit-identical (#1538 F1).
- A race fix is pinned at the call site that reads the shared value, not only in the callee. Mutate each call site (#1548 F1, #1543 F1-t).
- A guard with two parts ("differs from base" AND "equals new") needs a case where only the first fails. A test that trips the second part first leaves the first unkilled (#1544 F1/F2).

## Standing rulings (GK B 60, GK B 61 and GK B2 1, recorded 2026-11-17)

- A dependency or derivation table is pinned by exact equality per knockout (#1559).
- Dedupe is tested with a real duplicate, backend and frontend (#1559).
- A read-back applies the write path's normalisation before comparing (#1555).
- A validator checks at the writer's parameter, e.g. the effective discount rate (#1555).
- A vitest/jsdom "no unhandled rejection" claim is tested via window `unhandledrejection` or by asserting the rejection is consumed (#1556 F6).
- A retry counter resets only on progress that survives dedupe (#1556).
- One targeted mutant per added guard replaces a multi-hour full mutant sweep (#1544, #1561).
- A display scale the client applies before a write, where the scale depends on server state (e.g. a bus unit), is enforced on the server: the write carries the basis the client assumed and the server refuses a mismatch against the post-patch state with a typed 409. Cache invalidation alone never closes it: races, revision rewinds on restore and in-form edits each defeated it (#1565, GK B2).
- A FastAPI `Header`, `Query` or `Body` parameter on a route function that tests or code call directly is declared `Annotated[T, Header(...)] = default`, never `= Header(default)`; a direct call otherwise receives the FieldInfo object (#1565 B1, GK B2).
- A card may name a bound item by a label in place of its engine id only when labels are unique (case-insensitive, non-blank, refused otherwise) and the digest binds id and label together. Content hashes may stay off the card when the card names each item the hash covers; the hash binds the identity of named content. A bound scalar the card does not show (e.g. a cap) is shown, or not bound (#1575, GK B 61).

## Standing rulings (GK B3 (2) and GK B3 (3), recorded 2026-11-20)

- A listing that gains a per-caller field (e.g. `started_by_me`) adds its query root to `USER_SCOPED_ROOTS`, with a test that fails without the root, and client stores reset on a user change (#1716).
- A test asserting "a click writes nothing" waits a tick and a microtask before it asserts: a deferred write passes a synchronous spy (#1757).
- A cost shown in the UI names whose cost it is (the whole system's, not the component's) and its basis: per year on `single_period`, discounted over the plan on `npv_multi_period` (#1752).
- A size shown from engine sizing rows uses the asset's bus unit, never hard-coded MW/MWh (#1734; extends #1347/#1353).
- A merge whose hand resolutions are only in another reviewer's scope: re-OK your own scope, and name the hand-resolved files for the other reviewer (#1673).
- `_save_context` rebuilds `metadata.json` from an explicit dict, so a key it does not list is dropped on save. A PR that writes a new `metadata.json` key carries it through `_save_context` from `_carry_source_meta`, like `_carried_settings`, under the same `_saves_its_own_directory` rule. Tests fail without the carry: apply → save, Save-As and Save-a-Copy into another directory, and save → export → import → save (#1709, GK B3 (2)).
- A cleanup keeps everything the import accepts, judged on the same set. Library copies are pruned only against the sidecar pins (`library_refs.json`) ∪ `collect_pins(solver_config.json)`, and nothing is pruned when either file is unreadable. A test keeps a copy that only the config names, with no sidecar (#1689, GK B3 (2)).

## Standing rulings (GK A (32), recorded 2026-11-20)

- A gate that admits on a frozen input binds the exact input's digest, never a summary of it (e.g. min/max per period). A test shows a reversed ramp with the same min/max is refused (#1773 E4).
- A value read under a start lock and acted on by a worker after that lock is released is re-read under the lock the worker captures its revision under, and the worker fails on a mismatch (#1772 D1).
- An input of unknown reliability (e.g. a no-data feeder) is taken as failing (q=1) wherever it lies on any supply→critical path. Those paths are found exactly (node-disjoint paths), never by sampling a few cut sets. A far side fed only back through the pocket counts as not supplied (#1729 R2′/R2″).
- A byte-identity pin compares against a literal value or master's function, never against the same code run with an input monkeypatched to None (#1773 W1).

## Standing rulings (GK B 68, recorded 2026-11-20)

- A builder that cannot see the plan conditions it was given gets them from the GK, verbatim. The GK recovers the text from the setter's transcript (`list_events`) and sends it; a restatement is not accepted, even the builder's own (#1773 dropped clauses and changed W5).
- A new top-level route prefix (e.g. `/api/workbook/`) skips every `/api/io/` middleware gate (undo, foreign-lock, harness-run, solver, live-study), and no middleware caps uploads (`read_capped` is per route). The plan justifies each skipped gate, with a test, and the route calls `read_capped` itself (S2 excel plan G2/G3).
- A hand-resolved merge that combines two features (e.g. #1712's sectioned wrapper plus the every-entity branch) gets a test pinning the combined behaviour, and the mutant run covers the resolved hunk. Moving the branch found that the sectioned path missed the gap line (#1712).

## Standing rulings (GK A (33), recorded 2026-11-21)

- A sizing or loop runner that skips the commercial layer admits a `commercial` block only on an allowlist of keys with no LP effect, never a deny-list. A test refuses an unknown key (#1711: a tariff adds €/MWh to the import Links' `marginal_cost` at solve time, which the loop does not apply).
- A tolerance boundary test pins the literal tolerance, never the code's own constant (#1786 M6a).
- A test of "an order change is refused" uses an exact permutation (`a[::-1]`), never a re-generated series (#1773 E4).

## Standing rulings (GK A2 (4) and GK A2 (5), recorded 2026-11-21)

- A pack never declares a channel it does not record (GK A2 (4)).
- Two modules that share a file format get a writer→reader contract test (GK A2 (4)).
- A contract error in one case reads "unknown" for that case only. The other cases are still judged (GK A2 (4)).
- An open-tie screen reads "not evaluated" (GK A2 (4)).
- An importer lists its defaults as assumed. A text value in an int field is a format error that names the field (GK A2 (4)).
- When formats share a file extension, each format sniffs the content. A file that two formats claim is refused, and the refusal names both. Any fallback is an explicit flag, never "this format has no sniff" (#1731 X6).
- A sniff or a reader turns any parser failure into a format refusal, never a raw exception (#1731).
- A written file that needs a sidecar marks itself, so a reader refuses it without the sidecar. Hand-written files are unaffected. An importer takes the sidecar from the files it is given, not only from disk, and never reports a sidecar it used as unread (GC-19 #1743).
- A docstring "known edge" states today's behaviour, and the edge is filed as an issue (#1742).
- A test of a mapping compares whole dicts against a hand-written mapping, never against the code's own constants, and includes a blank value (#1767, #1790).

## Standing rulings (GK A2 (6) and GK B2 (4), recorded 2026-11-23)

- A table entry's skip is honoured by every op path, the bundle zip included (GK A2 (6), #1577).
- A pack table never shows a judged value the scorecard refused, and never shows the grid-counted number as the island answer (GK A2 (6), #1879).
- Ids print as text, never number-formatted. A judged value never prints equal to its limit (GK A2 (6), #1879 B2/B3).
- A lookup map in user-facing text has a plain fallback and a whole-dict test (GK A2 (6), #1897 N1).
- A test fix that copies a module-level pandas index into each frame can break index-name parity with `n.snapshots`; index the frames by `n.snapshots`, and copy only what `set_snapshots` and module helpers hand out (GK B2 (4), #1874).

## Standing rulings (GK A2 (7) and GK B3 (6), recorded 2026-11-23)

- Re-recording a byte-identity digest or golden after a master merge is not a clean merge. The PR names the upstream change behind each re-recorded digest, and the GK re-reviews it (GK A2 (7), #1922/#1916).
- A read that hands out a revision with content hashes the same bytes it parses, never a second read of the file (GK B3 (6), #1913).
- Every read-modify-write writer of a locked file (for example a preset select) does its read inside the same lock, not only its write (GK B3 (6), #1913).

## Standing rulings (GK A2 (7), recorded 2026-11-24)

- A screen or pack that skips rows it cannot judge uses one shared predicate in the card and the pack (`subsync_judged`). A row worse than the meta verdict reads unknown (GK A2 (7), #1930 H1/H2/J1).
- An output tree that a run replaces is staged in a unique directory per call, then swapped in by rename-aside, rename-in and deleting the aside copy. A run never clears a shared stage at entry (GK A2 (7), #1941 K1–K3).
- Exported pack text (TSO-facing) cites the engineering basis, never an internal GK or ruling reference (GK A2 (7), #1916 → #1931).

## Standing rulings (GK B4, recorded 2026-11-24)

- A probe test binds its arguments to `inspect.signature(DISPATCHERS[tool])`, so a renamed or dropped parameter fails the test (GK B4, #1932/#1938).
- An apply that re-plans binds the previewed plan's digest and refuses a mismatch with a typed 409 (GK B4, #1938).
- A "sends X not Y" fixture uses distinct literals for X and Y, so a swap cannot pass (GK B4, #1939).
- A value left unjudged because an input is assumed reads `None` / "not evaluated" on every surface, never 0 or "—" (GK B4, #1934).

## Standing rulings (GK B (70), recorded 2026-11-24)

- A guard with several parts (a text window plus a next-number bound, or thermal and electrical arms) gets a killing case for each part. A quote that fails every arm at once does not count (GK B (70), #1950 N2/N3a).
- A fingerprint or digest literal is computed on master in a fresh worktree, under the same process warm-up the test uses. In-memory template builds depend on the process's history (harness issue 226, PyPSA port-2 registration), so "fresh process" is not the same as "pytest worker" (GK B (70), #1949).
- A new item code that splits one warning across sections gets its own code, since acks key on (code, entity). Test that each one can be acknowledged on its own (GK B (70), #1869).
- A seam that tests swap for master's function keeps master's signature. Run the parity tests (`test_exact_frame_json_parity`) for any change to an encoder's signature (GK B (70), #1949 shard 5).

## Standing rulings (GK B2 (5), recorded 2026-11-24)

- A reader of a solve's results judges the solve that produced them: a record stamped at solve time, never today's draft config. A reader of a held or stored solve takes every input (state, cfg, stamp) from that solve's own record, never from the live `_state` (GK B2 (5), AA-17 A1; widened by GK B2 (6), #1963 F1, #1994 H1).
- A config that cannot be read never falls back to defaults where the defaults would show an unjudged value. It fails closed with its own reason (GK B2 (5), AA-17 A2; #1079 and #1009 applied).
- A total over parts where any part is withheld reads not available, or is labelled as excluding that part. Test it with a mixed case, and mutate each sum helper (GK B2 (5), AA-17 S1; #1970 F1).
- When the backend already words a flag into rendered notes, the frontend skips that flag and does not word it a second time. Pin it with a writer→reader contract test (GK B2 (5), #1935 F1).

## Standing rulings (GK A (35), recorded 2026-11-24)

- A pre-run gate that predicts Monte Carlo resolution judges at the draws the MC can actually reach (mc_adequacy runs adaptively to MAX_DRAWS unless max_draws is pinned), never the requested count. A comparison across points pins max_draws=draws (GK A (35), #1927, DRAW-FLOOR-1).

## Standing rulings (GK A (36), recorded 2026-11-25)

- A reader that filters a ratings/duty table on NaN must flag the bus or row as partly evaluated, naming what was skipped. Flags are joined, never one hiding another (#1980).
- An emissions override per MWh of electric output wins over a fuel-curve slope on every CO2 surface, the LP price included. The slope or the carrier only fills snapshots with no override, and the no-load fuel stays at the carrier figure (#1965).
- A switchgear short-time check refers Ith over Tk to the rated Tkr: Ith·√(max(Tk,Tkr)/Tkr) ≤ Ithr. A cable withstand uses Ith over the clearing time, never Ik''·√t (#1980).
- A solve result is judged on the termination condition, never the status alone, and a study that judges the LP forces the AC PF stage off (#1979).

## Standing rulings (GK A (37), recorded 2026-11-25)

- A firm-capacity (reserve-margin) credit for supply that reaches the site only through a grid_import link is capped by that link, as a series: min(C_upstream, C_link) × a_upstream × a_link. The cap applies to the group behind each link, not to each generator, and uses each period's active link capacity. Which supply is behind a link is derived from topology, never from names. A copper-plate firm sum that credits supply beyond the PoC's rating is a defect (DC 01 PR2b-0).

## Standing rulings (GK A2 (8), recorded 2026-11-26)

- A strength row (SCR, ESCR, WSCR) judges the finite worst over the outages that do not island the PoC. It names each islanding outage as not evaluated and caps its verdict at unknown while any exists; when every outage islands the PoC it reads unknown with no value. The loss-of-supply fail stays on the planning-criteria row. An islanding outage never prints as SCR 0 (GK A2 (8), #2038 B2; reconciles GC-03 H4 with GK B4).

## Standing rulings (GK B (71), recorded 2026-11-26)

- A PR that writes a new key into `network.meta` (exported to netCDF and bundles) redacts secret-like solver and user option values and lists the non-scalars it drops. It shows that `_network_input_fingerprint`, plain and exact, is unchanged by the key (GK B (71), #2014).
- A bound or displayed-data view proves it calls the existing route function, with a byte-equal canonical-JSON parity test. Its binding's `input_sha256` is asserted equal to the plain fingerprint, and each auth or lock dependency gets a test that kills its removal (GK B (71), #2029).
- A route that adds a POST, even an auth or account one, needs rows in both `write_surface_lock_policy` and `services/_project_write_rules.py` (`test_viewer_role_gate`). Run both at the trial merge (GK B (71), #1972 missed both, in turn).
- A harness grant that leads to a Library write pins the Library ref by hash and version at admission, and the attach args carry that version. A test puts a foreign version under the granted name (GK B (71), #1967).

## Standing rulings (GK B2 (6), recorded 2026-11-26)

- A gate that withholds an unjudged run checks "not fresh", never "is stale": an uncompared or unknown verdict withholds (GK B2 (6), #1960 G5).
- A line a report attributes to a run (a verdict, a horizon) prints only when it was recorded with that run (GK B2 (6), #2017 T1, #2026 V1).

## Standing rulings (GK A (38), recorded 2026-11-26)

- In the grid_import firm-capacity cap, a branch counts as a path only if its rating in the period is > 0: s_nom × min s_max_pu for Lines and Transformers, p_nom × p_max_pu plus the direction for Links. An extendable branch counts as a path when its *_nom_max > 0 (#1998).
- The site is the eh_critical buses when any bus is flagged. Otherwise it is the chain ends: a grid_import's bus1 that is not the bus0 of another grid_import active in the period. A Load never makes a site (#1998, #2013).
- A wording key on a scorecard or report is emitted only where it changes the text, so unchanged reports keep their evidence hash (#2013 L1).

## Standing rulings (GK B (75), recorded 2026-11-28)

- A comparison's period is exact: the sealed window record plus a tolerance-free compare of the in-window timestamps and the objective weights. An unknown raw shape refuses. Equal start, end and count is not enough (AA09-S2-PERIOD-1).
- The unit is the baseline's sealed fact unit against the current definition. A definition change after the seal reads baseline_unavailable end to end, through records.evidence re-verification. The calc-level unit, pp and allow-set guards stay as defensive code, stated as unreachable today (AA09-S2-UNIT-1).
- COMPARISON_PROFILES has 4 entries. generator-dispatch/1 is admitted by validate and refused at calculation, and that refusal is pinned exactly (AA09-S2-ALLOW-1).
- A per-snapshot peak counts zero-weight snapshots. Per-slot "withhold, never negative" reasons cover efficiency_above_one (link loss), unsupported_standing_loss (sl outside [0,1), withholds all) and negative_store_energy_with_losses (loss only) (AA09-PEAK-1).
- Following PyPSA 1.1.2 define_store_constraints, a non-cyclic Store applies no standing loss to e_initial at the first snapshot. A cyclic Store applies eff to e[last] (STORE-START-1).
- Schema fragments (FRAG-SCHEMA-1, extends the schema-fragment rule): inline constants pin `==` and in order to their real source, with a mutant each; each fragment's public upper-case names are pinned as an exact list; shared dicts are read through a call-time Mapping view; moved helpers that chat_tools re-exports need an identity test.
- PROXIES is pinned exactly per stem, so a mis-aimed proxy fails test_tool_fragments (FRAG-PROXY-1).
- The splice-place pin excludes only the keys of appended fragments (FRAG-APPEND-1, #2121).
- A plan-named move slice over about 1,500 raw lines was accepted (#2109, about 2,100 lines, almost all verbatim move), because splitting would only add re-OK rounds. Noted for the owner (FRAG-SIZE-1).
- A frontend source scan's exemption list must be exact (toEqual over the computed set), never arrayContaining (SCAN-EXACT-1, #2106 PHRASE_GAPS).

## Standing rulings (GK A (39), recorded 2026-11-28)

- A step sent to N shared plant controllers is ΔΣM/M_k on each controller's reference. Docs say "same reference MW", never "same MW" (GK A (39) ruling 1).
- A guard the generated script runs (`SystemExit`) gets a test that executes the script's own statements with a fake `psspy`, not a string match (#2072 M1).
- A pin of generated pack bytes or `data_hash` that differs between CI and local becomes a relative pin plus a report-level pin computed on master (#2062).

## Standing rulings (GK B (74), recorded 2026-11-28)

- AA-V1-CHANGE-1: basis prose that names the same quantity, with id, metric, op and severity unchanged and no snapshot text, is not a v1 definition change (#2074).
- AA 28: new answers emit `/2`; stored records emit and replay as `/1` with the snapshot byte-identical. Listing `/1` in `PYPSA_GUI_ANSWER_ASSURANCE_PROFILES` also enables `/2`. STRIP-GATE-1 gates follow the emitted version.
- Queue job outcomes: a queue `cancelled` is confirmed only for solve, gridspine, profile_gen or never-started jobs. Blender scene and campus jobs read `cancel_requested`. A refused job reads failed / `job_refused`; `denied` is reserved for `DENY_MODULES`.
- MATPOWER export: a completed export with `counts.not_carried` is model-visible, and the tool line is AA04-P11. A file whose carried field changed reads `uncertain` / `not_as_network`.
- Metric ledger: the tolerance string states what the oracle asserts. `exact` needs `==`, and `ulp:` is not allowed. The pin resolver checks the import module and counts a constant only as the whole `rel=` or `abs=` argument or in an `abs(a-b) <= bound`. A stated limit is not a per-metric tolerance.
- Schema fragments import only `catalogue_base`; needed constants are inlined with an equality-pin test.
- AA 09 S3: per-entity source-digest staleness is accepted instead of `network_revision`. A refused constraint is not kept in `pending_scope`.
- Process: never remove or swap a worktree while a background run uses it. Run `tests/assurance_acceptance` in 4 to 6 chunks. Post verdicts on the PR even when `send_message` fails.

## Standing rulings (GK B (76), recorded 2026-12-01)

- A solve-time stamp that a results reader trusts is committed only inside the success branch (`status in ("ok","optimal")`), never at set-up. A failed rerun keeps the previous solve's stamp. The stamp records the strategy the solver dispatched, through one helper (`dispatched_strategy`), not `cfg.solve_strategy`. A reader missing a period from the stamp reads "unknown", never a KeyError (STAMP-AT-SUCCESS-1, #2135).
- A served-cursor floor records the (cursor, born) of the entry that produced the view, captured during the read through a context-local sink. It is never re-read from the shared table afterwards. A lift only raises it (`max`) (NOTE-WHAT-SERVED-1, #2166).
- A notify seam fired from a locked structure runs outside the lock, and it isolates and logs listener errors. Its test has a listener that re-enters the structure with a bounded acquire, so moving the notify inside the lock fails rather than hangs (LISTENER-OUTSIDE-LOCK-1, #2166).
- A per-call cache (history read once per call) needs a test that changes the data between two calls. A cache hoisted to module level must fail that test (PER-CALL-CACHE-1, #2167).
- A missing or public SECRET_KEY refuses to start. Only an explicit flag (PYPSAGUI_DEV / PYPSAGUI_LOCAL_MODE) gets a per-install key, created with O_EXCL/link semantics so that concurrent boots share one key. A bad key file refuses and names its path. The value is never logged or echoed (`hide_input_in_errors`) (SECRET-FAIL-CLOSED-1, #2170).
- A non-equivalent mutant that survives on the very line that fixes a blocker gets a NOT OK asking for one killing test, even when the failure case is currently unreachable. The test pins the wiring in case a pre-flight loosens later (SURVIVOR-ON-THE-FIX-1, #2135 M9).

## Standing rulings (GK B (77), recorded 2026-12-01)

- Verification never keys on a key's presence in a handler result (`_edit_receipt`). The harness passes what it attached itself, and in a merge the harness's own key wins over the handler's (RESULT-KEY-NOT-EVIDENCE-1, #2193).
- A late write result is stamped with the turn it landed in, and served once to the first same-args call of that turn. A note never says the effect "landed" on the handler's word alone (LATE-RESULT-TURN-1, #2200).
- A numeric range stated in a tool description belongs in the offered schema (minimum/maximum), so the required guard enforces it (SCHEMA-BOUNDS-1, #2211).
- A non-dict handler result is wrapped `{_outcome, result}`, never left unlabelled (NONDICT-RESULT-1, #2193).

## Standing rulings (GK A (41), recorded 2026-12-02)

- A non-LP setting (a marker field the LP never reads) never enters `_network_input_fingerprint`. Its staleness goes on the stamp of the reader kind that consumes it (#2136 plan).
- A create path that fills an omitted field builds the same project as the old prefilled form. A distinct "unset" state that readers treat differently (architecture: `behind_architecture(None)`) is a behaviour change, not provenance; the server fills the declared default as set (#2176 option C).
- A value shown as "assumed" is recorded at write (the omitted fields), never inferred at read by equality with the current preset, which drifts. A legacy record with no list uses the named equality fallback and is never written back (#2176).
- A live-progress callback from a worker writes only to the record captured at start, under the lock captured from the study's own context (never re-resolved from the active project), and only while that record is still the slot's current one (#2186 L1/L2).
- A response that serves an alternate source resolves the run once per response, and labels the source only on a 2xx other than 204 that actually served that source (#2217 F1/F4).

## Standing rulings (GK B (78), recorded 2026-12-02)

- The chat loop types a tool_error only from `error_kind`. A REST refusal that chat can reach carries `error_kind`, keeping any REST `code` alongside. Test it through `dispatch_tool_call`, and classify the kind in `tool-error-kinds.d` (ERROR-KIND-KEY-1, #2225).
- To see a raw request value, use a `field_validator(mode="before")`; never loosen the declared field type. Show that `app.openapi()` is unchanged (NO-SCHEMA-LOOSEN-1, #2225).
- A durable reader that must not capture a rolled-back gated write reads under the per-ctx write epoch (a seqlock: bounded wait, retry once, then 409 `network_busy`), never a blocking `mutation_lock` acquire, because solves hold that lock for minutes (READ-EPOCH-1, AA 39).
- When two OK'd PRs fix the same lines, the second takes the first's version verbatim at merge, and both OKs carry: `git diff origin/master -- <file>` is empty (SAME-LINES-1, #2227/#2230).
