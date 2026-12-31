# Edit cards (LC-04)

Owner decision Q3: every chat edit shows an old → new card before it applies,
in Expert as in Guided, settings included. `harness/edit_card.py` is the one
preview → confirm → receipt contract; the dispatcher (`loop.py`) calls it for
every tool `edit_card.is_edit` names, and the browser renders it with one
component (`frontend/src/components/EditCard.tsx`).

- **What is an edit.** A tool that writes the live network
  (`catalogue.tool_edits_network`) or a project setting (`SETTINGS_EDITS`).
  Every other write-tier tool is in `NOT_EDITS` with its reason;
  `tests/test_edit_card.py` fails on an unclassified new write tool. An edit
  is gated as Guided gates a write, so Expert shows the card too. The reverse
  holds for `confirm.GUIDED_UNCARDED` (`preview_project_changes`): it stores a
  record and changes nothing, so Guided gates it as Expert does and the apply
  card is the one approval (OJ-21).
- **A preview with no apply call (ALT-01).** A preview shows no card. When
  the model's answer would end a turn in which `preview_project_changes`
  stored a preview and `apply_project_changes` was never called, the loop
  writes one app note (`edit_routing.PREVIEW_NOT_APPLIED`, a user message with
  `history.APP_NOTE_PREFIX`) and runs one more round: the model applies, which
  shows the card, or says that nothing changed (a blank line parts the two answers on the page). Once per turn; not in a
  checked-answer turn, and not when the apply tool is not offered. An app note
  starts no turn for rewind and trimming, as a tool result does not.
- **Preview.** `preview(tool, args)` returns `{version, kind, tool, rows,
  says, complete, binding, sets, digest}`, or refuses before any card (`unknown_field`,
  `derived_field`, `read_only_field`, `invalid_edit_value`,
  `component_not_found`, `edit_refused`). Component rows come from running the
  NATIVE handler on an isolated copy (`workflow_tools._isolated`, change log
  suppressed), so derived columns are exactly what the native derive writes;
  they appear as `role: 'derived'` rows. Values are in stored units; a field
  with a display scale also carries `display` (e.g. EUR/MWh stored, EUR/kWh
  shown). Nothing in the seam converts or annualises a value.
- **Approval binding.** The card rides the ordinary
  `tool_pending_confirmation` frame as `edit_card`. Just before the handler
  runs, `require_current` re-previews; a different digest (the inputs moved)
  refuses with `edit_preview_stale` and applies nothing.
