"""Old → new edit cards for the site, commercial and finance settings tools (Q3-CARDS-1, slice 2, group `site`).

set_site_connection, set_project_sites, set_finance_inputs, attach_tariff, import_urdb_tariff,
define_participants and set_site_anchor (LV08 R2) each register an `Adapter` here, in the style of the slice-1 adapters in
`harness/edit_card.py`. A preview writes nothing; the new values come from the tool's own pure
validator (`chat_tools._site_connection_plan`, `_attach_tariff_plan`, `_finance_request`,
`_urdb_request`, `site_service.validate_sites`) or, for the participants, from the handler run on an
isolated copy (`_sandbox`); the old values come from the store the tool writes, read only after the
caller's access was checked the way the handler checks it.
"""
from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from fastapi import HTTPException

from harness.edit_card import (STUDY_LEAF_CAP, _SECRET_KEY, Adapter, _note, _refuse, _sandbox,
                               _setting, _settings_row, register)
from harness.edit_card import _value_fingerprint as _fingerprint
from services import figure_words as FW

_TEXT_CAP = 120
_SECTION = "commercial"  # Commercial & parties, where the flow lists these settings


def _equal(a, b) -> bool:
    """Stored documents are equal when their JSON is (key order and int/float spelling aside)."""
    def norm(value):
        return json.dumps(value, sort_keys=True, default=str, allow_nan=False)

    try:
        return norm(a) == norm(b)
    except ValueError:  # a non-finite number: compare as the values they are
        return a == b


def _blank(value) -> bool:
    """A value the document would omit: nothing, an empty object or an empty list."""
    return value is None or value == {} or value == []


def _short(text: str) -> str:
    """A free-text string as the card shows it: cut at `_TEXT_CAP` characters."""
    return text if len(text) <= _TEXT_CAP else text[:_TEXT_CAP] + "\u2026"


def _title(key: str) -> str:
    return key.replace("_", " ").capitalize()


def _count(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else many or one + 's'}"


# ── cells and rows for whole-document settings ──────────────────────────────

def _cell(path: tuple, value):
    """A stored value as a card cell. A secret-like key only says whether it is set; a list or
    an object is summarised, never dumped."""
    if any(word in ".".join(map(str, path)).lower() for word in _SECRET_KEY):
        return None if value is None else "set"
    if isinstance(value, list):
        return _count(len(value), "item")
    if isinstance(value, dict):
        return _count(len(value), "field")
    if isinstance(value, str):
        return _short(value)
    return _setting(value)


def _doc_row(name: str, path: tuple, label: str, old, new, cell: Callable = _cell) -> dict:
    """One changed (or named) value. A change a count or "set" cannot show says "(changed)";
    the receipt then compares a fingerprint of the stored value."""
    row = _settings_row(name, ".".join(map(str, path)), label, None, None, says_name=label)
    old, new = (None if _blank(old) else old), (None if _blank(new) else new)
    old_cell, new_cell = cell(path, old), cell(path, new)
    if old_cell == new_cell and not _equal(old, new):
        new_cell = f"{new_cell} (changed)"
        row["fingerprint"] = _fingerprint(new)
    row["old"], row["new"], row["path"] = old_cell, new_cell, list(path)
    return row


def _walk(doc, path: tuple):
    for part in path:
        doc = doc.get(part) if isinstance(doc, dict) else None
    return doc


def _read_cell(row: dict, doc, cell: Callable = _cell):
    """The stored value for a row, as the card writes it (a note row has none)."""
    if row["role"] == "note":
        return None
    value = _walk(doc, tuple(row["path"]))
    value = None if _blank(value) else value
    if str(row["new"]).endswith(" (changed)") and row.get("fingerprint") == _fingerprint(value):
        return row["new"]
    return cell(tuple(row["path"]), value)


def _flat(doc, depth: int, skip=()) -> dict[tuple, Any]:
    """The document's leaves by key path; objects open `depth` levels, lists stay leaves."""
    out: dict[tuple, Any] = {}
    for key, value in (doc or {}).items():
        if key in skip:
            continue
        if isinstance(value, dict) and value and depth > 1:
            out.update({(key, *sub): leaf for sub, leaf in _flat(value, depth - 1).items()})
        else:
            out[(key,)] = value
    return out


def _doc_rows(name: str, old_doc, new_doc, label_of: Callable, *, depth: int = 2, skip=(), named=(),
              cell: Callable = _cell, old_extra: dict | None = None, new_extra: dict | None = None) -> list[dict]:
    """A row per leaf that differs, plus a row per leaf the user named; the extras add leaves."""
    before, after = _flat(old_doc, depth, skip), _flat(new_doc, depth, skip)
    before.update(old_extra or {})
    after.update(new_extra or {})
    rows = []
    for path in dict.fromkeys([*before, *after]):
        old, new = before.get(path), after.get(path)
        if _blank(old) and _blank(new) and path not in named:
            continue
        if not _equal(old, new) or path in named:
            rows.append(_doc_row(name, path, label_of(path), old, new, cell))
    return rows


def _cap(rows: list[dict], noun: str) -> list[dict]:
    if len(rows) <= STUDY_LEAF_CAP:
        return rows
    return rows[:STUDY_LEAF_CAP] + [_note("", "", noun, f"{len(rows) - STUDY_LEAF_CAP} more {noun} change.")]


def _changed(rows: list[dict]) -> bool:
    return any(row["role"] != "note" and (row["old"] != row["new"]) for row in rows)


def _acting() -> None:
    """The caller's identity, before anything is read (a caller without one gets the handler's 401)."""
    from services import chat_tools

    with chat_tools._acting():
        pass


def _solver_commercial() -> dict | None:
    from routers.simulation import get_solver_config

    commercial = (get_solver_config() or {}).get("commercial")
    return commercial if isinstance(commercial, dict) else None


# ── set_site_connection: the commercial root (poc_link, export_link, timezone) ──

_SITE_CONNECTION_WORDS = (("poc_link", "Point of connection"), ("export_link", "Export link"),
                          ("timezone", "Site time zone"))


