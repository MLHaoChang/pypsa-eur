# Gatekeeper B: standing rulings

Rulings recorded by gatekeeper B sessions (B, B2, B3: harness, app backend, investment/finance, outsourced work; owner decision GK-SPLIT-1), moved out of `review-gk.md` so each gatekeeper loads only its own area. Rules both gatekeepers apply stay in [`review-gk.md`](review-gk.md); read it first. New B rulings land here, newest last.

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

## Standing rulings (GK B 68, recorded 2026-11-20)

- A builder that cannot see the plan conditions it was given gets them from the GK, verbatim. The GK recovers the text from the setter's transcript (`list_events`) and sends it; a restatement is not accepted, even the builder's own (#1773 dropped clauses and changed W5).
- A new top-level route prefix (e.g. `/api/workbook/`) skips every `/api/io/` middleware gate (undo, foreign-lock, harness-run, solver, live-study), and no middleware caps uploads (`read_capped` is per route). The plan justifies each skipped gate, with a test, and the route calls `read_capped` itself (S2 excel plan G2/G3).
- A hand-resolved merge that combines two features (e.g. #1712's sectioned wrapper plus the every-entity branch) gets a test pinning the combined behaviour, and the mutant run covers the resolved hunk. Moving the branch found that the sectioned path missed the gap line (#1712).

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

## Standing rulings (GK B (71), recorded 2026-11-26)

- A PR that writes a new key into `network.meta` (exported to netCDF and bundles) redacts secret-like solver and user option values and lists the non-scalars it drops. It shows that `_network_input_fingerprint`, plain and exact, is unchanged by the key (GK B (71), #2014).
- A bound or displayed-data view proves it calls the existing route function, with a byte-equal canonical-JSON parity test. Its binding's `input_sha256` is asserted equal to the plain fingerprint, and each auth or lock dependency gets a test that kills its removal (GK B (71), #2029).
- A route that adds a POST, even an auth or account one, needs rows in both `write_surface_lock_policy` and `services/_project_write_rules.py` (`test_viewer_role_gate`). Run both at the trial merge (GK B (71), #1972 missed both, in turn).
- A harness grant that leads to a Library write pins the Library ref by hash and version at admission, and the attach args carry that version. A test puts a foreign version under the granted name (GK B (71), #1967).

## Standing rulings (GK B2 (6), recorded 2026-11-26)

- A gate that withholds an unjudged run checks "not fresh", never "is stale": an uncompared or unknown verdict withholds (GK B2 (6), #1960 G5).
- A line a report attributes to a run (a verdict, a horizon) prints only when it was recorded with that run (GK B2 (6), #2017 T1, #2026 V1).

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

## Standing rulings (GK B (78), recorded 2026-12-02)

- The chat loop types a tool_error only from `error_kind`. A REST refusal that chat can reach carries `error_kind`, keeping any REST `code` alongside. Test it through `dispatch_tool_call`, and classify the kind in `tool-error-kinds.d` (ERROR-KIND-KEY-1, #2225).
- To see a raw request value, use a `field_validator(mode="before")`; never loosen the declared field type. Show that `app.openapi()` is unchanged (NO-SCHEMA-LOOSEN-1, #2225).
- A durable reader that must not capture a rolled-back gated write reads under the per-ctx write epoch (a seqlock: bounded wait, retry once, then 409 `network_busy`), never a blocking `mutation_lock` acquire, because solves hold that lock for minutes (READ-EPOCH-1, AA 39).
- When two OK'd PRs fix the same lines, the second takes the first's version verbatim at merge, and both OKs carry: `git diff origin/master -- <file>` is empty (SAME-LINES-1, #2227/#2230).

## Standing rulings (GK B (81), recorded 2026-12-03)

- A run that the UI shows as running has a live job behind it. A cancel, a restart or a chain failure stops it with a reason (RUN-NEVER-ORPHANED-1, from GK B (80)).
- A newly offered field gets engine bounds on every write path in the same PR. Legacy stored values still load, and a value re-sent unchanged is no change (OFFERED-FIELD-BOUNDS-1, from GK B (80)).
- A series "unchanged" skip compares per cell, NaN-aware, across every stored period. A step that cannot be aligned is checked, never skipped (UNCHANGED-CELL-1, #2275).
- A durable pin (`record_stage`) hashes fresh under a bounded lock acquire and refuses on `write_epoch.held_here()`. It never reads a poll cache. A polled probe reads BUSY or the last committed fingerprint, never blocks a writer, and never caches mid-write. A stamp bumped after the write is not an epoch (PIN-FRESH-1, #2306, with GK A (43)).
- Only `FileNotFoundError` means absent. An entry that exists but is not a readable file reads unreadable at every path the resolver walks (MARKER-UNREADABLE-1, #2306).
- A currency the finance model accepts prints as money on every figure path. Physical units never do. A display allow-list narrower than the input validator is a regression (MONEY-UNITS-1, #2316).
- A derived cost block discounts at the rate the engine discounts that same cash at. It skips the lines the engine skips (`DEGRADATION_SOURCE`), and honours the engine's not-established reasons rather than defaulting (LIFECYCLE-RATE-1, #2317).

## Standing rulings (GK B 82, recorded 2026-12-04)

- A permission gate that cannot classify a handler treats it as a write. A chat write tool runs `require_writable` on the project it names, not only the active one (FAIL-CLOSED-GATE-1, #2363).
- A formatter or lint sweep of files outside the task is a NOT OK by itself; reviewed diffs stay task-sized (NO-SWEEP-1, #2338, #2363).
- A catch-all that turns an exception into a user-facing row or refusal logs it server-side with `exc_info`; the UI text stays plain (LOG-WHAT-YOU-SWALLOW-1, #2348).
- A derived cost block books a counterfactual-shared line as `clip(actual_cost − cf_cost, 0)`, building the counterfactual through the engine's own `build_operating` (SHARED-LINE-INCREMENT-1, #2317).

## Standing rulings (GK B (83), recorded 2026-12-05)

- Text that is stored at freeze and re-rendered for a dispatch compare (`run_actions.py:1098`) takes its words from the frozen record, with a legacy fallback. A wording change never refuses a run frozen before it (FROZEN-TEXT-KEYED-1, #2382).
- A figure that feeds a digest or replay is computed with operations that give the same bits on every CPU (`metrics.powers`, year-ordered sums). A golden that moves only in the last ulp under such a fix is re-pinned leaf by leaf with its provenance stated, never loosened (HOST-INDEPENDENT-BITS-1, #2376).
- A rollback removes only the in-progress marker it created. A marker left by an earlier killed write survives a failed retry (MARKER-OWNED-ROLLBACK-1, #2375).
- Every new chat write tool is carded or named in `edit_card.NOT_EDITS` with a reason, and its guard tests first succeed unguarded so the refusal is proven (CLASSIFY-EVERY-WRITE-TOOL-1, #2392, #2363).

## Standing rulings (GK B (84), recorded 2026-12-07)

- Text inside a sealed raw (for example the `solve_validity.classify()` disclosure, re-digested by `assurance_records.evidence()` for a non-retained record) never changes wording. The card's words are rendered at display from the sealed kind and values, with a master-record replay of a non-retained record (SEALED-TEXT-1, #2401).
- A 422 "your file" catch wraps only the parse step and lists only exception classes a test proves, with one killing case per class, and logs with `exc_info`. Write-path errors keep their own status (PARSE-CATCH-ONLY-1, #2403).
- A `/api/projects/` write that touches anything `record_stage` pins (ledger rows) refuses under `harness_locks.refuses`, since `_check_project_lock` alone does not (HARNESS-GATE-ON-PROJECT-WRITES-1, #2403).
- A returned workbook is validated against the server's own row (range, numeric flag), never against the file's own limit cells. A unit with a range is numeric even when its value is unset (VALIDATE-AGAINST-SOURCE-1, #2398).

## Standing rulings (GK B (85), recorded 2026-12-09)

- A fixture that stands for bytes master's code stored is never edited in a PR. A wording change renders new text for new records only (MASTER-FIXTURE-IMMUTABLE-1, #2469).
- Every line a fix adds is killed by some test. A fix that survives its own removal is a blocker, or the line is dropped (UNPINNED-FIX-IS-NOT-OK-1, #2412, #2415, #2423).
- A process-history test builds each target alone in a fresh subprocess (ORDER-HIDES-FRESH-STATE-1, #2415).

## Standing rulings (GK B (87), recorded 2026-12-10)

- With `-q`, this repo's pytest prints no summary line. A run passes only on exit code 0, never on an absent failure line.
- Any report change gets `test_report_chapters` run at the head before an OK (#2499: an OK @50d13c9e missed a 409 that CI caught).
- A mutant run edits each call site, not only the helper it calls (extends the GK B 59 race-fix ruling).

## Standing rulings (GK B (91), recorded 2026-12-11)

- A read-back whose payload is model- or engine-written (extract drafts, capacity and connection numbers, readback.json) reads `completed` only when every request-derived part matches: requested id or document named, validator passes, new against the pre-call bytes, keyed rows present. Presence, parse or "changed" alone reads not evidenced. Every other tool needs an expected value from the request, the pre-call bytes or a pure planner called as is (#2569 note, #2575).
- classify() never raises. Any exception while judging (an optional-import guard, OSError) reads uncertain/readback_failed, tested with sys.modules blocked (#2575 F4).
- A fallback for an optional engine module (gridspine missing) that finds run artefacts on disk reads unreadable, never "not run" (#2565).
- A reader of a held study solve takes the solve's inputs from its record (GK B2 (5)). The IC's own finance inputs are read live but bound in its digest and staleness (DC coh 04).

## Standing rulings (GK B (93), recorded 2026-12-12)

- A test that copies a path's steps does not pin that path. Drive the real function (for example `assurance_conversation.remember(turn)` or the chat stream). A mirror passes when the path changes (#2608).
- A save that clears session-held state (a pending pin) clears only when the save target is that state's own folder or the ctx was rebound to it. Save a Copy never changes the live session, and reset_network's fresh carry drops it (#2614).
- A read-back `completed` needs the stored file to be new against the pre-call store: a new id, or a moved `uploaded_at` on a dedup hit. An earlier identical file with no call reads not completed. A non-finite stamp reads uncertain (#2613).
- A shipped-data fixture whose value equals the alternative source (period MW = p_nom, seed = 0, steady e) cannot tell the sources apart. Each source test uses a distinct value (#2612, #2621, #2608).

## Standing rulings (GK B (94), recorded 2026-12-12)

- A rule implemented twice (backend and frontend, e.g. presets.keep_stated / keepStated) is pinned by one shared {input, expected} case table read by both test suites. Two own-side tests are mirrors (extends GK B (93)'s first ruling; #2634).
- A stated cause or label (e.g. "non-firm envelope", "no plant") is derived from the values that actually bind at that point, with a test per cause, including the case where two causes apply at once (#2652, te 64 plan).
- A survivor called "unreachable" or "defensive" stays only if the code path shows it unreachable. A guard on a documented supported state (a schedule hour without a value) gets a test, and a truly dead guard is dropped (#2652, #2632).
- An export read-back key includes the request's identifying fields as stored in the file (the About asset/class), not only its shape, such as sheet names and row counts (#2632).

## Standing rulings (GK B (95), recorded 2026-12-12)

- A dedup hit that moves a stored file's clock is a change. A read-back that finds no matching file then reads uncertain, never failed (#2656).
- A store helper that walks every user's entries catches every exception per entry, including OverflowError from a huge-int stamp and RecursionError from nested JSON. One poisoned entry never fails another user's request (#2664).
- An exemption from a not_via_chat refusal keys on the question form (lead word plus explain word), never on single common words. Imperative and how-to asks are tested as hits (#2664).
- A gate kept wired to an empty set is pinned per reader with the set monkeypatched non-empty, or it is dropped (#2671).
- A count or ledger test whose expected value calls the function under test is a mirror. Pin it with literal values (#2671).
- Each write tool gets its own route-gate test. A lock test on one of three tools leaves the others' route bypass unpinned (#2679).

## Standing rulings (GK B (96), recorded 2026-12-14)

- A read-back verdict that saw no change against the pre-call state (a no-op clear, cancel or dismiss) never reads completed. With no no-op outcome in the vocabulary, `failed` with its own reason (`nothing_to_clear`, `already_dismissed`, following undo's `nothing_to_undo`) is accepted (#2703).
- A read-back that walks a shared table judges only the request's rows. One poisoned unrelated row never turns every verdict uncertain; a bad request row reads uncertain (#2703; extends GK B (95)'s second ruling).
- A queue abort or cancel read-back reuses `outcomes._queue_stop_confirmed`, never its own status check, so the per-kind rule holds in one place (#2703).
- Two redundant gate layers (a card preview check and the route write gate) are pinned by a case that reaches only the inner one: a lock taken at the write step itself, mutated as a pair (#2679).
- A tool-fragment ORDER is checked at the trial merge, not on the PR head: two PRs can take the same counter, and the collision fails every backend test at import (#2679, #2664).
- A 422 or 409 detail that changes from a string to a dict is checked at every reader of the detail, the card refusal mapper included (`_card_refusal`'s `str(detail)`), not only routes and the frontend (#2685; extends #1261 R1).
- An error kind is written as a literal in the detail dict. `test_tool_error_kind_manifest` scans only `"error_kind": "<literal>"`, so a named constant reads as stale (#2685).

## Standing rulings (GK B (97), recorded 2026-12-15)

- A set-to-X tool whose stored state already equals the request reads completed (GK B (24)). GK B (96)'s first ruling (a no-op never reads completed) covers clear, cancel, dismiss and delete only (#2723).
- A foreign revision bump between the note and the read reads uncertain (`revision_moved`) even when every fact matches. A racy test may accept both outcomes only beside a deterministic companion test that pins uncertain (#2723).
- A dedup or replay path is judged on every requested field, meta included, not only on the content hash. A dropped meta change reads failed (`meta_not_stored`) (#2730).
- A read-back follows every lookup the write path honours, legacy keys included. A legacy key that names another record reads uncertain, never failed (#2735).
- A delete read-back stamps any entry still present (stat or content), so a recreate or edit between the note and the read reads uncertain, never failed (#2728).
- A read route that reads a file rewritten in place re-checks its digest after reading the rows and answers 409 `<x>_run_changed` rather than serving mixed runs (#2736).
- The server decides whether a derived run is current, from all its inputs (the connection ramp included). It never takes that from a caller-supplied query parameter, and a missing input never reads current (#2736 plan).

## Standing rulings (GK B (98), recorded 2026-12-15)

- A stored input that no result reads is not shipped. The consumer lands before or with the editor (DC 18 B/C, #2744 plan).
- A new key in a payload that a chat dispatcher forwards with `{**out}` is dropped or capped there, and a test larger than the cap pins it (#2744).
- Generate or run writes no settings implicitly. With nothing stored it runs on defaults flagged assumed, and currency compares the effective settings (06b, #2750).
- A long run is single-flight per project, released in `finally`. A store that writes data and then a manifest is never interleaved, and a mid-run settings change reads stale through the start snapshot's digest (#2750).
- A field added to a hashed dataclass or serialised config is left out when empty, so existing hashes and sidecar bytes stay equal to master (#2746).
- A read-back compares stored values within the validator's tolerance, never the rounded display cell (#2746).
- An edit to a field the request did not send reads uncertain (another writer), never partial or failed (#2748; extends GK B (97)'s fifth ruling).
- A preset re-apply keeps a stated line even when the preset no longer offers that row (P2, #2749).

## Standing rulings (GK B (99), recorded 2026-12-16)

- A derived annotation written after a compare-and-swap write re-checks, under the lock, that the stored record is still the one it was derived for. Otherwise it writes nothing and reads `stale`, never `set` (#2751).
- A route that reuses a sibling's reader reuses its guards (the in-flight solve 409) and its sentence builder, never a second reason lookup (#2770).
- An editor of a stored block resets its drafts on project as well as revision (#2764, #2779).
- A form never shows a value or option it doesn't hold. While its inputs load or fail it shows loading or an error with a retry, never a default selection (#2764, #2769).
- A change that touches the network and a finance sidecar (ledger, solver_config) is undone as one, or its undo is refused (DC COH 12b plan).
- A checked write with no gate note for the locked context is refused before execution. Over the backup cap it keeps the fingerprint check as a named gap, never a refusal of ordinary edits (#2794).
- A chat tool's description claims only fields the payload carries, and a test pins each state (#2790).
- An OSError refusal gives its cause in words. The exception class goes only in a model-facing `cause`, never `str(exc)`, and no path appears anywhere in the detail (#2779).
