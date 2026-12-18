<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LG-03: Bind interpretation-critical source semantics without rewriting numerical pins

Status: in-review (PR1 #2883 merged at 0e93c693; PR2 open: route/export read-back, writer, GK B follow-ups)
Type: research-and-implementation
Priority: P1
Group: R0
Blocked by: 01
Model tier: opus
Size: L
Gated: yes
Review: GK B (plan + schema review)
Baseline: reconciled against master `2352fe91` on 2026-12-18; first written at `aba252d2`. Ticket numbers in Blocked by name files in this folder (`01` = LG-01).

## Reconciliation with master (2026-12-18)

OPEN. `SeriesMeta` (`pypsa-gui/backend/services/library/series_store.py`) still carries only source, vintage_year, provider, description, settlement, unit, source_unit, label, notes: no currency, product, interval label or revision, and there is no semantic manifest. Tariffs gained a currency stamp (`JURISDICTION_CURRENCY` in `models/commercial.py`); series did not.

Every native and test anchor below resolves on `2352fe91`.

PR-SIZE-1 slices: PR1 the manifest, its hashing and the LG-03-03 assertions (GK B plan + schema review); PR2, only if needed, the route/export read-back. The plan GO confirms them.

## GK plan conditions that apply

From GK's plan OK on #713 (comment 6423480980):

- **C3 Pins.** Never repin a saved project, template or study except through LG-02's coordinated change (#747, done); any later repin is its own GK-reviewed ticket. Each new pack or regional version is a new immutable version; old versions keep their hashes byte for byte. LG-02-01 (a saved project pinned to an old pack keeps its values and hash) and LG-03-01 are mandatory regressions in every PR that touches a pack.
- **C4 Sources.** Every admitted value cites an exact edition/revision, its hash, and a row or cell. #491/#524 IDs enter only as aliases in the LG-01 register; those branches are never merged. A source with no rights record or no native consumer stays research-only (LG-01-03).
- **C5 Plan gate.** This ticket edits library schema and series hashing (`series_store.py`, `items.py`, `bundle_pins.py`, `models/commercial.py`); also needs a schema review. Send the reviewer a plan with an exact file allowlist and get a GO before writing code. GK's plan OK on #713 covers only the backlog and its order.
- **C6 Hashing.** Semantic identity lives in a separate manifest. Existing numeric hashes and the rule that descriptive provenance does not change a value hash stay intact; LG-03-03 asserts both.
- **C9 Overlap.** Before starting, check `docs/agents/outsourced.md` and open PRs for the files you will touch.

## Observed gap (as of aba252d2)

Numeric series hashes do not certify currency, product, interval labels or source revision. SeriesMeta has only limited descriptive fields.

## Research assignment

Which immutable interpretation fields must accompany an admitted record, and how can the existing pins/bundles carry a separate manifest without breaking older projects?

Candidate starting points, not import approval:

- Native SeriesMeta/_canonical and Library items/bundle contracts; .scratch/project-workflow/library-and-live-lookup.md hashing rules.

Apply [the source protocol](../research-protocol.md). Deliver a field/source map, exact resource/rights evidence, bounded permitted fixture or extraction recipe, independent numerical/time/identity oracle, and a GO/NEEDS INFO/NO GO record for a specified consumer. Do not mark a candidate verified from a landing page. Desk research can prepare before dependencies; implementation completion needs all listed dependencies and any ticket-specific gates.

## Native anchors and bounded scope

- `pypsa-gui/backend/services/library/series_store.py`
- `pypsa-gui/backend/services/library/items.py`
- `pypsa-gui/backend/services/library/bundle_pins.py`
- `pypsa-gui/backend/models/commercial.py`
- `pypsa-gui/backend/routers/library.py`

These are inspected anchors, not permission to rewrite whole directories. Before code, record an exact file allowlist including relevant tests, permitted new reference/fixture files and one release fragment. If a new route, item kind, engine, migration or out-of-scope path is needed, return a scope amendment for review. Check the outsourced register and open PR overlaps first.

## Implementation steps after admission and required plan gates

1. Write a compatibility/schema decision first: separate versioned semantic manifest linked to the existing numerical ID/version/hash, containing currency/unit/basis/product/node/interval-label/timezone/revision/field-source identity. Store descriptive provenance, scope and verification outside value identity as current policy requires.
2. Extend existing store/bundle resolution with optional manifest binding. Old refs retain exact hashes and load normally but do not gain verified financial interpretation. Monetary use of newly admitted data requires complete compatible semantics.
3. A semantic change creates a new semantic version/binding even when numbers coincide; confirmation metadata alone does not. Enforce org ACL and exported scope; no generic new item kind without a demonstrated consumer.

## Planned acceptance tests — write first

| ID | Trigger | Required observation |
|---|---|---|
| LG-03-01 | An old numeric ref is loaded/exported/reloaded. | Original numeric bytes/hash and behavior are unchanged; unknown semantics remain visible. |
| LG-03-02 | Same timestamps/values, different EUR/USD or DA/RT product. | Numeric pin may match; semantic identity/binding differs and incompatible monetary use is refused. |
| LG-03-03 | Verification or promotion metadata changes. | No value hash rewrite; descriptive state cannot alter the bound financial interpretation. |
| LG-03-04 | Manifest is tampered with, missing or belongs to another org. | Resolve/apply fails safely; no numeric-only claim of verified currency. |
| LG-03-05 | A complete series and manifest are bundled twice. | Roundtrip preserves both identities and stable canonical semantics without importing restricted bytes. |

Regression anchors (locate renamed/equivalent tests during the current-master audit; do not invent execution):

- `test_library_series_store.py`
- `test_library_items.py`
- `test_library_bundle_pins.py`
- `test_library_export_series.py`
- `test_settlement_references.py`

## Stop conditions and handoff

Do not add interpretation fields to old numeric hashes, auto-fill ambiguous metadata or silently migrate legacy pins. Resolve schema/hash policy before building.

Follow [spec.md](../spec.md) and [HANDOFF.md](../HANDOFF.md). Keep source, numerical values, semantics, applicability and approval evidence distinct. Record unresolved fields and safe fallbacks; software test success does not establish independent domain calibration. All five acceptance IDs remain planned until executed evidence is attached.

## PR1 record (2026-12-18)

- Plan and schema GO from GK B (103), with conditions S1–S8 and the scope amendment for the storage kind `series_semantics` accepted. Base: master `c3648778`.
- Allowlist used: new `pypsa-gui/backend/services/library/series_semantics.py`, new `pypsa-gui/backend/tests/test_library_series_semantics.py` and one release fragment. Edited: `models/commercial.py` (`SeriesSemanticsRef`, `PriceSeriesRef.semantics`), `services/commercial/hashing.py` (the `FIELDS_AFTER_V1` row), `services/library/bundle_pins.py`, `services/library/project_copies.py` and `services/commercial/binding.py` (the reserve currency check plus `context_series_semantics`), plus this file. `series_store.py`, `items.py` and `routers/library.py` are untouched.
- The hashing commit is a one-line registry entry that the plan's allowlist did not name. `tests/test_commercial_hash_versions.py` requires every new field on a commercial model to be registered.
- Acceptance LG-03-01…05 is executed in `test_library_series_semantics.py`. The tests were written first and were red: the module did not exist.
- A deleted series leaves its semantics rows orphaned but unreachable: resolve refuses `series_missing` (S1).
- Open for PR2: the route and export read-back, and a writer (edit card or route) that binds semantics. The frontend `LibraryRef` type does not carry `semantics` yet, so a UI round-trip that rebuilds a ref from its fields would drop it. `library_copy_only` still says a copy-served series' currency cannot be read, even when its bound manifest travelled with it.

## PR2 record (2026-12-18)

- Plan GO from GK B (103) with rulings D1–D4 and conditions T1–T6. Base: master `0e93c693`.
- Read-back: `series_semantics.bound` gives Library reads the newest record bound to exactly a ref's numbers. If the newest record cannot be read, the read shows null ("unknown") rather than an older record. `GET /api/library/series` and `GET /api/library/series/{name}` carry it; the latter also returns the manifest body.
- Writer: `POST /api/library/series/{name}/semantics` checks org write access, and the server sets the series binding. Its chat disposition is a `not_via_chat.d` "unbuilt" entry. No route-parity declaration: the check calls one stale while no GUI calls the route.
- Export: `put_flat_export_series(currency=…)` binds `{currency}/MWh` only when the axis is tz-aware with one regular step; study minting passes the tariff's currency. Otherwise nothing is bound.
- Compile: `compile.library_semantics_reader` (project copy first) goes through `packs.bind_option` from the runner and the study-create route. A semantics-carrying reserve price is checked against the study currency. A caller without the reader stays `semantics_unverified`.
- A modified travelled record gives `copy_modified` in `check_pins` and `resolve`, with no Library fallback. `library_copy_only` is dropped only when every config ref to the series carries a travelled record that verifies.
- Frontend `LibraryRef.semantics` is optional, so UI round-trips keep it. There is still no UI to bind a record, and no chat tool.


## Comments

- 2026-12-18, GK B (103), plan GO for PR2. The rulings, as received:
  - D1: bind nothing when the time zone or step isn't derivable; the currency is the tariff's, never a literal EUR.
  - D2: no chat tool; a `not_via_chat.d` "unbuilt" entry.
  - D3, option A: an explicit `series_semantics` kwarg. The reader resolves with `project_dir`, and `packs.py` and `runner.py` join the allowlist, one line each. Test once through the runner's real path and once through the study-create route. Callers without a reader stay fail-closed.
  - D4: drop `library_copy_only` only when every carrying ref's travelled record verifies.
  - Conditions T1–T6: writer trust and ACL, display-only read-back, `copy_modified` with no fallback, compile currency check, review and mutants before the OK.
  - GK B (103) has since rotated; the GO carries to GK B (104) (coordinator v88).