def _site_connection_preview(args: dict) -> list[dict]:
    from services import chat_tools

    _acting()
    poc_link = args.get("poc_link")
    if not isinstance(poc_link, str) or not poc_link.strip():
        _refuse("invalid_edit_value", "Name the Link that is the point of connection (poc_link).")
    unset = chat_tools._UNSET
    sent = {key: args[key] for key in ("export_link", "timezone") if key in args}
    _, body, created = chat_tools._site_connection_plan(poc_link, args.get("export_link", unset),
                                                        args.get("timezone", unset))
    old = {} if created else (_solver_commercial() or {})
    rows = []
    for key, label in _SITE_CONNECTION_WORDS:
        if key == "poc_link" or key in sent:
            rows.append(_settings_row("Site connection", key, label, old.get(key), getattr(body.commercial, key),
                                      says_name=label))
    if not any(row["old"] != row["new"] for row in rows):
        _refuse("empty_edit", "The site connection already has these values.")
    return rows


def _site_connection_readback(args: dict, rows: list[dict]) -> list[Any]:
    stored = _solver_commercial() or {}
    return [_setting(stored.get(row["field"])) for row in rows]


register("set_site_connection", Adapter("settings_edit", _site_connection_preview, _site_connection_readback,
                                        section_id=_SECTION))


# ── attach_tariff: the project's import tariff ──────────────────────────────

def _tariff_cell(commercial: dict | None):
    """The import tariff as the panel names it: the pinned Library item, else the inline copy."""
    commercial = commercial or {}
    ref = commercial.get("import_tariff_ref")
    if isinstance(ref, dict):
        return _short(f"{ref.get('id')} v{ref.get('version')}")
    inline = commercial.get("import_tariff")
    if isinstance(inline, dict) or commercial.get("import_tariff_id"):
        return f"{_short(str((inline or {}).get('name') or commercial.get('import_tariff_id')))} (inline)"
    return None


def _attach_tariff_preview(args: dict) -> list[dict]:
    from services import chat_tools

    _acting()
    name = args.get("name")
    if not isinstance(name, str) or not name.strip():
        _refuse("empty_edit", "Name the Library tariff to attach.")
    version = args.get("version")
    # The Library read runs under the caller's organisation, as the handler's does.
    ref, commercial, _ = chat_tools._attach_tariff_plan(name, version, bool(args.get("replace_inline")))
    stored = _solver_commercial() or {}
    old = _tariff_cell(stored)
    if isinstance(stored.get("import_tariff_ref"), dict) and stored["import_tariff_ref"] == ref:
        _refuse("empty_edit", f"Tariff “{name}” version {ref['version']} is already attached.")
    return [_settings_row("Commercial", "import_tariff_ref", "Import tariff", old, _tariff_cell(commercial),
                          says_name="Import tariff")]


def _attach_tariff_readback(args: dict, rows: list[dict]) -> list[Any]:
    return [_tariff_cell(_solver_commercial()) for _ in rows]


register("attach_tariff", Adapter("settings_edit", _attach_tariff_preview, _attach_tariff_readback,
                                  section_id=_SECTION))


# ── import_urdb_tariff: an uploaded URDB rate becomes a Library tariff ──────

def _urdb_plan(args: dict):
    """(Library name, the tariff the upload converts to, the Library's latest version of that
    name and its payload). Nothing is stored. The caller's write access to the Library is
    checked before the upload is read or any old item is."""
    from routers import library
    from services import chat_tools
    from services.library import items as items_store
    from services.library import urdb

    with chat_tools._acting() as (db, user):
        org = library._target_org(db, user, None, write=True)
        file_id, name = args.get("file_id"), args.get("name")
        if not isinstance(file_id, str) or not isinstance(name, str):
            _refuse("empty_edit", "Name the uploaded URDB file (file_id) and the Library tariff name.")
        keys = ("cyclic_year", "accept_partial", "valid_from", "item_index", "tariff_id", "jurisdiction")
        body = chat_tools._urdb_request(file_id, name, **{key: args[key] for key in keys if key in args})
        item_name = library._item_name(body.name)
        try:
            tariff, _refusals, notes = urdb.urdb_to_tariff(
                body.urdb_response, name=item_name, cyclic_year=body.cyclic_year,
                accept_partial=body.accept_partial, tariff_id=body.tariff_id,
                jurisdiction=body.jurisdiction, valid_from=body.valid_from)
        except urdb.UrdbRefused as exc:
            _refuse("urdb_refused", str(exc)[:500], 422)
        except ValueError as exc:
            _refuse("urdb_invalid", str(exc)[:500], 422)
        payload = tariff.model_dump(mode="json")
        meta = {"source": "urdb", "provider": "OpenEI URDB", "notes": notes,
                "description": str(body.urdb_response.get("label") or "")[:500] or None}
        try:  # the Library's own refusals of a payload, a meta or a shipped name: the write's checks
            prepared = items_store.prepare_item("tariff", item_name, payload, meta)
        except ValueError as exc:
            _refuse("urdb_invalid", str(exc)[:500], 422)
        latest = items_store.latest_ref(db, org, "tariff", item_name)
        latest_payload = items_store.resolve(db, org, latest) if latest is not None else None
        if latest is not None and latest.hash == prepared.digest:
            _refuse("empty_edit", f"Library tariff “{item_name}” already holds this rate (version {latest.version}).")
        return item_name, payload, latest, latest_payload


def _tariff_facts(payload: dict | None) -> dict:
    payload = payload or {}
    return {"items": len(payload.get("items") or []), "valid_from": payload.get("valid_from"),
            "unsupported_fields": payload.get("unsupported_fields") or []}


def _urdb_preview(args: dict) -> list[dict]:
    name, payload, latest, latest_payload = _urdb_plan(args)
    label = f"Library tariff · {name}"
    new_version = 1 if latest is None else latest.version + 1
    row = _settings_row("Library tariff", f"tariff.{name}", label, None if latest is None else f"v{latest.version}",
                        f"v{new_version}", says_name=label)
    row["words"] = {"old": "not in the Library" if latest is None else f"v{latest.version}",
                    "new": f"v{new_version} from the upload"}
    before, after = _tariff_facts(latest_payload), _tariff_facts(payload)
    rows = [row]
    for key, text in (("items", "Tariff items"), ("valid_from", "Valid from"),
                      ("unsupported_fields", "URDB fields not mapped")):
        if key == "items" or latest is None and key == "valid_from" or not _equal(before[key], after[key]):
            rows.append(_doc_row("Library tariff", (name, key), f"{label} \u00b7 {text}",
                                 None if latest is None else before[key], after[key]))
    return rows


