"""Small references, immutable previews and artifacts over existing app services."""
from __future__ import annotations

import copy
import hashlib
import io
import json
import math
import re
import threading
import uuid
import zipfile
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

import pandas as pd
from fastapi import HTTPException
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictFloat, StrictInt, ValidationError, model_validator
from services.pypsa_service import PyPSAService
from services import assistant_tasks as tasks
from services import workflow_tools as workflow
from services.asset_schema import ranges as asset_ranges

_CHART_LOCK = threading.Lock()
_REVIEWED_PREVIEW: ContextVar[str | None] = ContextVar('reviewed_preview', default=None)


@contextmanager
def confirmed_preview(review_sha256: str):
    """Bind a server-captured review to this invocation, never model arguments."""
    token = _REVIEWED_PREVIEW.set(review_sha256)
    try:
        yield
    finally:
        _REVIEWED_PREVIEW.reset(token)


def _preview_digest(record):
    body = {k: v for k, v in record.items() if k != 'review_sha256'}
    return hashlib.sha256(json.dumps(body, sort_keys=True, allow_nan=False,
                                    separators=(',', ':')).encode()).hexdigest()


def _review_body(diffs, rows):
    return json.dumps([diffs, rows], sort_keys=True, default=str)


def _preview_review(record):
    """Require the complete bounded review; legacy/clipped records fail closed."""
    try:
        rows = record['diff']
        valid = (record.get('version') == 2 and isinstance(rows, list) and isinstance(record.get('rows'), list)
                 and 1 <= len(rows) <= 20 and record['changes_total'] == len(rows)
                 and record['review_sha256'] == _preview_digest(record))
        if not valid:
            raise ValueError('incomplete or changed preview')
        out = {'preview_id': record['preview_id'], 'project_id': record['project_id'],
               'changes_total': len(rows), 'reviewed_changes': copy.deepcopy(rows),
               'review_sha256': record['review_sha256'],
               'note': 'Apply these typed changes to unchanged inputs. Existing time-series overrides remain. Changes are left unsaved.'}
        if len(json.dumps(out, allow_nan=False)) > 3800:
            raise ValueError('oversized review')
        return out
    except (KeyError, TypeError, ValueError, OverflowError):
        workflow._refuse('invalid_preview', 'Preview is changed, incomplete or too large. Create a new preview with at most 20 values; split large changes into smaller reviews.', 409)


def _project():
    from services import chat_tools, project_registry
    ctx = PyPSAService.get_active_context()
    if not ctx.project_uuid:
        workflow._refuse("no_active_project", "Create, save and activate a project first.", 409)
    with chat_tools._acting() as (db, user):
        project = project_registry.resolve_project(db, user, ctx.project_uuid)
        return project, project_registry.project_dir(project), str(user.id)


def _file(file_id):
    from services import upload_service
    project, root, owner = _project()
    meta = upload_service.get_upload_meta(project.name, file_id, project_dir=root)
    path = upload_service.get_upload_path(project.name, file_id, project_dir=root)
    if path.stat().st_size > upload_service.MAX_FILE_BYTES:
        workflow._refuse("file_too_large", "File exceeds the 25 MB inspection/import limit.", 413)
    return project, root, owner, meta, path


def get_file_delivery(file_id: str) -> dict:
    from services import upload_service
    project, _, _, meta, _ = _file(file_id)
    upload_service.refuse_expired_delivery(meta)
    return {"file_id": meta.file_id, "filename": meta.filename, "mime": meta.mime,
            "size": meta.size, "kind": meta.kind, "sha256": meta.sha256,
            "expires_at": upload_service.delivery_expires_at(meta),
            "project_id": str(project.id), "download_url":
            f"/api/projects/{quote(str(project.id), safe='')}/uploads/{meta.file_id}/blob"}


@lru_cache(maxsize=2)
def _search_index(catalogue_json):
    catalogue = json.loads(catalogue_json)
    return [(tool, set(re.findall(r"[a-z0-9]+", tool["name"].lower())),
             set(re.findall(r"[a-z0-9]+", tool["description"].lower()))) for tool in catalogue]


# OJ-45: the owner's core features as families. `needs` says what the project
# must have; `changes` families are refused by a read-only personal rule.
_FAMILIES = (
    {"family": "projects", "example": "Open oj-grid and tell me what's in it.", "needs": None,
     "tools": ("list_projects", "resolve_project_target", "activate_project", "get_project_statistics")},
    {"family": "results", "example": "Show me the load flow results of the latest calculation.", "needs": "run",
     "tools": ("get_results", "get_loadflow_summary", "list_project_runs", "get_run_evidence", "read_result")},
    {"family": "checks", "example": "Do the inputs make sense? Check the network.", "needs": "project",
     "tools": ("validate_network", "diagnose_network", "project_readiness", "get_results"),
     "note": "Input checks plus get_results(result_kind=plausibility): five native screening rules with explicit coverage, not certification."},
    {"family": "edits", "example": "Set the battery's max hours to 6 and both lines to 400 MVA.", "needs": "project",
     "changes": True, "tools": ("update_component", "bulk_update_components", "batch_create_components")},
    {"family": "sensitivities", "example": "Run the gas price at +20% and compare it with the baseline.",
     "needs": "project", "changes": True,
     "tools": ("run_sensitivity_sweep", "create_scenario", "compare_project_runs", "compare_scenarios")},
    {"family": "studies", "example": "Run the simulation and show me what changed.", "needs": "project",
     "changes": True, "tools": ("run_simulation", "run_ac_pf_stage", "run_mc_study", "wait_for_job")},
    {"family": "reports", "example": "Create a report of this study.", "needs": "project", "changes": True,
     "tools": ("generate_report", "list_reports", "export_report_docx")},
)


def _capability_overview() -> dict:
    from harness import restrictions
    from harness.catalogue import TOOLS
    from services import chat_tools, project_acl, project_registry, run_evidence

    session = chat_tools.chat_session()
    hints = getattr(session, "turn_ui_context", None) or {}
    mode = "guided" if isinstance(hints, dict) and hints.get("ui_mode") == "guided" else "expert"
    known = {t["name"] for t in TOOLS}
    ctx = PyPSAService.get_active_context()
    project = rule = role = None
    has_run = False
    if ctx.project_uuid:
        with chat_tools._acting() as (db, user):
            row = project_registry.resolve_project(db, user, ctx.project_uuid)
            rule = restrictions.read(db, user.id, row.id)["mode"]
            role = "manager" if project_acl.can_manage_membership(db, user, row) else "member"
            project = {"id": str(row.id), "name": row.name}
        root, project_id, _owner = run_evidence._authority()
        has_run = any(r["status"] == "completed" for r in run_evidence._all_records(root, project_id))
    families = []
    for spec in _FAMILIES:
        reason = None
        if spec["needs"] and project is None:
            reason = "Open or save a project first."
        elif spec["needs"] == "run" and not has_run:
            reason = "No completed run yet; run a simulation first."
        elif spec.get("changes") and rule == "read_only":
            reason = "Your personal rule for this project is read-only."
        note = spec.get("note")
        if spec.get("changes") and not reason and (mode == "guided" or rule == "confirm_changes"):
            note = "Each change shows a confirmation card before it is applied."
        families.append({"family": spec["family"], "available": reason is None, "reason": reason,
                         "example": spec["example"], "note": note,
                         "tools": [name for name in spec["tools"] if name in known]})
    return {"overview": True, "project": project, "role": role, "mode": mode, "personal_rule": rule,
            "families": families,
            "note": "Discovery grants no permissions; every tool still checks access when used."}


