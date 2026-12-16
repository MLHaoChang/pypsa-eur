# Gatekeeper B: standing rulings, 2026-11-17 to 2026-11-24

The oldest gatekeeper B rulings, moved out of [`review-gk-b.md`](review-gk-b.md) to keep it under its size cap. They still apply; read them with that file.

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

