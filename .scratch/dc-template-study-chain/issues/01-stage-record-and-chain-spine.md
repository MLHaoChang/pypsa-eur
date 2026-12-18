<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 01 Stage record and chain spine

Status: done
Model: claude-opus-5-5
Model tier: opus
Review: GK A + GK B
Blocked by: none
Size: M
Wave: W0
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

The stage-record schema and store (section 2.2), fingerprint-based freshness, a read route and a project-meta writer, stage-status rows in project readiness.

## Acceptance

- Changing a ledger row marks downstream records out of date
- Artefacts are kept
- Schema round-trips through project export and import
- A parity test shows Guided and Expert read the same record

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

New `services/study_chain/record.py`, `services/project_meta*`, `routers/` (new `study_chain.py`), `services/adequacy/run_assumptions.py`

## Surfaces

- Guided: None directly (feeds the stepper)
- Expert: None directly

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).

## Comments

- 2026-12-03, plan GO from GK A (42) and GK B (81), with these conditions and where each landed:
  - **Save carry (GK A C1, GK B B1).** `_save_context` carries `study_chain` through `_carry_source_meta` (`_carried_study_chain`). Tests: save; Save-As and Save-a-Copy; save → export → import → save.
  - **One lock (C1, B2).** Every read-modify-write of metadata.json takes `project_meta.locked`: save, settings, scenario labels, scenario child, rename, and `record_stage`. Inside the save, the file lock sits beside `ctx.mutation_lock`, not in place of it. A record can be written for a project with no resident context, and only the file lock covers that case. Test: a `record_stage` that lands mid-save waits for the save, and both edits survive.
  - **Network input (C2, B4).** The six stages in `READS_NETWORK` pin the network's input fingerprint.
    - The fingerprint is compared only on the project's own resident context (`loaded_project == name`), never waits, and never reads a write in flight (READ-EPOCH-1): while the mutation lock is held or the write epoch is odd it reads the cached fingerprint of the last committed state, else "network busy"; otherwise it hashes without a lock and keeps the hash only when no write began meanwhile. A stage's pin hashes afresh under its own mutation lock, never from the probe's cache.
    - When no compare can be made, the stage reads `unknown`, never fresh and never stale.
  - **Stable keys (C3).** Ledger rows are keyed by their own `key`, else by `component/entity/field`, else by `item`. A row's fingerprint covers its value fields, not its wording.
  - **Statuses (C4, B5).** Records are written only on success. Running and failed states are attempts stored beside the record. Upstream skipped settles its downstream stages; not_run, running, failed, out_of_date and unreadable taint them.
  - **Unreadable (C6, B3).** A malformed store reads as every stage `unreadable` plus one named problem, and a malformed entry reads as an `unreadable` stage. Reads never write; writers refuse to overwrite a malformed store.
  - **Fragments (C5, B6).** The route checks pass. There is no `golden_route_surfaces.d` row: that table covers only `routers/{results,simulation,compare,asset_results}.py`.
- 2026-12-03, from the self-review:
  - **Forks.** A decision-study fork (`services/study/forks.py`) writes its metadata.json fresh, so it starts with no stage records. That is intended: each scenario fork runs its own chain (spec §2.3, issue 31). A scenario child made through `POST /scenarios` and a Save-As both carry the records through the save.
  - **Weather writers.** The weather-choice and cutout writers (`services/profile_gen/weather_prefs.py`) now hold the metadata lock as well.
  - **Network pin.** Stages pin `study_chain.current_network_fingerprint`, which is the same read the probe compares against.
- 2026-12-03, GK A NOT OK at c82dea37 (D1–D4):
  - **D1, polled path.** The Guided flow returns before any probe when nothing is stored (`study_chain.started`). The probe no longer takes the mutation lock (`runs.settled_input_fingerprint`). Tests: a spy shows a project with no chain is never probed; a held mutation lock still compares; a network that moves on both reads reads busy, and one that moves once is read again.
  - **D2.** A store that cannot be read at all shows the one named warning in the Guided flow, with no stage rows.
  - **D3.** A busy metadata lock answers 409 `project_metadata_busy` from the settings PATCH, the weather-choice PUT and DELETE, and the save. Rename logs a name or parent pointer it could not sync.
  - **D4.** Race tests: `record_stage` against the weather-choice write and against the settings PATCH. Both keys land. The hand mutants H5 and H6 are killed, as are the removal of the D1 early return and the D2 return.
