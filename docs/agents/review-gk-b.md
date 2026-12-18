# Gatekeeper B: standing rulings

Rulings recorded by gatekeeper B sessions (B, B2, B3: harness, app backend, investment/finance, outsourced work; owner decision GK-SPLIT-1), moved out of `review-gk.md` so each gatekeeper loads only its own area. Rules both gatekeepers apply stay in [`review-gk.md`](review-gk.md); read it first. New B rulings land here, newest last.

The rulings recorded 2026-11-17 to 2026-11-24 (GK B 59 to GK B2 (5)) are in [`review-gk-b-2026-11-17-to-24.md`](review-gk-b-2026-11-17-to-24.md). They still apply; read that file too.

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

## Standing rulings (GK B (100), recorded 2026-12-17)

- A refusal on a read failure is tested through the real file (bad bytes, or a patched `read_text` for that path), never by patching the reader. The real reader may turn the error into something else: `_read_json` turns OSError/ValueError into None, and `_meta` into DcBackupError (#2798).
- An undo that spans the network and a marker refuses when the marker exists but can't be read and a candidate is at stake. "No marker" is only a missing file (#2798; extends GK B (99)'s fifth ruling).
- A frontend mirror of a backend rule mirrors its refusals exactly, no more and no fewer. A lookup by name keys on component and name, because names are unique per class only (#2799; extends GK B (94)).
- A stored value the form can no longer offer stays its own option, disabled and labelled with its reason, and a save sends it unchanged (#2807; extends GK B (99)'s fourth ruling).
- Disclosure text claims only what the model does. "Not modelled" is checked against every consumer (#2807, #2804).
- A run record's disclosure note describes the input the run started with, never the file at record-write time. Empty or no file gives no key, and the note never enters a digest or basis (DC 72 2b).
- A template default carried over a stored config is announced with a note, and a stored value wins per stream. A digest that excludes a field must leave every stored digest byte-equal (K6a, #2806).
- Party nets from a live-solve ledger may be pinned at rel=1e-12, abs=0 when CI shows last-bit drift that depends on test order. NPVs and hand oracles stay `==` (#2808).
- Ask for a tool-error-kind fragment only for kinds `derive_tool_error_kinds` can see (`error_kind` dict literals). Kinds raised as `exc.kind` fail the manifest as stale (#2798, withdrawn ask).

## Standing rulings (GK B (101), recorded 2026-12-18)

- A template that adopts a saved contract the preflight flags (e.g. `ppa_export_double_count`) notes it at apply time, with the preflight's own condition, and never refuses the user's saved contract (#2809).
- A template's drafted contract never names the grid-connection link (a site Link touching a meter link's PoC-side bus) as a leased or sold asset. Its "nothing to draft" refusal excludes it too (#2819).
- A report chapter built from probe- or session-dependent state is display-only: outside evidence_hash and not_established, with hash equality tested across every probe state. A master-saved report of an unchanged project stays current (#2826, #2833, #2847).
- A report source catches what the real path re-raises, including named ValueError subclasses (CoolingPlantUnreadable). A 500 from a report POST is a finding. A source read is bracketed by the network revision and context identity, and a move reads busy (#2833, #2847).
- A polled currency check never blocks on the writer's lock (non-blocking acquire). Unreadable or held reads "could not check", never current, and every field of the run's fingerprint is compared (#2840).
- State held only in memory says "in this server session", never "none has run" (#2840).
- A Library save carries the illustrative marker while any field still equals its illustrative default, and never strips it. Over-labelling is acceptable; under-labelling is not (#2844).

## Standing rulings (GK B (102), recorded 2026-12-18)

- A disclosure note added to a calculation's raw source enters `source_sha256` and `run_key`. It goes in a record key beside the raw, never inside it (#2853).
- A frontend update built from a stored config sends the If-Match revision of the same read whose pin it checked, never a second GET's (#2858).
- A "user changed this field" compare uses the pinned version's effective values, defaults included, because Library payloads are stored with exclude_defaults (#2858).
- A generated artefact pinned by a rebuild-equality test has all its inputs in that test's CI paths filter, and the failure message names the regenerate command (#2862).
- A plan that moves a GK condition to another ticket moves its acceptance test too. A condition on code another issue owns is written into that issue, or carried by the coordinator until it is (#2861).
- A report source's sweep or record stamp is taken inside the read bracket, and each part of the stamp has its own killing case (#2863).

## Standing rulings (GK B (103), recorded 2026-12-18)

- A pre-handler digest for a checked read reads the run through the same functions as the handler, with an AST or test guard against drift. An obligation on code another issue owns goes into that issue's file (#2878).
- A checked fact's identity is (entity, metric): metric is the fact's own label, entity its own key (bus/load/carrier/component). A limit or a per-element value never certifies as the measured total (#2878).
- Untrusted-document parsing runs in a child that sets its own rlimits before any import (not preexec_fn), blocks _socket/ssl/ctypes, and stops process spawning by limit plus stubs. The parent treats stdout as hostile and re-validates it against the server's profile (#2886, #2874).
- A security plan's kill switch is a runtime setting re-read at named check points. Audit rows are written before the socket opens, and query strings are hashed (#2874).
- A report section that names user text renders it as data, and a figure beside an NPV states whether it is on the incremental or the absolute basis (#2873).

## Standing rulings (GK B (104), recorded 2026-12-18)

- A blocklist for an untrusted child does not depend on finder order or on which modules the interpreter builds in. It sets `sys.modules[name] = None`, and its test strips the site finders. A survivor called "equivalent" because of the local `meta_path` is not equivalent (#2886 R5).
- A clearance limited to listed rows reads as a distinct partial admission (`common_shipped_partial`), keyed on its scope and not on the source id, and keeps the open reconciliation item for the uncleared rows (#2890).
- A redaction helper drops everything up to the last `@` on every branch, the fallback included, and a test asserts no secret substring over the malformed shapes. A security constant is pinned by a literal value, never by an expression built from the constant itself (#2901 P1/P2).
- A §4 address list names the deprecated or special ranges explicitly (`fec0::/10`, `192.88.99.0/24`, `3fff::/20`, `::ffff:0:0/96`) instead of leaning on `ipaddress.is_global`, whose results differ across CPython patch releases (#2901 P4/P5).
- An hourly product's price held per finer interval is an exact representation, not a resample, when the stored record states the source resolution segments and the boundary, and a re-aggregation test reproduces the source with `==` (#2906 D1/D2).
- An opt-in mode needs a reachable production caller (a UI or chat path), and a cache round trip of a new stored field is tested (#2906 N1/E1).