def _urdb_readback(args: dict, rows: list[dict]) -> list[Any]:
    from routers import library
    from services import chat_tools
    from services.library import items as items_store

    with chat_tools._acting() as (db, user):
        org = library._target_org(db, user, None, write=True)
        name = library._item_name(args["name"])
        latest = items_store.latest_ref(db, org, "tariff", name)
        facts = _tariff_facts(items_store.resolve(db, org, latest) if latest is not None else None)
    return [(None if latest is None else f"v{latest.version}") if "path" not in row
            else _read_cell(row, {name: facts}) for row in rows]


register("import_urdb_tariff", Adapter("settings_edit", _urdb_preview, _urdb_readback, section_id=_SECTION))


# ── set_finance_inputs: the finance case's inputs ───────────────────────────

_FINANCE_WORDS = {
    "currency": "Currency", "currency_year": "Currency year", "price_basis": "Price basis",
    "financial_close": "Financial close", "acquisition_date": "Acquisition date",
    "construction_start": "Construction start", "analysis_years": "Analysis years",
    "capex_phasing": "Capex phasing", "contingency_share": "Contingency", "replacement_rule": "Replacements",
    "replacement_capex": "Replacement capex", "escalation": "Escalation", "cod_by_asset": "COD",
    "degradation_by_asset": "Degradation", "depreciation_class_by_asset": "Depreciation class",
    "construction_months_by_asset": "Construction months", "debt": "Debt", "incentives": "Incentives",
    "tax_equity": "Tax equity", "tax_pack_id": "Tax pack", "hebesatz_pct": "Hebesatz (%)",
    "state_rate": "State / provincial rate", "tax_losses": "Tax losses", "financing_fee_tax": "Financing fee tax",
    "pwa_met": "Prevailing wage and apprenticeship met", "small_business_163j": "Small business (§163(j) exempt)",
    "wacc_nominal": "WACC", "cost_of_equity": "Cost of equity", "inflation": "Inflation",
    "reserves_rate": "Reserves interest rate", "participants": "Participants",
    "terminal_value.method": "Terminal value method", "terminal_value.value": "Terminal value",
    "solve_ppa.contract_id": "PPA contract", "solve_ppa.target_irr": FW.name("target_equity_irr"),
    "solve_ppa.target_year": "Target year", "island_outage.hours_per_year": "Expected outage hours a year",
    "island_outage.source": "Source of the outage hours",
}


def _finance_label(path: tuple) -> str:
    joined = ".".join(path)
    if joined in _FINANCE_WORDS:
        return _FINANCE_WORDS[joined]
    head = _FINANCE_WORDS.get(path[0], _title(path[0]))
    return head if len(path) == 1 else f"{head} · {path[1]}"


def _stored_finance():
    from routers.simulation import _state

    return getattr(_state["solver_config"], "finance", None)


def _finance_preview(args: dict) -> list[dict]:
    from routers import simulation
    from services import chat_tools
    from services.finance.investment_case_runner import finance_digest, finance_inputs_or_422
    from services.pypsa_service import PyPSAService

    _acting()
    finance = args.get("finance")
    clear = bool(args.get("clear"))
    if_match = args.get("if_match")
    body, tag = chat_tools._finance_request(if_match if isinstance(if_match, str) else "", finance, clear)
    if simulation._solver_in_flight_ctx(PyPSAService.get_active_context()):
        _refuse("solver_in_flight", "A solve is running on this project; change the finance inputs after it "
                "finishes.", 409)
    new = None
    if body.finance is not None:  # the route validates the body (422) before it compares the tag (412)
        try:
            new = finance_inputs_or_422(body.finance).model_dump(mode="json")
        except HTTPException as exc:
            detail = exc.detail if isinstance(exc.detail, dict) else {}
            _refuse("invalid_edit_value", str(detail.get("message") or exc.detail)[:300], exc.status_code)
    old = _stored_finance()
    stale = simulation._entity_tag(tag)
    if stale != "*" and stale != finance_digest(old):
        _refuse("finance_changed", "The finance inputs changed since they were read; reload and re-apply the edit.",
                412)
    if new is None:
        if old is None:
            _refuse("empty_edit", "No finance inputs are stored; there is nothing to clear.")
        rows = [_doc_row("Finance inputs", ("finance",), "Finance inputs", old, None)]
    else:
        # A first save names its fields; a replacement shows what differs from the stored inputs.
        if old is None:  # nothing stored yet: the fields the call names (the rest are defaults)
            old_doc, new_doc = {}, {k: v for k, v in new.items() if k in finance}
        else:
            old_doc, new_doc = old, new
        rows = _cap(_doc_rows("Finance inputs", old_doc, new_doc, _finance_label, depth=2), "finance inputs")
    if not _changed(rows):
        _refuse("empty_edit", "The finance inputs already have these values.")
    return rows


def _finance_readback(args: dict, rows: list[dict]) -> list[Any]:
    stored = _stored_finance()
    return [_read_cell(row, {"finance": stored} if row.get("path") == ["finance"] else stored) for row in rows]


register("set_finance_inputs", Adapter("settings_edit", _finance_preview, _finance_readback, section_id=_SECTION))


# ── define_participants: the value-flow config ──────────────────────────────

_VF_WORDS = {"template": "Template", "participants": "Participants", "externals": "External parties",
             "asset_owners": "Asset owners", "tariff_payees": "Who is paid each tariff item",
             "export_revenue_to": "Export revenue goes to", "hub_members": "Energy hub",
             "allocation.basis": "Allocation key", "allocation.shares": "Allocation shares",
             "connection_fee_payee": "Connection fee payee", "splits": "Stream split"}
_VF_DERIVED = ("template_version", "built_digest", "built_inputs_digest")


def _vf_keyed(value_flows):
    """The config with its participants and asset owners keyed, so a card row names one."""
    if not isinstance(value_flows, dict):
        return value_flows
    keyed = dict(value_flows)
    if isinstance(keyed.get("participants"), list):
        keyed["participants"] = {str(p.get("id")): p for p in keyed["participants"] if isinstance(p, dict)}
    if isinstance(keyed.get("asset_owners"), list):
        keyed["asset_owners"] = {f"{a.get('component')}:{a.get('asset_id')}": a.get("owner")
                                 for a in keyed["asset_owners"] if isinstance(a, dict)}
    if isinstance(keyed.get("splits"), list):
        # K4: one row per split stream, its shares the cell.
        keyed["splits"] = {str(x.get("stream")): x.get("shares")
                           for x in keyed["splits"] if isinstance(x, dict)}
    return keyed


