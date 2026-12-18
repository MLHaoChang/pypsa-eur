<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 05 Assistant suggestions in the import preview (AI-IMPORT-1)

Status: done
Model: claude-opus-5-5
Review: GK B + UX
Blocked by: none (04 done)
Size: L
Owner decisions: AI-IMPORT-1, IMPORT-FLOW-1, RAW-NAMES-1, IMPORT-05-SCOPE-1
Source: gap review 2026-11-21; `project-io/spec.md` item 5, never filed.

## Problem

`ImportResult.report.suggestions` (`gridspine/ingest/import_result.py`, class `Suggestion`) carries importer-side suggestions, for example a default for a missing thermal rating. The spec promises that the assistant proposes fixes in the preview. No route, tool or screen reads them, and with no API key the assistant is off.

## User-visible impact

After 04 a user sees what was not carried or was assumed, but gets no help closing those gaps before creating the project.

## Question for the owner

How far should 05 go?
1. **(Recommended) Importer suggestions only, no model.** The preview lists each `Suggestion` with Accept/Skip. An accepted one is applied in the same all-or-nothing import and recorded in `import_report.json`. This works with no API key and is testable without a model.
2. Importer suggestions plus "Ask the assistant" on the preview, when a key is set. It costs model calls per import and needs an evidence contract (assistant-assurance).
3. Defer: 04 ships the lists read-only, and 05 waits until imports have real users.

## Acceptance criteria (for option 1)

- [ ] The preview shows each suggestion in plain words with what it changes. Accept/Skip state goes with the import request and is re-checked at import.
- [ ] An accepted suggestion moves its row from "Assumed"/"Not carried" to "Applied (suggested)" in the stored import report. A skipped one stays where it was.
- [ ] End to end in the real app: import a fixture that yields at least one suggestion, accept it, create the project, and see the value in Expert and the report entry.

## Routes held for chat

Issue 04 (done) left the model-import routes out of chat "until 05 or a chat tool lands". This issue now holds their chat disposition (route parity `held-by-spec`):

- `GET /api/model-import/formats`
- `POST /api/model-import/preview`
- `POST /api/model-import/import`

## Likely files

`pypsa-gui/backend/services/model_import_service.py`, `pypsa-gui/backend/routers/model_import.py` (both from 04), the preview component from 04 B.

## Comments

Triage 2026-12-01: Owner decision TRIAGE-1201: add the assistant as well as importer Suggestions.