def find_capabilities(goal: str | None = None, limit: int = 3, overview: bool = False) -> dict:
    from harness.catalogue import TOOLS, safety_tier_for
    from harness.toolsets import filter_tools
    from harness.providers.wiring import _tools_payload
    from services import chat_tools
    if overview is True:
        return _capability_overview()
    if not isinstance(goal, str) or not 1 <= len(goal.strip()) <= 1000 or type(limit) is not int or not 1 <= limit <= 8:
        workflow._refuse("invalid_capability_query", "Use a short goal and a limit of 1–8.")
    words = set(re.findall(r"[a-z0-9]+", goal.lower())) - {"the", "a", "to", "and", "my", "of", "for", "with"}
    aliases = {"chart": {"plot", "chart"}, "simulate": {"simulation", "solve"},
               "download": {"export", "delivery"}, "upload": {"import", "upload"},
               "improve": {"refinement", "sensitivity"}, "plan": {"task", "workflow"}}
    for word in list(words):
        words.update(aliases.get(word, ()))
    session = chat_tools.chat_session()
    domain = getattr(session, "toolset", "all")
    eligible = {t["name"] for t in _tools_payload()}
    visible = {t["name"] for t in filter_tools(TOOLS, domain)}
    index = _search_index(json.dumps(TOOLS, sort_keys=True))
    ranked = sorted(index, key=lambda row: (int(row[0]["name"] in goal),
                    5 * len(words & row[1]) + len(words & row[2])), reverse=True)
    items = []
    for tool, names, description in ranked:
        if not words & (names | description) and tool["name"] not in goal:
            continue
        schema = tool["input_schema"]
        items.append({"name": tool["name"], "description": tool["description"][:350],
                      "safety_tier": safety_tier_for(tool["name"]), "required": schema["required"],
                      "inputs": list(schema["properties"]),
                      "eligible_for_project": tool["name"] in eligible,
                      "in_current_toolset": tool["name"] in visible})
        if len(items) == limit:
            break
    out = {"goal": goal, "toolset": domain, "items": items,
           "note": "Discovery grants no permissions. Use the named tool normally; use_toolset('all') restores a hidden domain. Missing prerequisites are described by each tool and project_readiness."}
    while len(json.dumps(out)) > 3800 and len(items) > 1:
        items.pop()
    if session is not None:
        session.discovered_tools = tuple(item["name"] for item in items)
    from services import not_via_chat
    refused = not_via_chat.matches(words, goal=goal)
    if refused:
        out["not_via_chat"], out["not_via_chat_note"] = refused, not_via_chat.NOTE
        while len(json.dumps(out)) > 3800 and out["not_via_chat"]:
            out["not_via_chat"].pop()
        if not out["not_via_chat"]:
            del out["not_via_chat"], out["not_via_chat_note"]
    return out


def inspect_import(file_id: str) -> dict:
    _, _, _, meta, path = _file(file_id)
    suffix = Path(meta.filename).suffix.lower()
    formats = {".nc": "netcdf", ".zip": "csv_bundle", ".xlsx": "excel", ".xls": "excel", ".m": "matpower"}
    base = {**get_file_delivery(file_id), "native_import_format": formats.get(suffix),
            "units": "Not inferred; confirm units and column mappings before importing.",
            "note": "Inspection does not mutate the network. Native imports replace the current network and receive confirmation."}
    if suffix not in (".csv", ".xlsx", ".xls"):
        return {**base, "tabular_inspection": "unsupported", "next_tool": "import_uploaded_network" if suffix in formats else None}
    if suffix == ".csv":
        base["delimiter"] = "comma (not detected)"  # AA-05 S3 (R9): never sniffed
        sheets = {"csv": pd.read_csv(path, nrows=200)}
    else:
        # Bound decompressed office data before pandas parses the workbook.
        if zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as archive:
                if sum(i.file_size for i in archive.infolist()) > 50 * 1024 * 1024:
                    workflow._refuse("import_expansion_too_large", "Workbook expands beyond the 50 MB inspection limit.", 413)
        with pd.ExcelFile(path) as book:
            sheet_names = book.sheet_names
            sheets = {name: pd.read_excel(book, sheet_name=name, nrows=200) for name in sheet_names[:5]}
            base["total_sheets"] = len(sheet_names)
    tables = []
    for name, table in sheets.items():
        columns = []
        for column in table.columns[:20]:
            values = table[column]
            entry = {"name": str(column)[:100], "dtype": str(values.dtype), "missing_in_sample": int(values.isna().sum())}
            if any(token in str(column).lower() for token in ("time", "date", "snapshot")):
                dates = pd.to_datetime(values, errors="coerce", utc=True)
                entry["time_axis"] = {"invalid": int(dates.isna().sum()), "duplicates": int(dates.duplicated().sum()),
                                      "monotonic": bool(dates.is_monotonic_increasing)}
            columns.append(entry)
        tables.append({"sheet": str(name)[:100], "sample_rows": len(table), "row_limit": 200,
                       "sample_may_be_truncated": len(table) == 200, "total_columns": len(table.columns), "columns": columns})
    base["tables"] = tables
    while len(json.dumps(base)) > 3800:
        if len(tables) > 1:
            tables.pop()
        elif tables[0]["columns"]:
            tables[0]["columns"].pop()
        else:
            break
        base["metadata_truncated"] = True
    return base


def import_uploaded_network(file_id: str, format: str) -> dict:
    import base64
    from services import chat_tools
    handlers = {"netcdf": chat_tools.import_network_nc, "csv_bundle": chat_tools.import_csv_bundle,
                "excel": chat_tools.import_excel, "matpower": chat_tools.import_matpower}
    if format not in handlers:
        workflow._refuse("invalid_import_format", "Choose netcdf, csv_bundle, excel or matpower.")
    _, _, _, meta, path = _file(file_id)
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != meta.sha256:
        workflow._refuse("import_file_changed", "Uploaded bytes no longer match the content hash; upload the file again.", 409)
    if format in ("csv_bundle", "excel") and zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as archive:
            if sum(item.file_size for item in archive.infolist()) > 50 * 1024 * 1024:
                workflow._refuse("import_expansion_too_large", "Import expands beyond the 50 MB limit.", 413)
    # Base64 exists only within the server adapter, never in model context.
    result = handlers[format](bytes_b64=base64.b64encode(data).decode(), filename=meta.filename)
    # H10: an imported network is an input assertion until validate_network
    # passes on its current inputs (AA-05 S3).
    # The import unbinds the project; a fresh import_id has no validation yet.
    from services.assurance_artifacts import stamp_import
    with PyPSAService.get_lock():
        stamp_import(PyPSAService.get_active_context().network, meta.file_id, meta.sha256, format)
    summary = result.model_dump() if hasattr(result, "model_dump") else dict(result)
    return {**summary, "import_status": "input_assertion"}