def _vf_cell(path: tuple, value):
    if path[0] == "participants" and len(path) == 2 and isinstance(value, dict):
        return f"{_short(str(value.get('role')))} · {_short(str(value.get('name')))}"
    if path[0] == "splits" and len(path) == 2 and isinstance(value, dict):
        return " · ".join(f"{_short(str(q))} {round(100 * float(v), 2):g}%"
                          for q, v in sorted(value.items()) if isinstance(v, (int, float)))
    return _cell(path, value)


def _vf_label(path: tuple) -> str:
    joined = ".".join(path)
    if joined in _VF_WORDS:
        return _VF_WORDS[joined]
    if path[0] == "participants" and len(path) == 2:
        return f"Participant · {path[1]}"
    if path[0] == "asset_owners" and len(path) == 2:
        return f"Asset owner · {path[1]}"
    head = _VF_WORDS.get(path[0], _title(path[0]))
    return head if len(path) == 1 else f"{head} · {path[1]}"


def _stored_value_flows():
    commercial = getattr(_stored_state(), "commercial", None)
    return commercial.get("value_flows") if isinstance(commercial, dict) else None


def _stored_state():
    from routers.simulation import _state

    return _state["solver_config"]


def _participants_preview(args: dict) -> list[dict]:
    from routers import simulation
    from services import chat_tools
    from services.pypsa_service import PyPSAService

    _acting()
    kwargs = {key: args[key] for key in ("template", "config", "clear", "replace") if key in args}
    if simulation._solver_in_flight_ctx(PyPSAService.get_active_context()):
        _refuse("solver_in_flight", "A solve is running on this project; change the participants after it "
                "finishes.", 409)
    old = _stored_value_flows()
    result: list[dict] = []
    # The handler on an isolated copy: its template build, its replace guard and the route's own
    # validation all run natively, and the stored config is the copy's after it.
    candidate = _sandbox(lambda: result.append(chat_tools.define_participants(**kwargs)))
    if result and result[0].get("saved") is False:
        _refuse("value_flows_drafts_need_pricing", str(result[0].get("message") or "The template needs contracts "
                "the project does not have."), 409)
    commercial = getattr(candidate.solver_state["solver_config"], "commercial", None)
    new = commercial.get("value_flows") if isinstance(commercial, dict) else None
    named = {("template",)} if kwargs.get("template") else set()
    rows = _doc_rows("Participants", _vf_keyed(old), _vf_keyed(new), _vf_label, depth=2, skip=_VF_DERIVED,
                     named=named, cell=_vf_cell)
    for row in rows:
        if _is_split_row(row):
            # K4 (GK B): the requested shares, so the receipt judges the stored ones
            # unrounded, not the 0.01 % cell.
            row["shares"] = _walk(_vf_keyed(new), tuple(row["path"]))
    rows = _cap(rows, "participant settings")
    if not _changed(rows):
        _refuse("empty_edit", "The participants already have these values.")
    return rows


def _is_split_row(row: dict) -> bool:
    path = row.get("path") or []
    return row.get("role") != "note" and len(path) == 2 and path[0] == "splits"


def _same_shares(stored, wanted) -> bool:
    """Both split share maps name the same parties with shares within the
    validator's tolerance (`models.commercial`, 1e-9)."""
    if not isinstance(stored, dict) or not isinstance(wanted, dict):
        return _blank(stored) and _blank(wanted)
    if set(stored) != set(wanted):
        return False
    try:
        return all(abs(float(stored[q]) - float(wanted[q])) <= 1e-9 for q in wanted)
    except (TypeError, ValueError):
        return False


def _participants_readback(args: dict, rows: list[dict]) -> list[Any]:
    stored = _vf_keyed(_stored_value_flows())
    out = []
    for row in rows:
        cell = _read_cell(row, stored, _vf_cell)
        if _is_split_row(row) and "shares" in row and cell == row["new"] \
                and not _same_shares(_walk(stored, tuple(row["path"])), row["shares"]):
            cell = f"{cell} (stored shares differ)"
        out.append(cell)
    return out


register("define_participants", Adapter("settings_edit", _participants_preview, _participants_readback,
                                        section_id=_SECTION))


# ── set_project_sites: the project's site document ──────────────────────────

_SITE_WORDS = {"name": "Name", "buses": "Buses", "boundary": "Boundary", "origin.lng": "Origin longitude",
               "origin.lat": "Origin latitude"}


def _sites_keyed(doc: dict) -> dict:
    keyed = dict(doc)
    keyed["sites"] = {s["id"]: s for s in doc.get("sites") or [] if isinstance(s, dict) and "id" in s}
    return keyed


def _sites_cell(path: tuple, value):
    if value is None:
        return None
    if path[0] == "sites" and len(path) == 2:  # a whole site added or removed
        return ", ".join([_count(len(value.get("boundary") or []), "vertex", "vertices") + " boundary",
                          _count(len(value.get("buses") or []), "bus", "buses"),
                          _count(len(value.get("placements") or {}), "placement")])
    if path[0] == "sites" and len(path) == 4 and path[2] == "placements" and isinstance(value, dict):
        return ", ".join(f"{axis} {_setting(value.get(axis))}" for axis in ("x", "y", "heading"))
    if path[0] == "sites" and len(path) == 3 and path[2] == "boundary" and isinstance(value, list):
        return _count(len(value), "vertex", "vertices")
    return _cell(path, value)


def _sites_label(doc: dict) -> Callable[[tuple], str]:
    names = {sid: _short(str(site.get("name") or sid)) for sid, site in doc.items()}

    def label(path: tuple) -> str:
        if path[0] == "sites":
            site = f"Site · {names.get(path[1], path[1])}"
            if len(path) == 2:
                return site
            rest = ".".join(path[2:])
            if path[2] == "placements" and len(path) == 4:
                return f"{site} · Placement {path[3]}"
            return f"{site} · {_SITE_WORDS.get(rest, _title(rest))}"
        if path[0] == "asset_footprints":
            return "Footprint · " + " · ".join(path[1:])
        return _title(".".join(path))

    return label


