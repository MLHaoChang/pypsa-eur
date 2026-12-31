# Gatekeeper B: standing rulings

Rulings recorded by gatekeeper B sessions (B, B2, B3: harness, app backend, investment/finance, outsourced work; owner decision GK-SPLIT-1), moved out of `review-gk.md` so each gatekeeper loads only its own area. Rules both gatekeepers apply stay in [`review-gk.md`](review-gk.md); read it first. New B rulings land here, newest last.

The rulings recorded 2026-11-17 to 2026-11-24 (GK B 59 to GK B2 (5)) are in [`review-gk-b-2026-11-17-to-24.md`](review-gk-b-2026-11-17-to-24.md). They still apply; read that file too.

The rulings recorded 2026-11-26 to 2026-12-09 (GK B (71) to GK B (85)) are in [`review-gk-b-2026-11-26-to-12-09.md`](review-gk-b-2026-11-26-to-12-09.md). They still apply; read that file too.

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

## Standing rulings (GK B (106), recorded 2026-12-19)

- A self-declared flag that drops an open reconciliation item stands only with a test that checks the claim over every item citing the source (#2922).
- Every attempt's outcome row is written on every failure path after the attempt row, socket errors included, with a test per path (#2925).

## Standing rulings (GK B (108), recorded 2026-12-19)

- A per-org cap under a shared global cap still lets k orgs evict another org's entries; only a reserved per-org floor closes it, tested with k flooding orgs plus one more (#2969, SCU 05 PR4c2 Q2).
- A security audit's "off by default" claim is checked against every shipped profile or preset value, not only the code default (#2991: `eh_site` `research.allowed=True`).
- A count or early-return guard added beside a new "skipped/unreadable" counter is pinned by an all-skipped case (#2973, #2982 both missed it).

## Standing rulings (GK B (109), recorded 2026-12-21)

- A test-only delta after an OK that changes an existing test's asserted behaviour needs a fresh review and does not carry the OK (#2990 d8bbe519).
- A "not reachable" test that reads a table through `getattr` with a default first asserts the table exists and is non-empty (#3002 K8).
- A mutant claimed equivalent is checked by a probe test before the claim is accepted (#3002, #3003 :1435, #2987 R16).
- A reader of a stored record survives unhashable values and ints beyond float range (#3005).

## Standing rulings (GK B (110), recorded 2026-12-21)

- A displayed-data binding gate has one killing case per part, and the tab never shows "not run" or NotSolved over a served, bound value. Each part's "unreadable" has its own frontend case (#3004).
- A migration never imports an app constant; its defaults are literals (#3016).
- An exact compare against a constant (8760 h) is tested on both sides and at a value equal only after rounding (#3013).
- Outbound fetch channels share the live-fetch audit table, keyed by channel, and the admin switch path. A new channel adds no audit table of its own (LG-21, LG-22).
- A card shows the value and the basis it binds, and a test ties the card's value to the value the run records (#3008).

## Standing rulings (GK B (111) and (112), recorded 2026-12-22)

- An edit card or confirmation binds the project it was shown for. Applied elsewhere it refuses, even with identical rows (#3019, #3026).
- A known defect is pinned by passing tests plus a `_pending` line, never `xfail(strict)` (#3019).
- `monkeypatch.undo()` also undoes fixtures' patches. Restore single patches by hand or with `monkeypatch.context()` (#3025).
- Scope parts built with `str()` are checked as named: not None, not empty, not "None" (#3025, Security).
- A displayed-data digest covers, by content hash, every file the view's served parts read, through helpers included. A file or folder read in the digest never gives a 500: missing reads as absent (the digest moves, so 409), any other `OSError` reads as unreadable. Each case gets a route-status test (#3021).
- A test for an unreadable switch makes only that read fail. Failing every read lets a sibling refuse instead, so the mutant survives.
- A finish that writes a derived record re-checks under the lock that the record is still the one the run started from. Otherwise it writes nothing and the verdict says "superseded".
- A guard-busy or unreadable binding reads "could not check", distinct from stale. Only a mismatch or a content guard reads stale. The broad except logs the traceback.
- A URL whose host is judged by an allow-list returns None for any backslash or userinfo.
- A gate tuple fails closed: an unreadable gate part is never 204, whatever its siblings are.
- A value whose quote states a scaled or minor unit (ct/kWh) is refused when it is cited in another unit the quote does not state. A substring match (`kwh` inside `ct/kwh`) never counts as stating the unit (#3045).