def _changes(changes):
    if not isinstance(changes, list) or not 1 <= len(changes) <= 20:
        workflow._refuse("invalid_changes", "Provide 1–20 typed engineering changes.")
    try:
        parsed = [workflow.SensitivityChange.model_validate(change) for change in changes]
    except ValidationError:
        workflow._refuse("invalid_changes", "Changes require component_class, names, attribute and typed value.")
    seen = set()
    for change in parsed:
        if change.attribute not in workflow._ATTRIBUTES[change.component_class]:
            workflow._refuse("invalid_change_attribute", "This attribute is outside the engineering input allowlist.")
        boolean = change.attribute.endswith("_extendable")
        try:
            finite = math.isfinite(change.value)
        except OverflowError:
            finite = False
        if boolean != isinstance(change.value, bool) or (not boolean and not finite):
            workflow._refuse("invalid_change_value", "Use finite numbers or booleans for extendable flags.")
        for name in change.names:
            key = (change.component_class, name, change.attribute)
            if key in seen:
                workflow._refuse("duplicate_change", "Each component/attribute may be changed only once per preview.")
            seen.add(key)
    return parsed


def _candidate(ctx, changes):
    from services import assumed_rating, chat_tools
    from services.asset_schema.schema import COMPOSITE
    from services.asset_schema.derive import class_label, split_parts
    from services.network_crud import _check_investment_parts, refusal_text, rederive_scaled_parts
    candidate = PyPSAService.build_context()
    candidate.network = workflow._network_copy(ctx.network)
    candidate.user_ts = copy.deepcopy(ctx.user_ts)
    candidate.solver_state["solver_config"] = copy.deepcopy(ctx.solver_state["solver_config"])
    diffs, previous = [], {}
    for change in changes:
        component = candidate.network.components[change.component_class]
        if not set(change.names) <= set(component.static.index):
            workflow._refuse("change_component_missing", "A named component does not exist.")
        for name in change.names:
            before = component.static.at[name, change.attribute]
            before = before.item() if hasattr(before, "item") else before
            before = before if isinstance(before, bool) or math.isfinite(before) else str(before)
            unit = str(component.defaults.at[change.attribute, "unit"])
            diffs.append({"component_class": change.component_class, "name": name, "attribute": change.attribute,
                          "before": before.item() if hasattr(before, "item") else before,
                          "after": change.value, "unit": unit})
        # TCU 11: a cost the parts own would be re-derived away at staging, so the case would solve as the baseline.
        if problem := workflow.cost_the_parts_own_problem(candidate.network, change):
            workflow._refuse("derived_field", problem)
        # GK B (63): the single edit's priced-part check, first, on each row as the change will leave it, so a
        # priced part without a lifetime is refused with the edit's kind before the re-derive below raises.
        if change.component_class in COMPOSITE:
            for name in change.names:
                row, parts = split_parts(change.component_class,
                                         {**component.static.loc[name].to_dict(), change.attribute: change.value})
                try:
                    _check_investment_parts(change.component_class, parts, row=row, name=name)
                except HTTPException as exc:
                    workflow._refuse("invalid_edit_value",
                                     f"{class_label(change.component_class)} '{name}': {refusal_text(exc)}")
        # Expert catalogue 01a-3: the single edit's hard range, before the copy changes (C8, R7).
        asset_ranges.check_column(change.component_class, change.attribute, change.value,
                                  [component.static.at[name, change.attribute] for name in change.names])
        for name in change.names:
            previous.setdefault((change.component_class, name), {}).setdefault(
                change.attribute, component.static.at[name, change.attribute])
        component.static.loc[change.names, change.attribute] = change.value
        for name in change.names:
            stored = component.static.at[name, change.attribute]
            stored = stored.item() if hasattr(stored, 'item') else stored
            if stored != change.value:
                workflow._refuse('invalid_change_value', 'The native input field would round this value; choose an exactly representable value and create a new preview.', 409)
    # A changed rating is stated from here on, not the importer's assumption, as in the single edit.
    for (component_class, name), before in previous.items():
        frame = candidate.network.components[component_class].static
        assumed_rating.mark_entered(candidate.network, component_class, name,
                                    {k: v for k, v in before.items() if frame.at[name, k] != v})
    with workflow._isolated(candidate):
        # A changed scale (a battery's max_hours) moves the cost its parts own: re-derived on the copy at the
        # copy's own rate, as the native edit does (a no-op on a row without priced parts).
        for change in changes:
            if change.component_class in COMPOSITE:
                for name in change.names:
                    rederive_scaled_parts(candidate.network, change.component_class, name)
        validation = chat_tools.validate_network()
    if not validation.get("ok") or validation.get("deferred"):
        workflow._refuse("change_preflight_failed", "The candidate fails network validation; the project was not modified.", 409)
    return candidate, diffs, validation


# LC-16: a preview names any parameter the class schema marks editable, on the
# classes whose static rows the edit card reads back. The sweep and experiment
# allowlist (`workflow._ATTRIBUTES`, `_changes`) stays as it is.
_PREVIEW_ROWS = 20


class _PreviewChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    component_class: Literal["Generator", "Load", "Line", "Link", "StorageUnit", "Store", "Bus", "Transformer"]
    # Looser than the catalogue's maxItems 20, so a long list gets the row cap's "split" refusal.
    names: list[str] = Field(min_length=1, max_length=100)
    attribute: str = Field(min_length=1, max_length=64)
    value: StrictBool | StrictFloat | StrictInt


def _quoted(names, limit=5):
    shown = ", ".join(repr(name[:40] + ("…" if len(name) > 40 else "")) for name in names[:limit])
    return shown + (f" and {len(names) - limit} more" if len(names) > limit else "")


def _parameter_kind(field):
    """'number' or 'boolean' for a field the schema types as one (the app's own
    asset fields carry no native type, only their validation schema)."""
    if not field:
        return None
    schema = field.get("validation_schema") or {}
    types = {s.get("type") for s in schema.get("anyOf", [schema])} - {"null", None}
    native = str(field.get("native_type") or "")
    if types <= {"number", "integer"} and types or native.startswith(("float", "int")):
        return "number"
    if types == {"boolean"} or native.startswith("bool"):
        return "boolean"
    return None


# LC-16 slice B (OJ-22): a change may name a set instead of its members and a
# relative operation instead of a value. `_resolve_changes` turns both into
# ordinary per-name absolute changes, so the record stores resolved values: the
# apply never re-resolves the set, and the input fingerprint refuses it when a
# member was added or removed since the preview.
class _Selector(BaseModel):
    model_config = ConfigDict(extra="forbid")
    carrier: str | None = Field(None, min_length=1, max_length=64)
    bus: str | None = Field(None, min_length=1, max_length=64)
    all: Literal[True] | None = None

    @model_validator(mode="after")
    def _some_key(self):
        if self.carrier is None and self.bus is None and self.all is None:
            raise ValueError("empty selector")
        return self


class _Operation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scale: StrictFloat | StrictInt


class _RelativeChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    component_class: Literal["Generator", "Load", "Line", "Link", "StorageUnit", "Store", "Bus", "Transformer"]
    names: list[str] | None = Field(None, min_length=1, max_length=100)  # as _Change: the row cap says "split"
    select: _Selector | None = None
    attribute: str = Field(min_length=1, max_length=64)
    value: StrictBool | StrictFloat | StrictInt | None = None
    operation: _Operation | None = None

    @model_validator(mode="after")
    def _one_each(self):
        if (self.names is None) == (self.select is None) or (self.value is None) == (self.operation is None):
            raise ValueError("exactly one of names/select and one of value/operation")
        return self