def _sites_project(args: dict):
    """The project's storage dir, resolved and lock-checked as `PUT .../sites` does it."""
    from routers import projects
    from services import chat_tools, project_registry

    with chat_tools._acting() as (db, user):
        name = args.get("name")
        if not isinstance(name, str) or not name.strip():
            _refuse("empty_edit", "Name the project whose sites to edit.")
        dest, name = projects._resolve_project_src(name, db, user)
        if not dest.exists():
            _refuse("project_not_found", f"Project '{name}' not found", 404)
        projects._check_project_lock(db, project_registry.find_project(db, user, name), user)
        return dest


def _stored_sites(dest) -> dict:
    from services import site_service

    return site_service.read_sites(dest)


def _sites_preview(args: dict) -> list[dict]:
    from services import site_service

    dest = _sites_project(args)
    sites = args.get("sites")
    try:  # the route's own validation and size cap
        site_service.validate_sites(sites)
        site_service.serialise(sites)
    except site_service.SitesInvalid as exc:
        _refuse("invalid_edit_value", str(exc), 422)
    except site_service.SitesTooLarge as exc:
        _refuse("invalid_edit_value", str(exc), 413)
    old, new = _sites_keyed(_stored_sites(dest)), _sites_keyed(sites)
    # A site only one side has is one row; the sites both have show the values that differ.
    added = {i: s for i, s in new["sites"].items() if i not in old["sites"]}
    removed = {i: s for i, s in old["sites"].items() if i not in new["sites"]}
    both = {k: v for k, v in old.items() if k != "sites"}, {k: v for k, v in new.items() if k != "sites"}
    shared = [i for i in old["sites"] if i in new["sites"]]
    before = {**both[0], "sites": {i: old["sites"][i] for i in shared}}
    after = {**both[1], "sites": {i: new["sites"][i] for i in shared}}
    names = {**{i: s.get("name") for i, s in new["sites"].items()}, **{i: s.get("name") for i, s in old["sites"].items()}}
    rows = _doc_rows("Sites", before, after, _sites_label({i: {"name": n} for i, n in names.items()}),
                     depth=4, skip=("version",), cell=_sites_cell,
                     old_extra={("sites", i): s for i, s in removed.items()},
                     new_extra={("sites", i): s for i, s in added.items()})
    rows = _cap(rows, "site settings")
    if removed:
        rows.append(_note("", "", "sites", "A removed site also loses its cached map context."))
    if not _changed(rows):
        _refuse("empty_edit", "The project already has this site document.")
    return rows


def _sites_readback(args: dict, rows: list[dict]) -> list[Any]:
    stored = _sites_keyed(_stored_sites(_sites_project(args)))
    return [_read_cell(row, stored, _sites_cell) for row in rows]


register("set_project_sites", Adapter("settings_edit", _sites_preview, _sites_readback, section_id="project"))


# ── set_site_anchor: the project's confirmed site coordinates (LV08 R2) ──────
#
# The card binds the project, the anchor's stored revision, the model's
# expected_revision and the validated new anchor. An expected_revision that is
# not the stored one is refused before any card (`file_changed_since_read`); an
# anchor written after the card (even with the same values) moves the revision,
# so confirm refuses `edit_preview_stale` and writes nothing. The write is `anchor.write_anchor`
# only (chat_tools.set_site_anchor), which validates again and compares the revision.

_ANCHOR_WORDS = (("lat", "Latitude", "°"), ("lng", "Longitude", "°"), ("source", "Source", ""),
                 ("confirmed", "Confirmed", ""))


def _anchor_state(args: dict) -> tuple[Any, dict, dict]:
    """(project, stored document, validated new anchor), checked as the route and the write check them."""
    from routers.deps import require_project_access
    from routers.site_scene import _check_lock
    from services import chat_tools
    from services.site_scene import anchor
    from services.site_scene.contract import SceneError

    name = args.get("name")
    if not isinstance(name, str) or not name.strip():
        _refuse("empty_edit", "Name the project whose site coordinates to set.")
    body = {k: args.get(k) for k in ("lat", "lng", "source", "confirmed")}
    with chat_tools._acting() as (db, user):
        project = require_project_access(name, db=db, user=user)
        _check_lock(project, db, user)
        try:
            new = anchor.validate_anchor(body)
            stored = anchor.read_anchor(project.directory)
        except SceneError as exc:
            raise chat_tools._scene_refusal(exc) from None
    expected = args.get("expected_revision")
    if not isinstance(expected, int) or isinstance(expected, bool):
        _refuse("invalid_edit_value", "Pass get_site_anchor's revision as expected_revision.")
    if expected != stored["revision"]:
        # The kind `require_current` turns into `edit_preview_stale` at confirm.
        raise HTTPException(409, {"error_kind": "file_changed_since_read",
                                  "message": "the site coordinates changed since they were read (expected_revision "
                                             f"{expected}, stored revision {stored['revision']}); read them again "
                                             "with get_site_anchor and redo the change on the current values"})
    return project, stored, new


def _anchor_preview(args: dict) -> list[dict]:
    _, stored, new = _anchor_state(args)
    old = stored.get("anchor") or {}
    rows = [_settings_row("Site coordinates", field, label, old.get(field), new[field], unit)
            for field, label, unit in _ANCHOR_WORDS]
    if old == new:
        _refuse("empty_edit", "The project already has these site coordinates.")
    if old and (old.get("lat"), old.get("lng")) != (new["lat"], new["lng"]):
        example = stored.get("example")
        note = ("The example layout moves with it. What you changed yourself stays."
                if isinstance(example, dict) and not example.get("moved")
                else "Moving the anchor does not move an existing Site; Sites far from it are flagged.")
        rows.append(_note("Settings", "Site coordinates", "note_0", note))
    return rows


def _anchor_binding(args: dict) -> dict:
    project, stored, new = _anchor_state(args)
    return {"project": project.uuid or project.name, "revision": stored["revision"],
            "expected_revision": args.get("expected_revision"), "anchor": new}


def _anchor_readback(args: dict, rows: list[dict]) -> list[Any]:
    """The stored anchor's values, read from the sidecar the write replaced."""
    from routers.deps import require_project_access
    from services import chat_tools
    from services.site_scene import anchor

    with chat_tools._acting() as (db, user):
        stored = anchor.read_anchor(require_project_access(args.get("name"), db=db, user=user).directory)
    now = stored.get("anchor") or {}
    return [None if row["role"] == "note" else _setting(now.get(row["field"])) for row in rows]