- 2026-12-03, GK B NOT OK at c82dea37 (asks 1–7), in the same push:
  - **1, unreadable marker.** A template marker that cannot be read (bad JSON, not an object, ledger not a list) is a named problem. Its ledger compares read `unknown`, never stale. A stage that would pin a ledger row is refused while the marker is unreadable. A project with no marker still compares an empty ledger. The route reports `ledger: {compared, note}` beside `network`.
  - **2.** A malformed store reads every stage as `unreadable`, carrying the store's problem.
  - **3.** As D1: no lock; the stamp is read before and after the hash.
  - **4.** As D3, including the save (`_meta_locked_or_409` maps only the lock's own timeout).
  - **5.** Lock pins: race tests for the weather choice and settings PATCH (D4); for rename and the scenario child, a test that every metadata write runs inside the folder's lock. Removing either lock fails its test.
  - **6.** `loaded_project = None` reads NOT_OPEN (test).
  - **7.** The held-lock poll test's bound is < 1 s.
  - Latent `.metadata.lock` recreated mid-delete: left for the first PR that adds a writer caller, as GK B noted.
- 2026-12-03, GK A OK at 7c8ea71c (N1, N2 non-blocking) and GK B NOT OK at 7c8ea71c (asks 1–4), in one push:
  - **GK B 1 (READ-EPOCH-1).** `study_chain._quiet` returns the write epoch while no write is in flight (epoch even, mutation lock free from every thread, this one included; the lock is only tried). `runs.settled_input_fingerprint(ctx, quiet)` returns a fingerprint already cached for the current state; otherwise it hashes only between two equal tokens with nothing moved, and caches only then. While a write is in flight, it reads busy. `current_network_fingerprint` (the stage's pin) hashes under the mutation lock. Tests: lock held on this thread (edit, committed read, busy after a cache clear, committed after the revert); epoch odd on another thread (the same, under 1 s); a gated write during the hash is dropped; a writer arriving during the hash takes the lock at once and the hash is dropped. Residual: a REST edit that takes and releases the lock entirely inside one hash, read after the release and before the middleware bumps the revision, is not caught. Closing that needs the middleware to bump before the route runs, which is outside this issue.
  - **GK B 2.** Only FileNotFoundError means no marker. A marker that is a folder, or a folder that cannot be looked into, reads unreadable (tests).
  - **GK B 3.** `project_meta.locked` raises `MetadataBusy` (a TimeoutError) only for its own timeout; `_meta_locked_or_409` and the weather routes map only that. A TimeoutError from the block passes on (parametrised test).
  - **GK B 4.** A rename with a scenario child writes the child's parent pointer inside the child's lock (test).
  - **GK A N1.** The flow probes only a readable store (spy test). **N2.** The fragment text matches the save's message.
- 2026-12-03, GK A NOT OK at 3254a69b (B1, N-a):
  - **B1.** `current_network_fingerprint` waits on the mutation lock for at most `LOCK_TIMEOUT_SECONDS`, and pins nothing (None) when the lock stays held or this thread is inside a gated write (`write_epoch.held_here()`). Tests: it hashes under the lock; it gives up on a held lock; it refuses inside a gated write. Dropping the lock, the bound or the refusal fails a test.
  - **N-a.** The `_quiet` docstring now says the epoch moves only for gated writes; a REST edit is caught by the stamp once its post-response bump lands.
- 2026-12-03, GK B NOT OK at 3254a69b (1, 2), in the same push as GK A's B1:
  - **1.** The pin (`current_network_fingerprint`) hashes afresh with `runs.input_fingerprint` under the lock, never the probe's cache key. A REST edit moves the stamp only after its response, so a cached value can be an older or torn state. Tests: the pin equals a fresh hash (a) after an edit committed once a poll had cached, and (b) after an edit that landed inside the probe's hash. Reading the cache instead fails both.
  - **2.** `template_marker.resolve` reads a marker path that is there but is not a file as UNREADABLE, at the project and at every base it reads through. Tests: a base's marker that is a folder (the case's chain reads the ledger as not compared), and an own one.
  - **Residual.** The probe can show a transient value for a REST edit that runs wholly inside one hash before its bump lands. It is noted in `_quiet`'s docstring and filed as issue 01b (the middleware bumps before the route).