_MAX_SCALE = 1000.0
# Shares of a rating or of energy: a scaled value above 1 is a typo, not a design.
# A Link's efficiencies are conversion factors (a heat pump's COP), so they are left out.
_PER_UNIT = frozenset({"p_max_pu", "p_min_pu", "s_max_pu", "e_max_pu", "e_min_pu", "efficiency",
                       "efficiency_store", "efficiency_dispatch", "standing_loss"})


def _number_words(value):
    return f"{value:.12g}"


def _factor_words(factor):
    percent = float(_number_words((factor - 1) * 100))
    sign = "+" if percent >= 0 else "−"
    return f"× {_number_words(factor)} ({sign}{_number_words(abs(percent))} %)"


def _bus_columns(static):
    return [c for c in static.columns if c == "bus" or (c.startswith("bus") and c[3:].isdigit())]


def _selector_keys(static):
    return [k for k, ok in (("carrier", "carrier" in static.columns),
                            ("bus", bool(_bus_columns(static))), ("all", True)) if ok]


def _select(klass, selector, network):
    """The members a selector names, in index order, and its words."""
    static = network.components[klass].static
    keys = _selector_keys(static)
    wrong = [k for k in ("carrier", "bus", "all") if getattr(selector, k) is not None and k not in keys]
    if wrong:
        workflow._refuse("invalid_change_selector", f"{klass} has no {', '.join(wrong)} to select by; "
                         f"select {klass} by {', '.join(keys)}.")
    mask = pd.Series(True, index=static.index)
    words = [f"all {klass}"]
    ports = _bus_columns(static)
    if selector.carrier is not None:
        mask &= static["carrier"].astype(str) == selector.carrier
        words.append(f"with carrier {selector.carrier}")
    if selector.bus is not None:
        mask &= static[ports].astype(str).eq(selector.bus).any(axis=1)
        words.append(f"at bus {selector.bus}" + (" (any port)" if ports != ["bus"] else ""))
    names = [str(n) for n in static.index[mask.to_numpy()]]
    if not names:
        what = []
        if selector.carrier is not None:
            what.append(f"carriers of {klass} here: {_quoted(sorted(static['carrier'].astype(str).unique()))}")
        if selector.bus is not None:
            what.append(f"buses of {klass} here: {_quoted(sorted({str(b) for c in ports for b in static[c]}))}")
        workflow._refuse("change_selection_empty", f"Nothing was previewed or applied. No {klass} "
                         + " ".join(words[1:]) + (f"; {'; '.join(what)}" if what else f"; this project has no {klass}")
                         + ".")
    return names, " ".join(words) + ", as of this preview"


def _scaled(change, names, static):
    """Per-name absolute changes for `operation.scale`, or a refusal naming every member it cannot compute."""
    from harness import edit_card

    factor = change.operation.scale
    if not (math.isfinite(factor) and 0 < factor <= _MAX_SCALE):
        workflow._refuse("invalid_change_value", f"A scale factor is a finite number above 0 and at most "
                         f"{_MAX_SCALE:g}; to set a value to 0, give the value.")
    field = edit_card._fields(change.component_class).get(change.attribute)
    kind = _parameter_kind(field)
    if kind == "boolean":
        workflow._refuse("invalid_edit_value", f"{change.component_class}.{change.attribute} takes true or false; "
                         "only a number can be scaled.")
    if kind is None or change.attribute not in static.columns:
        workflow._refuse("invalid_change_attribute", f"{change.component_class}.{change.attribute} is not a numeric "
                         "parameter set on these assets. Read get_component_schema.")
    integer = str(field.get("native_type") or "").startswith("int")
    capped = change.attribute in _PER_UNIT and not (change.component_class == "Link"
                                                    and change.attribute.startswith("efficiency"))
    base = {"component_class": change.component_class, "attribute": change.attribute}
    out, unset, rounded, over = [], [], [], []
    for name in names:
        if name not in static.index:
            continue  # `_preview_changes` refuses a missing member by name
        old = static.at[name, change.attribute]
        if old is None or isinstance(old, bool) or not math.isfinite(float(old)):
            unset.append(name)
            continue
        new = float(_number_words(float(old) * factor))  # 80 × 1.2 is 96, not 96.00000000000001
        if integer and new != round(new):
            rounded.append(f"{name} {change.attribute} {_number_words(float(old))} × {_number_words(factor)} "
                           f"= {_number_words(new)}")
        elif capped and abs(new) > 1:
            over.append(f"{name} {_number_words(float(old))} → {_number_words(new)}")
        else:
            out.append({**base, "names": [name], "value": int(new) if integer else new})
    if unset:
        workflow._refuse("invalid_change_value", f"Nothing was previewed or applied. {change.component_class} "
                         f"{_quoted(unset)} has no {change.attribute} to scale; set a value instead.")
    if rounded:
        workflow._refuse("invalid_change_value", f"Nothing was previewed or applied. {'; '.join(rounded[:5])} is "
                         "not a whole number; choose a factor that gives one.")
    if over:
        workflow._refuse("invalid_change_value", f"Nothing was previewed or applied. {change.component_class} "
                         f"{change.attribute} is a per-unit share, at most 1: {'; '.join(over[:5])}.")
    missing = [n for n in names if n not in static.index]
    # A placeholder row for the missing names: `_preview_changes` refuses it, naming them.
    return out + ([{**base, "names": missing, "value": 1.0}] if missing else [])


def _resolve_changes(changes, network):
    """Per-name absolute changes and the card's set lines. The server resolves
    every set and computes every relative value; the model does no arithmetic."""
    if not isinstance(changes, list) or not 1 <= len(changes) <= _PREVIEW_ROWS:
        workflow._refuse("invalid_changes", "Provide 1–20 typed engineering changes.")
    try:
        parsed = [_RelativeChange.model_validate(change) for change in changes]
    except ValidationError:
        workflow._refuse("invalid_changes", "Each change takes component_class (Generator, Load, Line, Link, "
                         "StorageUnit, Store, Bus or Transformer), attribute, exactly one of names or select "
                         "(carrier, bus or all: true), and exactly one of a finite number or boolean value or "
                         "operation {scale: factor}.")
    resolved = []
    for change in parsed:
        names, words = (change.names, None) if change.select is None else _select(
            change.component_class, change.select, network)
        resolved.append((change, names, words))
    total = sum(len(names) for _, names, _ in resolved)
    if total > _PREVIEW_ROWS:
        sizes = "; ".join(f"{words}: {len(names)}" for _, names, words in resolved if words)
        workflow._refuse("invalid_preview", f"One card holds at most {_PREVIEW_ROWS} asset × field rows; this edit "
                         f"resolves to {total}" + (f" ({sizes})" if sizes else "") + "; split it into smaller previews.")
    out, sets = [], []
    for change, names, words in resolved:
        static = network.components[change.component_class].static
        if change.operation is None:
            out.append({"component_class": change.component_class, "names": names, "attribute": change.attribute,
                        "value": change.value})
        else:
            out += _scaled(change, names, static)
        if change.select is None and change.operation is None:
            continue
        present = [n for n in names if n in static.index]
        inactive = [n for n in present if not bool(static.at[n, "active"])] if "active" in static else []
        sets.append({"component_class": change.component_class, "attribute": change.attribute,
                     "selector": change.select.model_dump(exclude_none=True) if change.select else None,
                     "names": list(names), "size": len(names),
                     "inactive": len(inactive),
                     "inactive_names": inactive,
                     "words": words or ", ".join(names),
                     "factor": change.operation.scale if change.operation else None,
                     "factor_words": _factor_words(change.operation.scale) if change.operation else None})
    return out, sets