def _anchor_says(args: dict, rows: list[dict]) -> str:
    new = {r["field"]: r["new"] for r in rows if r["role"] == "typed"}
    state = "confirmed" if new.get("confirmed") else "a draft (admits no Site yet)"
    return (f"Sets the site coordinates to {new.get('lat')}, {new.get('lng')} ({new.get('source')}), "
            f"{state}")


register("set_site_anchor", Adapter("settings_edit", _anchor_preview, _anchor_readback, section_id="project",
                                    binding=_anchor_binding, says=_anchor_says))


# ── site_scene_apply: one exact 3D site preview (SC-07 S1, GK B G1) ──────────
#
# The card binds the owner, the project, the Site, the proposal id, its
# input_hash, its base revision and the expected revision; any of them missing
# or not the caller's live preview is refused before a card. A scene that moved
# after the card (another apply) is `file_changed_since_read` at confirm, which
# `require_current` turns into `edit_preview_stale`. The write is
# `proposals.apply` only (services/site_scene/chat.apply), as the route's.

_SCENE_ACTIONS = {"generate_native": "Generate buildings", "edit_buildings": "Correct buildings",
                  "bind_targets": "Attach model items", "place_existing": "Place model items",
                  "rebind": "Attach again", "detach": "Take items off the site",
                  "undo_detach": "Put items back on the site"}
NO_MODEL_CHANGE = ("No model value changes: no component, connection, run or result. "
                   "Only what the 3D site shows and attaches changes.")


def _targets(entry: dict) -> list[tuple[dict, bool, str | None]]:
    """(fingerprint, attachable, placement key) for each model target a stored preview names."""
    stored, action = entry.get("stored") or {}, entry["action"]
    if action == "bind_targets":
        return [(step["new"]["expect"], True, None) for step in stored.get("plan") or [] if "new" in step]
    if action == "place_existing":
        return [(step["expect"], False, key) for key, step in (stored.get("plan") or {}).items()]
    if action == "rebind":
        return [(stored["expect"], "placement" not in stored, stored.get("placement"))]
    return []  # detach and undo_detach name placed keys; apply re-derives them under the lock


def _recheck_targets(project, entry: dict) -> None:
    """
    SC-07 S4 (GK B G9, H5): each target the preview names is still the
    instance it was, on the same bus and carrier, before a card is shown. This
    adds to apply's own check (associations._check) and never replaces it.
    """
    from services.pypsa_service import PyPSAService
    from services.site_scene import associations, chat, proposals
    from services.site_scene.contract import SceneError

    targets = _targets(entry)
    if not targets:
        return
    try:
        with PyPSAService.get_lock():
            n = proposals._open_network(project.directory)
            recorded = proposals._recorded_bindings(project.directory)
            for expect, attachable, key in targets:
                prior = recorded.get(key) if key else None
                associations._check(n, expect, prior if isinstance(prior, str) else None, attachable=attachable)
    except SceneError as exc:
        raise chat.refusal(exc) from None


def _scene_state(args: dict) -> tuple[Any, str, dict, dict]:
    """(project, owner, live entry, current scene), checked as `chat.apply` checks them."""
    from services.site_scene import chat, store

    site_id, pid = args.get("site_id"), args.get("proposal_id")
    chat.check_apply_args(site_id, pid, args.get("input_hash"), args.get("expected_revision"))
    with chat.scope(write=True) as (_db, _user, project, owner):
        chat._site_known(project, site_id)
        entry = chat.reviewed_entry(project, owner, site_id, pid, args["input_hash"], args["expected_revision"])
        scene = store.read_scene(project.directory, site_id)
        _recheck_targets(project, entry)
    if scene.get("revision") != args["expected_revision"]:
        # The kind `require_current` turns into `edit_preview_stale` at confirm.
        raise HTTPException(409, {"error_kind": "file_changed_since_read",
                                  "message": f"the 3D site changed since the preview (revision "
                                             f"{scene.get('revision')}, preview built on {args['expected_revision']}); "
                                             "prepare it again with site_scene_prepare"})
    return project, owner, entry, scene


def _placed_words(entry: dict, at: dict, words: dict, planned: str) -> str:
    """Where an item stands, in words; a place that differs from the plan never reads as the plan (F2)."""
    text = _where_placed(entry, words)
    if _place_of(entry) != at and text == planned:
        return f"{text}, not exactly the planned place"
    return text


def _target_text(expect: dict, unit: str | None) -> str:
    """The exact target (H1): its name and kind in words, its bus, carrier and unit (U4: no class key)."""
    from services.site_scene import associations, chat

    kind = associations.KIND_WORDS.get(expect["class"], "model item")
    parts = [f"bus “{chat._text(expect.get('bus'))}”"]
    if expect.get("carrier"):
        parts.append(f"carrier {chat._text(expect['carrier'])}")
    if unit:
        parts.append(unit)
    return f"{chat._text(expect['name'])} · {kind} ({', '.join(parts)})"


def _units(n, expects: list[dict]) -> dict:
    """`<Class>:<name>` (and None for a rebound association) -> the target's unit, read from the open network."""
    from services.site_scene import associations

    out = {f"{e['class']}:{e['name']}": associations._unit(n, e["class"], e["name"]) for e in expects}
    if len(expects) == 1:
        out[None] = next(iter(out.values()))
    return out


# SC-07 S5 (GK B J1): each target the card maps is a typed row whose new value
# is a state in words; the receipt reads the same words back from disk (the
# scene and sites.json D06 bindings, under the network lock) and compares them.
# A target that is missing or different reads back other words: uncertain.
ATTACHED, NOT_ATTACHED = "attached", "not attached"
MARKED, NOT_MARKED = "marked unavailable", "not marked"
NOT_PLACED, OTHER_ITEM = "not placed", "the site shows a different item there"
ON_SITE, OFF_SITE, OFF_MODEL = "on the site", "off the site, still in the model", "off the site and not in the model"
NOT_READ = "not read back: the project is not open"


def _place_of(entry: dict) -> dict:
    """A placement's stored values, compared as stored, never as their rounded words (GK B F2)."""
    return {k: entry.get(k) for k in ("x", "y", "heading", "on")}


def _where_placed(entry: dict, words: dict) -> str:
    """A placement in words, the same on the card and the receipt."""
    from services.site_scene import chat

    return (f"x {entry['x']:g} m, y {entry['y']:g} m, heading {entry['heading']:g}°, "
            f"{chat._on_words(words, entry.get('on'))}")