- **Project binding (LG-17a).** A card binds the project it was shown for: a
  card applied in another project refuses (`edit_preview_stale`, "shown for
  another project"), even with identical rows, and nothing moves. `preview`
  sets `project`, an HMAC of `org_id:project uuid` under
  `assurance_records.server_key` (16 hex, names no org or uuid), and the digest
  covers it. The identity is the project row the adapter read (`shown_for`,
  e.g. a campus tool's `project_id`), else the row a route authorised
  (`for_project`), else the active context; all read (org_id, uuid), so the
  same project in another
  session, or reopened, keeps its cards. An unbound (New Project) context gets
  its own scratch uuid, so its first save refuses its open cards once. A read
  that fails gives a fresh identity (refuses), never a shared one. Apply paths
  recompute the token from server state; a client's or stored card's `project`
  only picks the wording.
- **Receipt.** The tool result gains `_edit_receipt`: each row read back
  natively, `outcome: verified` only when every value equals the card's `new`
  (otherwise `uncertain`), `results_stale` (the last solve's input fingerprint
  differs from now) and `undo: {tool: 'undo_last', available}` (`available`
  for a turn-captured tool, or one in `edit_card.SELF_UNDO_TOOLS` whose route
  pushes its own one step, such as `confirm_unrecorded_series`). A card with
  `sets` passes them on, so Guided words the receipt as the card did; each set
  also lists `inactive_names`, which the table marks "(inactive)".
- **Adding an edit kind** (TS-04's series refinement, a new settings tool):
  `edit_card.register(tool, Adapter(kind, preview, readback))`, where
  `preview(args)` returns rows `{component_class, name, field, label, old,
  new, unit, role}` and `readback(args, rows)` the stored values in row order.
  An optional `Adapter.binding(args)` returns a dict the card carries as
  `binding` and its digest covers (a stored record the edit applies).
  An optional `Adapter.sets(args)` returns the set lines the card carries as
  `sets` (LC-16 OJ-22), also under its digest; `says` then names each set
  once ("selector · N assets · field × 1.2 (+20 %)") instead of its members.
  An edit without an adapter still gets a card of kind `arguments`
  (`complete: false`): the requested values, no old value claimed, and its
  receipt is never `verified`.
- **Multi-asset routing (LC-16 slice C, `harness/edit_routing.py`).** Before
  dispatching a model response, the loop computes `session.turn_redirects`:
  `bulk_update_components` on two or more names, and `update_component` when
  the response holds another such single edit or one was already applied this
  turn, are refused with `use_project_preview` when the preview takes every
  field (`assistant_tools.preview_kind`, the preview's own test, per class).
  The refusal is model-only: no frame, one `is_error` tool_result per call,
  its message carrying the names-form `changes` for `preview_project_changes`
  (calls of that response only, never an applied edit). A text field, a flag
  the preview cannot take or a rename keeps its own card. An applied single
  edit counts until an execution-tier success (a run, an applied preview);
  assurance turns and external tools are not routed. HTTP routes are unchanged.
- **Project settings cards (Q3-CARDS-1).** `update_project_flow_scope`,
  `update_project_settings`, `update_project_scenario_metadata` and
  `update_decision_study` write to files and rows, not the network, so their
  adapters read the old value from the store the tool writes and take the new
  value from its validator; a preview writes nothing and checks the caller's
  access first. A value the user names always shows (old = new when unchanged,
  "not set" when absent); a whole-document payload (scope, study intake) shows
  only what differs. Study intake shows at most `STUDY_LEAF_CAP` rows plus a
  note, summarises lists and objects, and shows a secret-like key only as "set".
  `tests/test_edit_card.py` pins the tools still without an adapter (none today; a new
  settings edit tool needs its adapter in the same change).
  The rest live one module per area: `edit_card_site` (connection, sites, finance, tariffs,
  participants), `edit_card_library` (Library items, series, meter data, weather choice, map
  geometry), `edit_card_reports`, `edit_card_campus` (gridspine and campus) and
  `edit_card_records` (stress scenarios, asset health, study ledger, layout). Where a handler had
  no pure validator the card needs, the handler's check was extracted (`_patched_study`,
  `planned_config_update`, `prepare_item`, …) so the write and the card call one function.
  `_edit_receipt` is the first key of the result (the second, after `_assurance`, when the result
  is checked), so a spilled or truncated result keeps it.
- **Settings cards (LC-16 slice C, OJ-44).** `update_solver_config`,
  `update_meta` and `set_investment_period_weightings` run their own handler on
  an isolated copy (`edit_card._sandbox`), so the card refuses what the route
  refuses (`invalid_edit_value` for a schema error, `edit_refused` for a route
  refusal). Solver rows carry the Settings panel's `label`, `unit` and, for
  enumerated values, `words` (Guided shows them); shares carry a `%` `display`;
  `old_applies: false` marks an old value the old settings did not use (the
  card shows "—"); a dict setting is one row per key (`load_scalers.<key>`),
  and `design_goal` one row per value of each target, never cut (`services/integrated_design/goal_card.py`).
  A move to rolling dispatch adds an asset-less `note`, which the card shows
  under its table. `finance` and `commercial` refuse with `settings_own_route`.
  Weightings are one row per period and column (`years.<period>`), by period.
- **Campus island: `campus_apply_gfm_settings` (W10 R3).** The grid-forming
  recommendation's apply, one card for the Control › Grid-forming tab and the
  copilot. The adapter names its section (`Adapter.section_id="assets"`, rows
  of class `Settings` carry no component), and takes the project from the call's
  `project_id`, or from `edit_card.for_project(project)` where a route has
  already authorised it (never from a model argument). Rows are each changed
  setting current → recommended, then notes (the recommendation's time, the
  island study discarded, the hub re-solve). The digest binds the recommendation's
  time and values, and the network (`binding`: the saved file's digest, and the
  in-memory network's fingerprint when the project is the active one); the loop
  rechecks it before the handler, and the handler once more right before the
  write. The panel reads the card at
  `GET /api/campus-electrical/{name}/island/gfm-settings/card` and sends its
  digest to `POST …/gfm-settings/apply`, which requires it (422 without) and
  answers with the `receipt`. A stale recommendation refuses with its own
  reason (what changed since the run). `apply_settings`' refusals
  map to the card's kinds: 409 `edit_preview_stale`, nothing to change
  `nothing_to_change`, a refused value `invalid_edit_value`.
- **Flow section (PR-2).** Each component row carries a FlowTarget
  `{section, panel, component, entity, field}` from
  `flow_service.section_for_component` (the flow's own class rule), and the
  card names its `section`. The section's flow state before the write rides
  the card outside the digest (`section_state`); the receipt adds `section`
  with the state after the write and whether it `changed`. The browser's
  "Show in Properties" selects the component in place; the chat stays open.
- **Equipment tables (data-to-model slice 1).** `apply_equipment_mapping`
  writes a mapped CSV/XLSX table onto assets of one class
  (`services/equipment_table.py`). Each typed row also carries `source`
  (upload id, filename, full sha256, sheet, row, column, cell, raw value and
  unit) and, for a cost, `money`; left-out cells ride as `note` rows with
  `gap`. The digest binds each row's source cell but not its `raw` text.
  Changed table bytes refuse (`source_changed`); an XLSX zip bomb or DOCTYPE
  refuses before parsing (`table_unsafe`); time-series fields stay out
  (`time_series_not_supported_here`). The live write holds the mutation lock
  across the loop and writes exactly the card's typed cells, refusing
  (`edit_preview_stale`) before the first write if any `old` moved. It loops
  the native update per asset, so a native refusal part-way returns `partial`
  with `written`, `failed` and `not_attempted`; one undo snapshot (the turn's,
  or the HTTP middleware's) reverts the whole table. Provenance source:
  `upload:<id>#<sha16> <sheet>!<cell>`. The in-lock check also compares each
  value written with its row's `new`. The route always compares the approved
  digest: the turn loop binds the shown card's digest
  (`edit_card.approved`) around the handler, and the tool passes it on. The
  Expert manual-mapping form (asset table › "Import values from a file…")
  previews through `POST /api/equipment_table/preview`, a read outside
  `/api/network` (no undo snapshot, no results cleared), and applies through
  the same route with the card's digest.
- **PDF datasheets (data-to-model slice 2).** `apply_document_values` writes
  values cited from an uploaded PDF onto assets of one class
  (`services/document_values.py`). The model cites `{names, field, page, quote,
  unit, value_text?}` and never a value: the server finds the quote on that page
  (NFKC and whitespace only; `quote_not_found` names the pages where it is), reads
  the one number in it (`ambiguous_value` for several, a range or any ±;
  `ambiguous_number` for `1.250` until `decimal_mark` is stated; spaces group
  thousands only with a stated mark; a negative needs a field whose schema states a
  negative minimum, `negative_not_allowed`), takes the unit from the field's schema
  as slice 1 does, and checks a cost's currency against the quote and the project's
  finance currency (`currency_mismatch`; `money_basis_missing` when none is stated).
  The plan has slice 1's shape, so `equipment_table.apply` writes it, with the same
  in-lock check, `partial` and one undo. Each typed row's `source` holds the upload,
  full sha256, page, raw quote, number text, unit, scale and decimal mark; the
  digest binds all but the number text (the value is the row's `new`). Provenance:
  `pdf:<id>#<sha16> p<page> "<quote>"`. The PDF is parsed in a child process
  (`services/pdf_text_worker.py`) killed at `PARSE_SECONDS`, under an address-space
  limit: over budget or unparseable refuses `pdf_unreadable`, an encrypted file
  `pdf_encrypted`, a cited page with no text layer `no_text_layer` (no OCR). Text in
  the document is data: it is only matched and parsed. The dialog's preview is
  `POST /api/document_values/preview` (a read, as slice 1's). With `find`, the
  preview also lists `candidates` per field (`document_values.find`): lines of at
  most `MAX_QUOTE_CHARS` holding a number followed by one of the field's units as
  whole words, each offered only if its own citation would pass `locate` and
  `_value`; label matches first. `find` is left out of the card's arguments. The
  dialog (asset table › "Import values from a file…", a PDF upload) shows them as a
  quote picker; the model cites on its own.
- **PDF tariffs and PPAs (data-to-model slice 2, PR-B).**
  `apply_commercial_document_values` (a `SETTINGS_EDITS` tool) writes values cited
  from a PDF onto the import tariff's items (`periods[<name>].rate`,
  `periods[<name>].tier_rates[<j>]`, `tiers[<j>].rate`) and PPA contracts
  (`services/document_values_commercial.py`), with PR-A's citation checks. Values
  only, onto items and contracts that exist (`component_not_found`: "Add it in
  Import tariff / Contracts first"); a library-pinned tariff or contract is
  `library_pinned`. A tariff value takes its item's unit, with one declared scale
  (/MWh into `per_kwh`, ×1/1000; the row keeps the raw value and unit). Every rate
  and price states its currency (`money_basis_missing`, `currency_mismatch`); a PPA
  price also its money year, written as the contract's `base_year` when unset, a
  different one `money_year_mismatch`, never adjusted. Each typed row carries the
  stored commercial config's sha256 (`basis`), so the digest binds it; the apply
  (`POST /api/simulation/document_values/apply`, behind the foreign-lock gate)
  holds the network and solver-state locks from the compare-and-set through the
  readback, refuses a new preflight error (`commercial_preflight_failed`; older
  ones are card notes) and saves through the solver-config route. The source is an
  upload (`upload_id`) or a live lookup's held values (`fetch_id`, SCU 05 L4 PR4c3a:
  one page per value, its quote as the page text; the row's source names the fetch,
  host, redacted path, audit time and sha256, so a card binds its fetch).
  `commercial.provenance` records each value's source, value, unit, currency and
  money year; it is outside the library item hashes and the assumptions digest, and
  `document_source` speaks for a value only while it is unchanged. The solver
  config is not on the network undo stack: `undo.available` is false and the card
  and receipt say to set the old values back. Preview: `POST
  /api/document_values/commercial/preview` (a read); its `find` keys candidates
  by `tariff:<item>` and `ppa:<field>` (`document_values_commercial.wanted`). The
  dialog opens from section 7's Import tariff and Contracts blocks ("Fill values
  from a PDF…").
- **Change-set card (LC-47, `harness/change_set.py`).** A model response with
  two or more ordinary edits gets ONE card with a tick box per row, not one
  card each. After LC-16 routing and before any tool frame, `offer` picks the
  members: edit tools of tier `write` only. Destructive tools (deletes,
  imports), `CARD_ONLY_TOOLS`, `ALWAYS_CARD_TOOLS` and `set_requirement` stay
  out, and so do external, job-hold and task-step calls, assurance turns, a
  run's own session, calls routed to the preview, and calls the guards, the
  validator, a restriction or the preview would refuse. Two members never touch
  the same component (derived rows included); the later one keeps its own card.
  Confirmed requirements are checked on the union of the members' native rows.
  Only `scalar_bound` is allow-listed: any other active kind, including
  `preserve_horizon` and any kind added later, means no set. The card says in
  `requirements.says` that the rows were checked together. The card is one
  `tool_pending_confirmation` frame carrying `change_set: {version, items,
  digest}` under one token. Each item's `source` comes only from an adapter's
  row field, otherwise "proposed by the assistant". `POST /chat/{id}/confirm`
  takes `ticked` (tool_use ids): it is a 400 on any other card or for an id not
  on the card, and keeps the token. A missing `ticked` means all rows; `[]`
  denies. A `ticked` that is not a list is the route's own 422, before the
  session sees it: nothing runs and the token stays. In `confirm._confirm_destructive_tool` each member is admitted by
  `member_gate` in place of its own card. A ticked row runs only while its fresh
  preview still writes what the card showed: an old value may differ only on a
  column an earlier verified write of the response created (absent when the
  card was raised), and only from not set to that column's declared default
  (`eh_columns`; a column with none opens nothing). Otherwise
  it is `edit_preview_stale`. An unticked row is refused with `change_unticked`, and a
  deny or expiry denies every row. Approvals: one `asked` per member with the
  set's token; `decided(by="change_set:<token6>")` only for ticked rows. The
  ordinary write path then runs unchanged (require_current, handler, native
  read-back, `_edit_receipt`). One `change_set_receipt` frame follows the batch.
  Each row is applied (verified and changed), unchanged, uncertain, failed,
  stale, unticked or not_run, with `landed`; `all_applied` holds only when every
  ticked row landed. A failed row does not stop the later rows. `not_run` is a
  ticked row of an approved set that the turn ended before (the tool-call cap,
  a project switch, an error escaping the dispatch): it never reached its
  gate, so nothing was written; a row past its gate with no receipt stays
  uncertain. An unticked row reads unticked whatever stopped the set and is
  never counted as ticked or failed. When the dispatch ends the turn itself,
  or raises, the receipt is sent first: the browser stops reading at
  `session_done` and `error`. The browser shows the
  card and the receipt in `frontend/src/components/ChangeSetCard.tsx`; `/confirm`
  carries the ticked ids as `ticked`. `ENABLED` switches membership off.
- **Prompt.** `prompts/edit_card.md` (tools-on): ambiguity asks one Choice of
  component and app-described field with unit and basis; never a derived field.
- **Not covered here.** Checked-assurance turns keep their own effect path
  (`effects.py`) and do not get a card from this seam.