- 2026-11-21, owner decision IMPORT-05-SCOPE-1 (relayed by the coordinator): 05 covers the importer Suggestions with Accept/Skip (option 1's criteria), plus "Ask the assistant" on the preview when an API key is set (option 2). The assistant's proposals need an evidence contract (assistant-assurance). The plan goes to GK B and UX before building. Status moves to ready-for-agent once 04 has landed.

- 2026-12-12, plan (session_01G7qCujG4YS41d9iu7L1CXt): three slices. S1, the gridspine contract: `Suggestion.change`/`resolves`, `ImportReport.applied`, `apply_suggestions`, PLEXOS fills in `change`; reviewed by GK A. S2, app routes, worker and preview Accept/Skip; reviewed by GK B + UX. S3, "Ask the assistant" with an evidence contract; reviewed by GK B + UX, with its own plan. Routing per the coordinator (option 1).
- 2026-12-12, GK A (51) plan GO for S1, conditions verbatim:
  G1. Units > 1: advice only, as you lean. One committable unit at pu·p_nom misstates the fleet's minimum. Say why in the suggestion's text, and test it.
  G2. Shadowed static value: apply refuses (ImportFormatError naming component, name and attr) when the attr also has a time-varying column for that name (`n.dynamic(component)[attr]` contains the name). Otherwise the static p_min_pu is silently ignored by the LP. Test it.
  G3. committable on an extendable unit: apply refuses a change that sets committable=True on a row with p_nom_extendable=True, and the producer emits advice only there. Test both.
  G4. Values: a number must be finite (NaN and inf refused). A bool is refused for a numeric column and a number for a bool column (bool is an int subclass, so check bool first). The producer guarantees 0 ≤ p_min_pu ≤ the row's p_max_pu, and apply re-checks that range for p_min_pu. A test per refusal, each leaving the network frames == unchanged and the report unchanged (compare to_dict before and after).
  G5. Nothing disappears: an applied suggestion carries the Unmapped/Assumed rows it resolved (e.g. `applied[i].resolved_rows`), round-tripped by to_dict/from_dict, so the report still discloses what the importer could not map and what the user accepted instead. A `resolves` entry that matches no current row refuses (no silent no-op).
  G6. Ids: `suggestion_id` covers every field, change included. Two identical suggestions in one report are refused at construction or deduplicated, so that one id means one suggestion. Pin a literal id in a test (never the code's own hash of the same object), and test that an id still matches after a to_dict/from_dict round trip.
  G7. Names: the PLEXOS fixture includes a name that `unique()` renames (a collision), and the test asserts `target` and `change.name` are the network name.
  G8. Mutants: before asking for the OK, run `scripts/coord/mutants.py` on import_result.py and plexos_import.py. Mutate each apply guard (component, name, attr, dtype, finite, range, shadowed, extendable, all-or-nothing) and list in the PR body which test kills each.
- 2026-12-12, GK B (93) plan GO for S2, conditions verbatim (Q1–Q4 also bind S1):
  Your risk question: make a generator with units > 1 advice-only. With p_nom = cap × units and committable=True, PyPSA's status is one binary for the whole fleet, so p_min_pu × p_nom forces the entire fleet to its minimum whenever any unit runs. That is stricter than the plant, can make the model infeasible, and why-text does not fix the LP. Pin it with a units=2 fixture that has no `change`.
  Q1. Values pass engine bounds before any set (OFFERED-FIELD-BOUNDS-1): each attr's value is type-checked against the column (committable a real bool, never 1 or "true"; p_min_pu finite and within the asset_schema range). A NaN, inf, out-of-range or wrong-type value from a PLEXOS file makes the suggestion advice-only (or refused), never applied. Test each.
  Q2. All-or-nothing: with two accepted ids where the second fails validation, the network is unchanged and the first is not in `applied`. The test is shown red with the check-then-set interleaved.
  Q3. `suggestion_id` binds the change (component, network name, attrs and values) and `resolves`, so two suggestions that differ only in value or target get different ids. Preview and child produce the same id from the same bytes. A changed file or changed suggestion gives 409 `import_suggestion_changed`, tested by editing the fixture between preview and import.
  Q4. Disclosure is never lost: a `resolves` row that is dropped moves into the applied entry (its original unmapped/assumed text kept), not deleted. A skipped suggestion stays in suggestions. import_report.json and the preview both show it.
  Q5. `accepted` is validated on the route: a JSON list of strings, capped, with duplicates either refused or deduped (test with a real duplicate), and an advice-only id refused with its own reason. An unparseable `accepted` is a 422, never "none accepted".
  Q6. The 409 carries `error_kind` (ERROR-KIND-KEY-1) in your own `tool-error-kinds.d` fragment, plus a status pin. Run test_tool_error_kind_manifest and ChatPanel.manifest at the trial merge. The import route's existing lock/ACL rows are unchanged; say so, or add the rows if the signature change moves them.
  Q7. The worker test reads the written .nc and asserts p_min_pu and committable on the named generator only, and that every other generator is byte-unchanged against an import with nothing accepted.
  Q8. The accepted values are visible in the new project: import_report.json `applied` names component, name, attr, old→new value and source ("PLEXOS suggestion, accepted"). If the Expert view has a provenance store for imported attrs, the applied attrs are marked there, not as plain file values.
  Q9. Mutants: one per guard part in apply_suggestions' S2 call site, the route's `accepted` parsing, the 409 path and the worker hook (mutate the call site, not only the helper). List survivors in the body.
- 2026-12-12, S3 plan (session_01G7qCujxRuvKZEh3AcQr7Dc), sent to GK B and UX: a server-side preview store (owner-scoped, 30 min TTL, 8 per user) read by a new read-only chat tool `read_import_preview` and route `GET /api/model-import/preview/{sha256}`. The ui_context carries only the sha. Scope change from the S2 plan: the assistant's proposals are advice text that cites the preview rows. They do not appear as rows with Accept/Skip. Only the importer's own suggestions can be accepted in the dialog; a value the assistant proposes is set in Expert after the project exists.
- 2026-12-12, UX (46) plan GO for S3 with option (a), the dock beside the dialog. Notes, verbatim in substance:
  U1. The control is the shared Btn (secondary), labelled "Ask the assistant about these gaps". It is hidden when no key is set; there is no disabled ghost.
  U2. While the dock is open, the dialog's focus trap includes the dock. Tab moves between the two, and nothing behind the backdrop is reachable. Esc closes the one that has focus, dock first. Discarding the dialog keeps its existing guard, and closing it leaves the transcript as chat history. The dock is raised above the backdrop only while the dialog is open.
  U3. At a 1280 px window, the narrowed dialog shows the suggestion rows with no horizontal scroll, and the Accept/Skip toggle does not wrap. One shot at 1280.
  U4. The answer cites rows by their text and never offers Accept or Create. If the project is created while the dock is open, the turn's settled words stay true and never claim the assistant applied anything.
  U5. The expired-preview refusal leads with the cause, shows no code and puts "Preview again" on the same line ("This preview has expired. Preview again, then ask."). It shows in the dialog, not only in the chat.
  U6. Shots: the link (light and dark), the link hidden with no key, the dock beside the dialog (light and dark), the expired refusal, 1280 px, and focus in the dock. The PR notes there is no Guided/Expert split.
  UX agrees with dropping the assistant's Accept/Skip rows (this overrides S2 GO note 7's mention of them).
- 2026-12-12, GK B (93) plan GO for S3 once S2 has merged. A: the owner-scoped file store under staging. B: interpretation tied to cited rows through the existing gate, with no new block kind. GET formats is declared not-via-chat, with a reason. Conditions verbatim:
  R1. Path and key safety: the sha is validated as exactly 64 lowercase hex at the route, the tool and the compose key, before any path is built. user_id comes from the session, never from the request. Test a traversal-shaped sha and an uppercase or short one: refused, and no file read.
  R2. No existence oracle: another user's sha, an expired sha and one that never existed all give the identical 404 `import_preview_unknown` (same body). Test user B asking for user A's live sha, through both the route and the tool, including via ui_context.
  R3. Only `FileNotFoundError` means unknown (MARKER-UNREADABLE-1). An entry that exists but cannot be read or parsed (corrupt JSON, wrong shape, a non-finite or non-numeric TTL stamp, #1505) reads as its own typed refusal (e.g. `import_preview_unreadable`), logged with `exc_info`, never as unknown and never as a 500. One killing case per class.
  R4. The stored payload is the server's own preview output, written inside the preview handler from the object it returned. The EvidenceRecord binds a digest of the stored bytes it read, so a re-preview that overwrites the same sha with different content (another importer version) cannot let an old citation stand. Test: overwrite, then the old record re-verifies as changed.
  R5. A store-write failure never fails the preview. The preview still returns, the failure is logged with exc_info, and the tool then answers unknown. TTL, the per-user cap (oldest dropped, with a real 9th write), and `clear_stale_staging` each get a test. The cap is read-modify-write under one cross-process lock, `durable.file_lock` (not a threading lock), with a two-writer test.
  R6. File-derived strings (PLEXOS names, warning text) are data. The tool result passes them as fields, never as instructions; the SKILL.md says so; the result is size-capped, with the true total carried. Test a preview whose unmapped name contains instruction-like text: the dispatcher's output is unchanged in structure.
  R7. Publication gate: in a scripted turn, a proposal citing a row that exists publishes as an interpretation bound to that row's evidence. One citing a row that does not exist, or naming a value with no row, reads limited and is never a fact. One test each.
  R8. Read-only, proven: effect_map classifies the tool as read and the tool cannot reach `/import` or any write. Run its guard test first unguarded so the refusal is shown (CLASSIFY-EVERY-WRITE-TOOL-1 spirit). The not_via_chat `model_import` reason matches on feature noun AND ask word, with a real tool-doable ask tested as a non-hit.
  R9. New GET route: rows in route chat disposition, the project-route ACL policy (user-scoped, not project-scoped; say so), write_surface_lock_policy (read, no lock) and golden route surfaces. Run test_route_chat_disposition, test_project_route_acl_policy, test_write_surface_lock_policy, test_golden_coverage, and assistant_inventory, route_parity and control_matrix `--check` at the trial merge. The tool fragment's probe test binds to `inspect.signature(DISPATCHERS[tool])`.
  R10. The error kinds live in your own tool-error-kinds.d fragment, carry `error_kind` (ERROR-KIND-KEY-1), and have status pins. A "banner" surface adds TOOL_ERROR_BANNER_KINDS and KIND_COPY in the same PR. Run test_tool_error_kind_manifest and ChatPanel.manifest at the trial merge.
  R11. Mutants: one per guard part on the store (TTL, cap, owner path, sha check, each except clause), the dispatcher, the route's owner check, the compose key validation, and each call site (the preview-handler write, the clear_stale_staging hook). List survivors in the body.
- 2026-12-12, S3 built (session_01G7qCunKAf5RKZU2vvzAUbv): preview store, `read_import_preview` + `GET /api/model-import/preview/{sha256}`, skill `model-import-gaps`, ui_context `model_import_preview`, the dock beside the dialog. The routes held here move to `binary-transfer` limitations and the `model_import` not-via-chat entry. Status done when the S3 PR merges.