def _target_row(i: int, label: str, old: str, new: str, check: dict, not_compared: tuple[str, ...]) -> dict:
    # Expert shows the field: "Item 2" in words, never a key (S5a shots).
    row = _settings_row("3D site", f"Item {i}", label, old, new, says_name=label)
    row["check"], row["not_compared"] = check, list(not_compared)
    return row


def _expect(expect: dict) -> dict:
    return {k: expect.get(k) for k in ("class", "name", "bus", "carrier")}


def _model_rows(project, owner, entry: dict, scene: dict) -> list[dict]:
    """
    One row per target the preview maps, with its full identity and no model
    value (G9, H1), in words (U4, J3). A `keep` step changes nothing and is a
    note, never a done row (J1). Associations the bind drops are shown too.
    """
    from services.pypsa_service import PyPSAService
    from services.site_scene import associations, chat, proposals

    rows: list[dict] = []
    preview, stored, action = entry["preview"], entry.get("stored") or {}, entry["action"]
    picked = chat.picks(project, owner, entry["site_id"], entry["id"])
    with PyPSAService.get_lock():
        n = proposals._open_network(project.directory)
        units = _units(n, [t[0] for t in _targets(entry)])
        words = chat.feature_words(scene, n)
        labels = {a["id"]: associations._assoc_label(n, a) for a in scene.get("associations") or []}

    def note(text: str) -> None:
        rows.append(_note("Settings", "3D site", f"note_{len(rows)}", text))

    def add(label, old, new, check, not_compared=()):
        rows.append(_target_row(sum(1 for r in rows if r.get("check")) + 1, label, old, new, check, not_compared))

    if action == "bind_targets":
        kept = set()
        steps = iter(s for s in stored.get("plan") or [])
        for row in preview.get("associations") or []:
            step = next(steps, {})
            where = chat.feature_word(words, row.get("feature"))
            if "new" in step:
                text = f"Attach {_target_text(step['new']['expect'], row.get('unit'))} to {where}"
                if row.get("weight") is not None:
                    text += f", share {row['weight'] * 100:g} %"
                if row.get("feature") in picked:
                    text += f". Picked from {picked[row['feature']]} candidates"
                add(text, NOT_ATTACHED, ATTACHED,
                    {"kind": "attach", "feature": row.get("feature"), "weight": row.get("weight"),
                     **_expect(step["new"]["expect"])}, ("unit", "capacity"))
            elif "keep" in step:
                kept.add(step["keep"].get("id"))
                note(f"Keeps {chat._text(labels.get(step['keep'].get('id')) or step['keep'].get('name_at_bind'))} "
                     f"attached to {where}: no change")
            else:
                add(f"No {chat._text(row.get('carrier'))} load in the model for {where}", NOT_MARKED, MARKED,
                    {"kind": "gap", "feature": row.get("feature"), "carrier": row.get("carrier")})
        for a in scene.get("associations") or []:
            if a.get("id") not in kept:  # the bind replaces the list: what it does not keep, it drops
                add(f"Take {chat._text(labels.get(a['id']))} off {chat.feature_word(words, a.get('feature'))}",
                    ATTACHED, NOT_ATTACHED, {"kind": "dropped", "association": a.get("id")})
    elif action == "place_existing":
        placed = (scene.get("site") or {}).get("placements") or {}
        for key, step in (stored.get("plan") or {}).items():
            old = _where_placed(placed[key], words) if key in placed else NOT_PLACED
            add(f"Place {_target_text(step['expect'], units.get(key))}", old, _where_placed(step["entry"], words),
                {"kind": "place", "key": key, **_expect(step["expect"]), "at": _place_of(step["entry"])},
                ("footprint size",))
    elif action == "rebind":
        expect = stored["expect"]
        new = associations._label(None, expect["class"], expect["name"])
        if "placement" in stored:
            was = associations._label(None, preview.get("class") or expect["class"], preview.get("was") or "")
            at = ((scene.get("site") or {}).get("placements") or {}).get(stored["placement"])
            add(f"Attach again: the placed item {chat._text(was)} becomes {_target_text(expect, units.get(None))}",
                chat._text(was), chat._text(new), {"kind": "replaced", "key": stored["placement"], **_expect(expect),
                                                   "at": _place_of(at) if at else None},
                ("unit", "capacity"))
        else:
            where = chat.feature_word(words, preview.get("feature"))
            was = labels.get(stored["association"]) or preview.get("was")
            add(f"Attach again on {where}: {_target_text(expect, units.get(None))}", chat._text(was),
                chat._text(new), {"kind": "rebind", "association": stored["association"], **_expect(expect)},
                ("unit", "capacity"))
    else:
        detach = action == "detach"
        for item in preview.get("items") or []:
            cls, name = str(item.get("key")).split(":", 1)
            count = len(item.get("associations") or [])
            label = f"{chat._text(item.get('label'))}, with {count} attachment{'' if count == 1 else 's'}"
            # Detach writes the placement, the memberships and the attachments; the restore puts each back (F3).
            check = {"kind": "detach" if detach else "restore", "key": item.get("key"), "class": cls, "name": name,
                     "associations": sorted(a.get("id") for a in item.get("associations") or []),
                     "groups": [] if detach else sorted(g.get("id") for g in item.get("groups") or []),
                     "at": None if detach else _place_of(stored["derived"]["restore"][item.get("key")]["entry"])}
            back = f"back on the site with {count} attachment{'' if count == 1 else 's'}"
            add(label, ON_SITE if detach else OFF_SITE, OFF_SITE if detach else back, check)
    for finding in preview.get("findings") or []:
        note(chat._text(finding.get("message")) or "")
    rows.append(_settings_row("3D site", "revision", "Scene revision", scene.get("revision"),
                              scene.get("revision", 0) + 1))
    note(NO_MODEL_CHANGE)
    return rows


def _live(n, cls: str, uid, fallback: str | None = None) -> str | None:
    from services import component_identity

    if uid:
        return component_identity.name_of(n, cls, uid)
    return fallback


def _same_target(n, check: dict, name: str | None) -> bool:
    """The live instance is the planned one: same class and name, on the same bus and carrier."""
    from services.site_scene import associations

    if name != check["name"] or not associations._exists(n, check["class"], name):
        return False
    now = associations._fingerprint(n, check["class"], name)
    return (now["bus"], now["carrier"]) == (check["bus"], check["carrier"])