def _shadowing_series(klass, names, attribute, network, user_ts):
    """Members whose `attribute` time series overrides the static value at solve time."""
    from harness import edit_card

    frame = network.components[klass].dynamic.get(attribute)
    columns = set(map(str, frame.columns)) if frame is not None and not frame.empty else set()
    component_attr = edit_card._component_attr(klass)
    return [n for n in names if n in columns or (component_attr, attribute, n) in (user_ts or {})]


PREVIEW_CLASSES = frozenset(_PreviewChange.model_fields["component_class"].annotation.__args__)


def preview_kind(component_class, attribute):
    """'number' or 'boolean' when `preview_project_changes` takes this field of
    this class, else None: the one eligibility test, which chat routing
    (`harness/edit_routing.py`) reuses."""
    from harness import edit_card

    if component_class not in PREVIEW_CLASSES:
        return None
    return _parameter_kind(edit_card._fields(component_class).get(attribute))


def _preview_changes(changes, network, user_ts=None):
    """Parse and check a preview before any sandbox work: every member exists,
    every field is an editable number or flag, at most 20 entity × field rows."""
    import difflib
    from harness import edit_card

    if not isinstance(changes, list) or not 1 <= len(changes) <= _PREVIEW_ROWS:
        workflow._refuse("invalid_changes", "Provide 1–20 typed engineering changes.")
    try:
        parsed = [_PreviewChange.model_validate(change) for change in changes]
    except ValidationError:
        workflow._refuse("invalid_changes", "Changes require component_class (Generator, Load, Line, Link, StorageUnit, "
                         "Store, Bus or Transformer), names, attribute and a finite number or boolean value.")
    if any(isinstance(c.value, float) and not math.isfinite(c.value) for c in parsed):
        workflow._refuse("invalid_changes", "Use finite numbers.")
    if sum(len(c.names) for c in parsed) > _PREVIEW_ROWS:
        workflow._refuse("invalid_preview", f"One card holds at most {_PREVIEW_ROWS} asset × field rows; "
                         "split the edit into smaller previews.")
    missing = {}
    for change in parsed:
        index = network.components[change.component_class].static.index
        missing.setdefault(change.component_class, []).extend(
            n for n in change.names if n not in index and n not in missing.get(change.component_class, []))
    missing = {klass: names for klass, names in missing.items() if names}
    if missing:
        words = []
        for klass, names in missing.items():
            existing = [str(n) for n in network.components[klass].static.index]
            near = []
            for name in names:
                near += [n for n in difflib.get_close_matches(name, existing, n=5, cutoff=0.4) if n not in near]
            near += [n for n in existing if n not in near]
            words.append(f"{klass} {_quoted(names)} not found" + (
                f"; existing {klass} names include {_quoted(near)}" if near else f"; this project has no {klass}"))
        workflow._refuse("change_component_missing", "Nothing was previewed or applied. " + ". ".join(words) + ".")
    seen = set()
    for change in parsed:
        field = edit_card._fields(change.component_class).get(change.attribute)
        kind = preview_kind(change.component_class, change.attribute)
        if kind is None:
            workflow._refuse("invalid_change_attribute", f"{change.component_class}.{change.attribute} is not a numeric "
                             "or true/false parameter of that class. Read get_component_schema.")
        if (kind == "boolean") != isinstance(change.value, bool):
            workflow._refuse("invalid_edit_value", f"{change.component_class}.{change.attribute} takes "
                             + ("true or false." if kind == "boolean" else "a number."))
        if isinstance(change.value, int) and not isinstance(change.value, bool):
            try:
                exact = float(change.value) == change.value
            except OverflowError:
                exact = False
            if not exact:
                workflow._refuse("invalid_change_value", "The native input field would round this value; choose an "
                                 "exactly representable value and create a new preview.")
        for name in change.names:
            edit_card._check_value(change.component_class, change.attribute, change.value, field)
            edit_card._check_rating(name, change.attribute, change.value, field)
            key = (change.component_class, name, change.attribute)
            if key in seen:
                workflow._refuse("duplicate_change", "Each component/attribute may be changed only once per preview.")
            seen.add(key)
        shadowed = _shadowing_series(change.component_class, change.names, change.attribute, network, user_ts)
        if shadowed:
            workflow._refuse("change_series_shadowed", f"Nothing was previewed or applied. {change.component_class} "
                             f"{_quoted(shadowed)} has a {change.attribute} time series, which overrides the static "
                             "value at solve time; change the time series instead.")
    return parsed


def _preview_candidate(ctx, parsed):
    """The candidate network, its typed diff and the edit card's rows. Each
    class runs through the native bulk handler on an isolated copy, so derived
    columns recompute and show as derived rows."""
    from services import change_log_service, chat_tools, network_crud
    from services.asset_schema.derive import class_label
    from harness import edit_card

    targets = {}
    for change in parsed:
        for name in change.names:
            targets.setdefault(change.component_class, {}).setdefault(name, {})[change.attribute] = change.value
    # The bulk handler runs the single edit's priced-part check too (TCU 08);
    # this one runs first, so a part priced without a lifetime is refused with a
    # typed kind (invalid_edit_value) before any sandbox work.
    for klass, rows in targets.items():
        attr = edit_card._component_attr(klass)
        for name, attrs in rows.items():
            kwargs, submitted = network_crud.split_parts(klass, dict(attrs))
            merged, current = network_crud.split_parts(
                klass, network_crud._merge_partial_update(ctx.network, attr, name, kwargs))
            try:
                network_crud._check_investment_parts(klass, {**current, **submitted}, row=merged, name=name)
            except HTTPException as exc:
                workflow._refuse("invalid_edit_value", f"{class_label(klass)} '{name}': {network_crud.refusal_text(exc)}")

    def run(klass):
        groups = {}
        for name, attrs in targets[klass].items():
            groups.setdefault(json.dumps(attrs, sort_keys=True), (attrs, []))[1].append(name)

        def apply():
            # The schema typed every field, so an absent number column is one
            # the asset never set (an import without investment parts), not a
            # typo: create it on the copy, as a single edit does.
            df = getattr(PyPSAService.get_network(), edit_card._component_attr(klass))
            fields = edit_card._fields(klass)
            for attrs, _ in groups.values():
                for column in attrs:
                    if column not in df.columns and _parameter_kind(fields.get(column)) == "number":
                        df[column] = float("nan")
            try:
                return [chat_tools.bulk_update_components(klass, names, attrs) for attrs, names in groups.values()]
            except HTTPException as exc:
                if isinstance(exc.detail, dict) and exc.detail.get("error_kind") == "link_efficiency_invalid":
                    workflow._refuse("change_preflight_failed", exc.detail["message"], 409)
                raise
        return apply

    rows = []
    for klass in targets:
        rows += edit_card._sandbox_rows(klass, list(targets[klass].items()), run(klass))
    candidate = PyPSAService.build_context()
    candidate.network = workflow._network_copy(ctx.network)
    candidate.user_ts = copy.deepcopy(ctx.user_ts)
    candidate.solver_state["solver_config"] = copy.deepcopy(ctx.solver_state["solver_config"])
    with workflow._isolated(candidate), change_log_service.suppressed():
        for klass in targets:
            run(klass)()
        validation = chat_tools.validate_network()
    if not validation.get("ok") or validation.get("deferred"):
        workflow._refuse("change_preflight_failed", "The candidate fails network validation; the project was not modified.", 409)

    def diff(r):
        # The card's display unit and its words for an absent value ("not set", never "nan").
        shown = r.get("display")
        before, after, unit = (shown["old"], shown["new"], shown["unit"]) if shown else (r["old"], r["new"], r["unit"])
        return {"component_class": r["component_class"], "name": r["name"], "attribute": r["field"],
                "label": r.get("label", r["field"]), "before": "not set" if before is None else before,
                "after": after, "unit": unit}

    diffs = [diff(r) for r in rows if r["role"] == "typed"]
    return candidate, diffs, rows, validation


def _idle(ctx, project):
    from services.study_state import refuse_edit_during_live_study
    refuse_edit_during_live_study()
    if ctx.solver_state.get("status") == "running" or workflow._active_job(project):
        workflow._refuse("project_busy", "Wait for the current solve before previewing or applying changes.", 409)


def _preview_fingerprint(ctx):
    """Input fingerprint as the apply will see it.

    The undo snapshot taken before an apply copies profiles held only in the
    network's _t tables into the user time series; take the fingerprint over
    that copy so a preview on such a project is not stale at its own apply.
    """
    from types import SimpleNamespace
    from services.user_timeseries import _backup_network_ts_to_user_ts
    store = dict(ctx.user_ts)
    _backup_network_ts_to_user_ts(ctx.network, store)
    return workflow._network_input_fingerprint(
        SimpleNamespace(network=ctx.network, solver_state=ctx.solver_state, user_ts=store))


def preview_project_changes(changes: list[dict]) -> dict:
    project, root, owner = _project()
    with PyPSAService.get_lock():
        ctx = PyPSAService.get_active_context()
        _idle(ctx, project)
        absolute, sets = _resolve_changes(changes, ctx.network)
        parsed = _preview_changes(absolute, ctx.network, ctx.user_ts)
        fingerprint = _preview_fingerprint(ctx)
        _, diffs, rows, validation = _preview_candidate(ctx, parsed)
        preview_id = str(uuid.uuid4())
        record = {"version": 2, "preview_id": preview_id, "project_id": str(project.id), "owner_id": owner,
                  "fingerprint": fingerprint, "changes": [c.model_dump() for c in parsed],
                  "diff": diffs, "changes_total": len(diffs), "rows": rows, "applied": False}
        if sets:
            record["sets"] = sets
        record['review_sha256'] = _preview_digest(record)
        _preview_review(record)
        tasks._save(root / "assistant_previews" / (preview_id + ".json"), record)
    out = {"preview_id": preview_id, "project_id": str(project.id), "fingerprint": fingerprint,
           "valid": True, "changes_total": len(diffs), "diff": diffs[:20],
           **({"sets": sets} if sets else {}),
           "derived_rows": sum(1 for r in rows if r["role"] in ("derived", "follows", "at_solve")),
           "warning_count": validation.get("warnings", 0),
           "validation_issues": validation.get("issues", [])[:3],
           "note": "No network changes applied, and this call shows the user no confirmation card. Static parameters can be overridden by existing time series. apply_project_changes requires confirmation and unchanged inputs.",
           "next": "If the user asked for this change, call apply_project_changes with this preview_id now, in this turn: that call shows the one confirmation card. Do not ask the user to confirm before you have called it."}
    while len(json.dumps(out, default=str)) > 3800 and out["diff"]:
        out["diff"].pop()
    out["diff_truncated"] = len(out["diff"]) < len(diffs)
    return out


def apply_project_changes(preview_id: str) -> dict:
    from services import dirty_state
    project, root, owner = _project()
    try:
        preview_id = str(uuid.UUID(preview_id))
    except (ValueError, TypeError, AttributeError):
        workflow._refuse("preview_not_found", "Preview not found.", 404)
    path = root / "assistant_previews" / (preview_id + ".json")
    with PyPSAService.get_lock():
        record = workflow._read_json(path)
        if record.get("owner_id") != owner or record.get("project_id") != str(project.id):
            workflow._refuse("preview_not_found", "Preview not found.", 404)
        _preview_review(record)
        expected = _REVIEWED_PREVIEW.get()
        if expected is not None and expected != record['review_sha256']:
            workflow._refuse('invalid_preview', 'The reviewed preview changed; create and review a new preview.', 409)
        ctx = PyPSAService.get_active_context()
        _idle(ctx, project)
        if record.get("applied"):
            return {"preview_id": preview_id, "project_id": str(project.id), "applied": True, "reused": True}
        if _preview_fingerprint(ctx) != record["fingerprint"]:
            workflow._refuse("preview_stale", "Project inputs changed; create and review a new preview.", 409)
        candidate, diffs, rows, _ = _preview_candidate(ctx, _preview_changes(record["changes"], ctx.network, ctx.user_ts))
        if _review_body(diffs, rows) != _review_body(record['diff'], record['rows']):
            workflow._refuse('invalid_preview', 'The stored changes do not match the exact review; create a new preview.', 409)
        # Persist uncertainty BEFORE effects, so an interrupted apply cannot replay.
        if record.get("applying"):
            workflow._refuse("preview_apply_uncertain", "Previous application was interrupted; inspect inputs and create a new preview.", 409)
        record["applying"] = True
        record['review_sha256'] = _preview_digest(record)
        tasks._save(path, record)
        PyPSAService.set_network(candidate.network)
        # The copy still carries the previous solve. Topology is unchanged, so
        # dispatch_status would keep calling those tables fresh. Drop them and
        # the completed status, the same way a network edit does.
        active = PyPSAService.get_active_context()
        from services.dispatch_status import clear_dispatch
        clear_dispatch(active.network)
        active.network._objective = None
        active.network._objective_constant = None
        with PyPSAService.get_solver_state_lock():
            active.solver_state.update(
                status="idle", condition=None, objective=None, solve_time=None,
            )
        dirty_state.mark_dirty()
        from services import change_log_service
        change_log_service.log("update", "Network", preview_id, f"Applied reviewed preview: {len(diffs)} engineering values")
        record["applied"] = True
        record['review_sha256'] = _preview_digest(record)
        tasks._save(path, record)
        return {"preview_id": preview_id, "project_id": str(project.id), "applied": True, "reused": False,
                "changed_values": len(diffs), "saved": False, "next_tools": ["validate_network", "run_simulation", "save_project"]}