def _read_target(n, check: dict, scene: dict, recorded: dict, words: dict, row: dict) -> str:
    """What the site holds now for one target row, in the row's own words (J1)."""
    from services.site_scene import associations, chat

    kind, assoc = check["kind"], {a.get("id"): a for a in scene.get("associations") or []}
    placed = (scene.get("site") or {}).get("placements") or {}
    if kind == "attach":
        for a in scene.get("associations") or []:
            if (a.get("feature") == check["feature"] and a.get("class") == check["class"]
                    and a.get("weight") == check["weight"]
                    and _same_target(n, check, _live(n, a["class"], a.get("uid")))):
                return ATTACHED
        return NOT_ATTACHED
    if kind == "gap":
        hit = any(a.get("feature") == check["feature"] and not a.get("uid") and a.get("carrier") == check["carrier"]
                  for a in scene.get("associations") or [])
        return MARKED if hit else NOT_MARKED
    if kind == "dropped":
        return ATTACHED if check["association"] in assoc else NOT_ATTACHED
    if kind == "place":
        key = check["key"]
        if key not in placed:
            return NOT_PLACED
        if not _same_target(n, check, _live(n, check["class"], recorded.get(key), check["name"])):
            return OTHER_ITEM
        return _placed_words(placed[key], check["at"], words, row["new"])
    if kind in ("rebind", "replaced"):
        if kind == "rebind":
            a = assoc.get(check["association"])
            name = _live(n, check["class"], a.get("uid")) if a else None
        else:
            new_key = f"{check['class']}:{check['name']}"
            name = _live(n, check["class"], recorded.get(new_key), check["name"]) if new_key in placed else None
        if name is None:
            return NOT_ATTACHED
        label = chat._text(associations._label(None, check["class"], name))
        if not _same_target(n, check, name):
            return OTHER_ITEM
        # The new item keeps the old one's place (J1: a placement's x/y/heading/on).
        if kind == "replaced" and check.get("at") and _place_of(placed[new_key]) != check["at"]:
            return f"{label}, moved to {_where_placed(placed[new_key], words)}"
        return label
    key = check["key"]
    left = sorted(a_id for a_id, a in assoc.items() if a.get("feature") == key)
    groups = sorted(g.get("id") for g in scene.get("groups") or [] if key in (g.get("members") or []))
    if kind == "detach":
        if key in placed or left or groups:
            return ON_SITE
        return OFF_SITE if associations._exists(n, check["class"], check["name"]) else OFF_MODEL
    if key not in placed:
        return OFF_SITE
    as_planned = (left == check["associations"] and groups == check["groups"]
                  and _place_of(placed[key]) == check["at"])
    return row["new"] if as_planned else ON_SITE


def _scene_preview(args: dict) -> list[dict]:
    from services.site_scene import chat

    project, owner, entry, scene = _scene_state(args)
    if entry["action"] in chat.MODEL_ACTIONS:
        change = _settings_row("3D site", "change", "Change", None, _SCENE_ACTIONS[entry["action"]])
        return [change, *_model_rows(project, owner, entry, scene)]
    s = chat.summarize(scene.get("buildings") or [], entry["preview"].get("buildings") or [])
    name = "3D site"
    rows = [_settings_row(name, "change", "Change", None, _SCENE_ACTIONS.get(entry["action"], entry["action"])),
            _settings_row(name, "buildings", "Buildings", s["buildings_before"], s["buildings_after"]),
            _settings_row(name, "revision", "Scene revision", scene.get("revision"), scene.get("revision", 0) + 1)]
    counts = s["counts"]
    rows.append(_note("Settings", name, "note_0",
                      f"Added {counts['added']}, changed {counts['changed']}, removed {counts['removed']} "
                      "buildings. Only the 3D site changes: no model, network, run or result."))
    return rows


def _scene_binding(args: dict) -> dict:
    project, owner, entry, scene = _scene_state(args)
    return {"owner": owner, "project": project.uuid or project.name, "site_id": args["site_id"],
            "proposal_id": entry["id"], "input_hash": entry["input_hash"], "base_revision": entry["base_revision"],
            "expected_revision": args["expected_revision"], "scene_revision": scene.get("revision")}


def _scene_readback(args: dict, rows: list[dict]) -> list[Any]:
    """The committed scene's values, read from disk: the store the apply wrote and, for a model
    action, each target against the open network and the D06 bindings (J1), never apply's return."""
    from services.pypsa_service import PyPSAService
    from services.site_scene import chat, proposals, store

    with chat.scope() as (_db, _user, project, _owner):
        targets = [row for row in rows if row.get("check")]
        if targets:
            with PyPSAService.get_lock():
                scene = store.read_scene(project.directory, args.get("site_id"))
                try:
                    n = proposals._open_network(project.directory)
                except Exception:  # noqa: BLE001 — nothing to compare against: every target is unread
                    n = None
                recorded = proposals._recorded_bindings(project.directory)
                words = chat.feature_words(scene, n)
                read = {id(row): NOT_READ if n is None else _read_target(n, row["check"], scene, recorded, words, row)
                        for row in targets}
        else:
            scene = store.read_scene(project.directory, args.get("site_id"))
            read = {}
    now = {"buildings": len(scene.get("buildings") or []), "revision": scene.get("revision")}
    out = []
    for row in rows:
        if row["role"] == "note":
            out.append(None)
        elif row["field"] == "change":
            out.append(rows[0]["new"])
        elif id(row) in read:
            out.append(read[id(row)])
        else:
            out.append(_setting(now.get(row["field"])))
    return out


def _scene_says(args: dict, rows: list[dict]) -> str:
    new = {r["field"]: (r["old"], r["new"]) for r in rows if r["role"] == "typed"}
    if "buildings" not in new:
        change = new.get("change", (None, None))[1]
        done = sum(1 for r in rows if r.get("check") and r["old"] != r["new"])  # J1: a kept row is not done
        # No clause after it (UX: the count in brackets): the receipt adds ". Read back …" or ": the project does not show …".
        return f"{change} in the 3D site ({done} change{'' if done == 1 else 's'})"
    before, after = new.get("buildings", (None, None))
    return f"Applies the reviewed 3D site preview: {before} → {after} buildings. The model is unchanged"


register("site_scene_apply", Adapter("settings_edit", _scene_preview, _scene_readback, section_id="project",
                                     binding=_scene_binding, says=_scene_says))