def create_chart(component: str, attribute: str, names: list[str], source: str = "input") -> dict:
    from services import chat_tools
    from services.assurance_artifacts import canonical_sha256, quarantined, solve_stamp
    project, chart_root, _ = _project()
    if component not in ("Generator", "Load", "Line", "Link", "StorageUnit", "Store", "Bus", "Transformer") or source not in ("input", "result") or not isinstance(names, list) or not 1 <= len(names) <= 8 or any(not isinstance(n, str) or not n for n in names) or len(set(names)) != len(names):
        workflow._refuse("invalid_chart", "Choose a component, input/result source, and 1–8 unique asset names.")
    with PyPSAService.get_lock():
        ctx = PyPSAService.get_active_context()
        comp = ctx.network.components[component]
        defaults = comp.defaults
        if attribute not in defaults.index or source.title() not in str(defaults.at[attribute, "status"]):
            # Metadata calls solved attributes 'Output', not 'Result'.
            if source != "result" or attribute not in defaults.index or "Output" not in str(defaults.at[attribute, "status"]):
                workflow._refuse("invalid_chart_attribute", "Attribute does not match the chosen input/result source.")
        freshness = chat_tools.dispatch_status()
        solved = ctx.network.meta.get("assistant_solve_input_fingerprint")
        fingerprint = workflow.matching_input_fingerprint(ctx, solved)
        matching_inputs = bool(workflow.solve_is_current(ctx))
        if source == "result" and (ctx.solver_state.get("status") == "running" or freshness["state"] != "fresh" or not matching_inputs):
            if solved and ctx.solver_state.get("status") != "running" and workflow.only_rules_changed(ctx):
                workflow._refuse("chart_results_unavailable", "The app now solves this project more accurately, so the "
                                 "stored results are out of date although no input changed. Solve the project again "
                                 "before charting results.", 409)
            workflow._refuse("chart_results_unavailable", "Results do not have a matching input fingerprint. Solve the current inputs before charting results.", 409)
        dynamic = comp.dynamic.get(attribute)
        series = set(names) & set(dynamic.columns) if dynamic is not None and not dynamic.empty else set()
        if series and series != set(names):
            # A4.3: a static value under a series is not what the solve uses;
            # never draw it beside the series, and never draw a series as static.
            static_names = ", ".join(n for n in names if n not in series)[:200]
            workflow._refuse("chart_data_partial", "Some selected assets have a time series for this attribute and "
                             f"others do not ({static_names}); chart them separately.", 409)
        if series:
            table = dynamic[names].copy()
        elif source == "input" and attribute in comp.static.columns and set(names) <= set(comp.static.index):
            table = comp.static.loc[names, [attribute]].copy()
        else:
            workflow._refuse("chart_data_missing", "No series exists for these assets/attribute.", 409)
        if len(table) > 5000:
            workflow._refuse("chart_too_many_rows", "Choose a shorter time series (maximum 5000 rows).")
        table = table.apply(pd.to_numeric, errors="coerce")
        import numpy as np
        if table.empty:
            workflow._refuse("chart_invalid_data", "Chart data must contain finite numeric values.")
        finite = np.isfinite(table.to_numpy())
        if not finite.all():
            row, col = (int(i[0]) for i in np.nonzero(~finite))
            where = f"{table.columns[col]} at {table.index[row]}"[:160]
            workflow._refuse("chart_invalid_data", f"Chart data must contain finite numeric values; first missing or infinite value: {where}.")
        unit = str(defaults.at[attribute, "unit"])
        dataset = {"index": [list(map(str, i)) if isinstance(i, tuple) else str(i) for i in table.index],
                   "columns": list(map(str, table.columns)), "values": table.to_numpy().tolist(),
                   "units": {str(column): unit for column in table.columns}}
        bar = len(table) == len(names) and list(table.columns) == [attribute]
        render_spec = {"kind": "bar" if bar else "line", "title": f"{component}: {attribute}",
                       "x_label": "Asset" if bar else "Snapshot index", "y_label": unit,
                       "series": dataset["columns"], "x_values": dataset["index"] if bar else list(range(len(table))),
                       "size_inches": [8, 4], "dpi": 120}
    with _CHART_LOCK:
        from matplotlib.figure import Figure
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        figure = Figure(figsize=(8, 4), dpi=120)
        FigureCanvasAgg(figure)
        axis = figure.subplots()
        if bar:
            axis.bar(list(map(str, table.index)), table[attribute].values)
        else:
            for name in table.columns:
                axis.plot(range(len(table)), table[name].values, label=str(name))
            axis.legend()
        axis.set_xlabel(render_spec["x_label"])
        axis.set_title(render_spec["title"])
        axis.set_ylabel(render_spec["y_label"])
        figure.tight_layout()
        buffer = io.BytesIO()
        figure.savefig(buffer, format="png")
    if str(PyPSAService.get_active_context().project_uuid) != str(project.id):
        workflow._refuse("project_changed", "Active project changed while rendering the chart; retry in the intended project.", 409)
    data = buffer.getvalue()
    byte_hash = hashlib.sha256(data).hexdigest()
    # H8a: an identical redraw of a quarantined chart has the same content-hash
    # file_id; refuse before any blob, meta or sidecar is written. A marker that
    # lands after this check is caught by verify_chart before any download or
    # delivery, so no second lock is taken here.
    if quarantined(chart_root, byte_hash[:16]):
        workflow._refuse(
            "artifact_quarantined",
            "This exact chart failed an integrity check earlier and is quarantined; it cannot be "
            "published again. Tell the user it is unavailable and do not retry this call.", 409)
    manifest = {"schema_version": 1, "project_id": str(project.id),
                "source_kind": "configured_input" if source == "input" else "captured_result",
                "dataset": dataset, "render_spec": render_spec,
                "dataset_sha256": canonical_sha256(dataset), "render_spec_sha256": canonical_sha256(render_spec),
                "artifact_sha256": byte_hash, "scope": "current",
                "solve_stamp": solve_stamp(ctx.network) if source == "result" else None,
                "validity": {"coverage": "captured_rows", "input_fingerprint": fingerprint,
                             "limitations": ["Data/render/byte integrity; this does not certify engineering validity."]}}
    if "assistant_import" in ctx.network.meta:
        # H10/R4: only with an import stamp, so other manifests stay as on master.
        from services.assurance_artifacts import import_status
        manifest["validity"]["import_status"] = import_status(ctx)
    provenance = {"component": component, "attribute": attribute, "names": names, "source": source,
                  "rows": len(table), "unit": unit, "input_fingerprint": fingerprint,
                  "dispatch": freshness, "first_index": str(table.index[0]), "last_index": str(table.index[-1])}
    provenance["manifest"] = manifest
    # Sidecar lives with the content-addressed artifact, outside the model prompt.
    # Commit before blob_ready becomes visible; a missing sidecar fails closed.
    with PyPSAService.get_lock():
        current = PyPSAService.get_active_context()
        if current is not ctx or workflow.matching_input_fingerprint(current, fingerprint) != fingerprint:
            workflow._refuse("chart_source_changed", "Chart inputs changed while rendering; retry.", 409)
        current_comp = current.network.components[component]
        current_dynamic = current_comp.dynamic.get(attribute)
        if series:
            unchanged = current_dynamic is not None and current_dynamic[names].equals(table)
        else:
            unchanged = current_comp.static.loc[names, [attribute]].equals(table)
        if not unchanged or str(current_comp.defaults.at[attribute, "unit"]) != unit:
            workflow._refuse("chart_source_changed", "Chart data changed while rendering; retry.", 409)
        _project()  # Fresh owner/project authorization before publishing bytes.
        # GK B T1: checks first, sidecar and seal under one lock, first seal wins.
        artifact, provenance = chat_tools._publish_sealed_export(
            chart_root, provenance, data, f"{component}_{attribute}.png", "image/png")
    # The manifest goes to the model once; the sidecar keeps the full provenance
    # (it would otherwise be sent twice and spill the chat result cap).
    summary = {key: value for key, value in provenance.items() if key != "manifest"}
    return {**artifact, "provenance": summary, "manifest": provenance["manifest"]}


def _one_run(runs):
    """S2 (H8, J5): the charts of one delivery describe one solve or one input state.

    Every scoped chart shares one input fingerprint and every result chart one
    solve stamp. A legacy chart (no scope keys) names no run, so it shares a
    delivery only with other legacy charts."""
    def mixed(pairs):
        seen = {}
        for file_id, value in pairs:
            seen.setdefault(value, file_id)
        if len(seen) > 1:
            first, second = list(seen.values())[:2]
            workflow._refuse("delivery_mixed_runs", f"Charts {first} and {second} come from different solves "
                             "or input states; deliver them separately.", 409)

    mixed((file_id, "solve_stamp" in manifest) for file_id, manifest in runs)
    scoped = [(file_id, manifest) for file_id, manifest in runs if "solve_stamp" in manifest]
    mixed((file_id, manifest["validity"]["input_fingerprint"]) for file_id, manifest in scoped)
    mixed((file_id, json.dumps(manifest["solve_stamp"], sort_keys=True))
          for file_id, manifest in scoped if manifest["solve_stamp"] is not None)


def build_delivery(file_ids: list[str], filename: str = "delivery.zip") -> dict:
    from services import chat_tools, upload_service
    if not isinstance(file_ids, list) or not 1 <= len(file_ids) <= 20 or any(not isinstance(f, str) for f in file_ids) or len(set(file_ids)) != len(file_ids):
        workflow._refuse("invalid_delivery", "Select 1–20 unique file IDs.")
    if not isinstance(filename, str) or not filename.lower().endswith(".zip") or len(filename) > 100:
        workflow._refuse("invalid_delivery", "Provide a short .zip filename.")
    project, root, _ = _project()
    files, total = [], 0
    for file_id in file_ids:
        _, _, _, meta, path = _file(file_id)
        upload_service.refuse_expired_delivery(meta)
        total += path.stat().st_size
        if total > upload_service.MAX_FILE_BYTES - 100000:
            workflow._refuse("delivery_too_large", "Delivery contents exceed the 25 MB limit.", 413)
        files.append((meta, path))
    manifest = {"version": 1, "project_id": str(project.id), "files": []}
    runs = []
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for meta, path in files:
            # Content ID prefix avoids basename collisions; no model-controlled paths.
            safe = re.sub(r"[^A-Za-z0-9_.-]", "_", Path(meta.filename).name)[:100] or "file"
            entry = f"{meta.file_id}_{safe}"
            data = path.read_bytes()
            if hashlib.sha256(data).hexdigest() != meta.sha256:
                if meta.assurance_sha256 is not None:
                    from services.assurance_artifacts import quarantine
                    quarantine(root, meta.file_id, "bytes")
                workflow._refuse("delivery_file_changed", "An artifact changed; regenerate it before delivery.", 409)
            archive.writestr(entry, data)
            item = {"file_id": meta.file_id, "archive_path": entry, "filename": meta.filename,
                    "sha256": meta.sha256, "size": len(data), "mime": meta.mime}
            sidecar = root / "assistant_artifacts" / (meta.file_id + ".json")
            from services.assurance_artifacts import verify_chart
            checked = verify_chart(root, meta, data, str(project.id), provenance="both")
            if checked is not None:
                record, view = checked
                item["assurance"] = record["manifest"]
                item["provenance"] = record
                for key in ("scope_status", "evidence_status", "evidence_note", "source_status", "source_note"):
                    if key in view:
                        item[key] = view[key]
                # Verified table (R7) and report (S4b X5) sidecars; neither joins _one_run.
                if view.get("source_kind") in ("table_export", "report_export"):
                    item["dataset_sha256"] = view["dataset_sha256"]
                    item["render_spec_sha256"] = view["render_spec_sha256"]
                if "scope_status" in view:
                    runs.append((meta.file_id, record["manifest"]))
            elif sidecar.is_file():
                item["provenance"] = workflow._read_json(sidecar)
                item["provenance_status"] = "unvalidated"
            manifest["files"].append(item)
        archive.writestr("manifest.json", json.dumps(manifest, indent=2))
    _one_run(runs)
    if buffer.tell() > upload_service.MAX_FILE_BYTES:
        workflow._refuse("delivery_too_large", "Compressed delivery exceeds 25 MB.", 413)
    if str(PyPSAService.get_active_context().project_uuid) != str(project.id):
        workflow._refuse("project_changed", "Active project changed while building delivery; retry in the intended project.", 409)
    return {**chat_tools._save_agent_export(buffer.getvalue(), filename, "application/zip"),
            "files_total": len(files), "manifest": "manifest.json"}


def preview_confirmation(preview_id):
    """Human-readable immutable diff; not additional handler arguments."""
    project, root, owner = _project()
    try:
        preview_id = str(uuid.UUID(preview_id))
    except (ValueError, TypeError, AttributeError):
        workflow._refuse("preview_not_found", "Preview not found.", 404)
    with PyPSAService.get_lock():
        record = workflow._read_json(root / "assistant_previews" / (preview_id + ".json"))
        if record.get("owner_id") != owner or record.get("project_id") != str(project.id):
            workflow._refuse("preview_not_found", "Preview not found.", 404)
        out = _preview_review(record)
        if record.get('applied') or record.get('applying'):
            workflow._refuse('invalid_preview', 'Preview was already applied or interrupted; inspect inputs and create a new preview.', 409)
        ctx = PyPSAService.get_active_context()
        if _preview_fingerprint(ctx) != record['fingerprint']:
            workflow._refuse('preview_stale', 'Project inputs changed; create and review a new preview.', 409)
        _, diffs, rows, _ = _preview_candidate(ctx, _preview_changes(record['changes'], ctx.network))
        if _review_body(diffs, rows) != _review_body(record['diff'], record['rows']):
            workflow._refuse('invalid_preview', 'The stored changes do not match the exact review; create a new preview.', 409)
        return out


def preview_card(preview_id):
    """The edit card's rows for `apply_project_changes` and the review they
    bind: the stored, rechecked preview, never model arguments."""
    out = preview_confirmation(preview_id)
    _, root, _ = _project()
    record = workflow._read_json(root / "assistant_previews" / (out['preview_id'] + ".json"))
    if record.get('review_sha256') != out['review_sha256']:
        workflow._refuse('invalid_preview', 'The reviewed preview changed; create and review a new preview.', 409)
    return (copy.deepcopy(record['rows']), {'preview_id': out['preview_id'], 'review_sha256': out['review_sha256']},
            copy.deepcopy(record.get('sets') or []))
