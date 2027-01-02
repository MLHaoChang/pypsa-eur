"""
Generic network CRUD factory.

Lifted out of ``routers/network.py``. The ~80 thin FastAPI CRUD routes stay on
the router and call these helpers. ``routers.network`` re-exports the public
names so ``chat_tools``, ``project_network``, and tests keep importing from the
router. Never imports ``routers.*``.
"""
from __future__ import annotations

import math
import pathlib
import re
from functools import lru_cache
from typing import Any

import pandas as pd
from fastapi import HTTPException

from services import attribute_catalog, change_log_service, fuel_curve, vintage_service
from services.adequacy.occurrence import BLANK_SPELLINGS as _BLANK_SPELLINGS
from services.asset_schema.derive import (
    apply_parts,
    class_label,
    derive_composite,
    effective_discount_rate,
    has_parts,
    number,
    owned_columns,
    part_scales,
    split_parts,
)
from services.asset_schema.schema import CLASS_ATTR, COMPOSITE, composite_parts
from services.asset_schema import fields as asset_fields
from services.asset_schema import provenance as asset_provenance
from services.asset_schema import ranges as asset_ranges
from services import component_identity, template_display_names
from services.carrier_catalog import ensure_carrier
from services.component_names import require_valid_name
from services.pypsa_service import PyPSAService
from services.serialization import df_to_json
from services.solver.periodized_costs import Rates, basis_in_force, discount_rate_problem
from services.study_state import refuse_edit_during_live_study
from services.user_timeseries import (
    _user_ts_delete_asset,
    _user_ts_rename_asset,
)

# ── Generic CRUD factory ────────────────────────────────────────────────────

def _serialize_component(
    n: Any, attr: str, transient: set[str]
) -> list[dict]:
    """
    Serialise a PyPSA component DataFrame for the frontend, hiding the
    solver-only transient rows named in `transient` (vintage clones, VOLL
    slacks) so the user never sees them in the asset tables.

    Network-agnostic core shared by the active-network shim (`_get_component`,
    which passes the active/solving ctx's transient set) and the B6
    path-scoped route (which passes the INJECTED ctx's set, so a resident
    project's solver internals are hidden per-project). The caller owns
    resolving `transient` from the right context — this fn only filters.
    """
    df = getattr(n, attr)
    if not df.empty and transient:
        # Drop rows whose index name is in the transient set. Use
        # difference() rather than `~isin(...)` for stability when
        # the DataFrame has a small number of transients and a
        # large number of real rows.
        keep_idx = df.index.difference(pd.Index(list(transient)))
        df = df.loc[keep_idx]
    rows = df_to_json(df)
    # An unset outage basis is `null` on the wire whichever way the frame
    # spells it — NaN before a save, "" after a netCDF round trip of a mixed
    # column (whole-branch review, M13) — so a row read here can be sent
    # back unchanged.
    for col in ("outage_rate_basis", "outage_range"):
        if col not in df.columns:
            continue
        for row in rows:
            v = row.get(col)
            if isinstance(v, str) and v.strip() in _BLANK_SPELLINGS:
                row[col] = None
    if attr == "loads":
        _add_load_peak(n, rows)
    return rows


def _add_load_peak(n: Any, rows: list[dict]) -> None:
    """
    Additive ``p_set_peak`` on Load rows (P22.9 bug 4): the value of
    ``loads_t.p_set[name]`` with the largest MAGNITUDE when the load has a
    time series, else the static ``p_set``, else ``None``. The sign is kept
    (a generation-like load's peak is its most negative value — plain ``max``
    would report its smallest injection, and the panel sums magnitudes). A load whose demand lives only in the series has
    a static ``p_set`` of 0, so a panel summing the static column showed a
    loaded bus as "0 MW". Computed here so the shim and the path-scoped route
    serve the same number.
    """
    try:
        ts = n.loads_t.p_set
    except AttributeError:
        ts = pd.DataFrame()
    for row in rows:
        name = row.get("name")
        peak = None
        if name in ts.columns:
            series = ts[name].dropna()
            if not series.empty:
                peak = float(series.iloc[series.abs().to_numpy().argmax()])
        if peak is None:
            v = row.get("p_set")
            if isinstance(v, (int, float)) and math.isfinite(v):
                peak = float(v)
        row["p_set_peak"] = peak


def _get_component(component_class: str, attr: str) -> list[dict]:
    """
    Serialise the ACTIVE network's component DataFrame for the frontend,
    filtering out solver-only transient rows (vintage clones, VOLL slacks)
    so the user never sees them in the asset tables.

    Reads never acquire the PyPSA lock (per the project's read-never-locks
    policy), so during a solve the worker thread has already populated
    `n.generators` with `__voll_<bus>` rows (convention:
    services/adequacy/slack.py) and `n.links` with
    `parent@<year>` vintages. Without this filter those leak into every
    /api/network/{component} response and confuse the user — they appear
    as "extra" assets that vanish once the LP completes.

    The transient registry on `PyPSAService` is the source of truth:
    apply_vintage_bounds + the VOLL slack code mark each added row, and
    the restore() callbacks unmark on removal. We short-circuit on the
    common case (empty registry) so the healthy path costs one dict
    lookup. The actual serialise + filter is delegated to
    `_serialize_component` so the B6 path-scoped route can reuse it against
    a non-active context's network + transient set.
    """
    n = PyPSAService.get_network()
    transient: set[str] = set()
    if PyPSAService.has_any_transient_rows():
        transient = PyPSAService.get_transient_rows(component_class)
    return _serialize_component(n, attr, transient)


def _meta_payload(n: Any, loaded_project: str | None, project_dir: str | pathlib.Path | None = None) -> dict:
    """
    The /network/meta response shape for a given network + its on-disk
    binding. `name` is the (mutable) display title; `loaded_project` is the
    authoritative on-disk binding the save path enforces — None when the
    network is unbound (fresh / never loaded). Clients comparing identity
    should use `loaded_project`, not `name`.

    Shared by the active-network shim (`GET /api/network/meta`) and the B6
    path-scoped `GET /api/projects/{id}/network/meta`, so the two payloads
    can't drift.

    `display_names` is `{class: {id: name}}` from the template the project
    at `project_dir` was made from (`services.template_display_names`);
    `{}` when there is none. Each caller passes its own context's directory.
    """
    return {
        "name": n.name,
        "loaded_project": loaded_project,
        "snapshot_count": len(n.snapshots),
        "bus_count": len(n.buses),
        "display_names": template_display_names.names_for_network(n, project_dir),
    }
# PyPSA's multi-port Link columns: `bus2`, `bus3`, … and the matching
# `efficiency2`, `efficiency3`, …. Mirrors `pypsa.constants.RE_PORTS_GE_2`
# (`^bus((?:[2-9]|[1-9]\d+))$`) with the efficiency family added — these are
# the only per-port Input attributes PyPSA honours (`optimize.py` reads
# `bus{i}` and `efficiency{i}`; `p{i}` is an Output it writes). Spelled as a
# regex, not a list, so a fourth port is admitted without a code change.
_LINK_PORT_RE = re.compile(r"^(bus|efficiency)((?:[2-9]|[1-9]\d+))$")


def _link_port_extras(kwargs: dict) -> dict:
    """
    The multi-port keys of a Link body that name a SET port (A1).

    PyPSA does not list `bus2` / `efficiency2` in the Link catalog — the
    columns appear on first use — so on a network with no multi-port Link yet
    the catalog + existing-column test below drops them, and a CHP created
    from the palette silently loses its heat port. This arm admits them.

    A port counts as set when its `bus{i}` is not empty ("" or None); its
    `efficiency{i}` rides along. `LinkCreate` declares `bus3` / `bus4` /
    `efficiency3` with "" / 1.0 defaults and the create route dumps the whole
    model, so an unset port must NOT survive — a `bus3` column of empty
    strings would make PyPSA treat every Link as three-ported.
    """
    set_ports = {
        m.group(2)
        for k, v in kwargs.items()
        if (m := _LINK_PORT_RE.match(k)) and m.group(1) == "bus"
        and v not in ("", None)
    }
    return {
        k: v for k, v in kwargs.items()
        if (m := _LINK_PORT_RE.match(k)) and m.group(2) in set_ports
    }


# The request model each component class is created and updated through. The
# fields those models DECLARE are the API's published surface, so they are part
# of the whitelist below — see `_declared_attributes`.
_CREATE_MODEL_NAMES: dict[str, str] = {
    "Bus": "BusCreate",
    "Carrier": "CarrierCreate",
    "Generator": "GeneratorCreate",
    "Load": "LoadCreate",
    "Line": "LineCreate",
    "Link": "LinkCreate",
    "StorageUnit": "StorageUnitCreate",
    "Store": "StoreCreate",
    "Transformer": "TransformerCreate",
    "ShuntImpedance": "ShuntImpedanceCreate",
}


@lru_cache(maxsize=None)
def _declared_attributes(component_class: str) -> frozenset[str]:
    """The fields the component's Create model declares, minus `name`.

    Cached: the models are immutable once imported, and this is called on
    every create and update.
    """
    import models.schemas as schemas

    model = getattr(schemas, _CREATE_MODEL_NAMES.get(component_class, ""), None)
    if model is None:
        return frozenset()
    return frozenset(model.model_fields) - {"name"}


def _drop_unknown_extras(component_class: str, attr: str, kwargs: dict) -> dict:
    """
    Drop any key neither PyPSA nor this API recognises for this component class
    (spec D21).

    Pydantic's `extra='allow'` lets an undeclared key survive
    `model_dump(exclude_unset=True)` so a newly-exposed attribute can persist
    instead of being silently ignored. Without a whitelist that same setting
    would let an arbitrary key reach `n.add()`, so the two ship together.

    Three arms. A key passes if the catalog reports it as an Input attribute,
    OR it is already a column on the frame, OR the component's Create model
    DECLARES it.

    The second arm preserves behaviour for fields a Create model declares but
    PyPSA marks Output. The third arm is the one that was missing, and it cost
    real data: the GUI adds attributes PyPSA has never heard of — the adequacy
    occurrence trio (`outage_rate_value`, `outage_rate_basis`, `mttr_hours`),
    `p_max_pu_includes_outages`, `curtailment_cost`, a bus `country`, a
    multi-output link's `bus2`/`efficiency2` — and says so in the models'
    own comments ("Custom GUI columns ... stored on the component DataFrame").
    On a network that already carries the column the second arm let them
    through, which is every network imported from PyPSA-Eur; on a network
    built from scratch the FIRST asset created through the API lost them,
    silently, behind a 201. A generator created with an explicit outage rate
    then read back as having none, so the occurrence chain fell through to the
    per-carrier default library with nothing to show the user's number had
    ever arrived.

    A declared field is by definition something this API intends to persist,
    so the model is the right authority — and the whitelist stays a whitelist:
    an undeclared, uncatalogued key is still dropped.

    A fourth arm, Link only (A1): a multi-port column names a SET port — see
    `_link_port_extras`. The declared arm already admits `bus2`/`efficiency2`
    by name; what the port arm adds is the inverse rule, that an UNSET port's
    keys must not survive: `LinkCreate` declares `bus3`/`bus4`/`efficiency3`
    with "" / 1.0 defaults and the create route dumps the whole model, so
    without it a `bus3` column of empty strings would appear on the first
    Link created and make PyPSA treat every Link as three-ported.
    """
    from services.adequacy.eh_columns import coerce_eh_value, eh_columns_for

    n = PyPSAService.get_network()
    # P14: whitelisted Energy Hub tags pass even before their column exists,
    # coerced to their typed value (a bad value is a 422 naming the rule).
    eh = eh_columns_for(component_class)
    out_eh = {}
    for k in [k for k in kwargs if k in eh]:
        try:
            out_eh[k] = coerce_eh_value(component_class, k, kwargs.pop(k))
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    allowed = attribute_catalog.input_attributes(n, component_class)
    if not allowed:
        return {**kwargs, **out_eh}
    columns = set(getattr(n, attr).columns)
    declared = _declared_attributes(component_class)
    if component_class == "Link":
        set_ports = _link_port_extras(kwargs)
        unset_ports = {k for k in kwargs if _LINK_PORT_RE.match(k) and k not in set_ports}
    else:
        set_ports, unset_ports = {}, set()
    kept = {
        k: v for k, v in kwargs.items()
        if (k in allowed or k in columns or k in declared or k in set_ports) and k not in unset_ports
    }
    # No model checks the others, and PyPSA converts them on the way in.
    for k in kept.keys() - declared:
        _refuse_no_cell_value(k, kept[k])
    return {**kept, **out_eh}


def _refuse_no_cell_value(key: str, value) -> None:
    """Refuse what no cell of a table can hold: a list, an object, a number too large for a float."""
    try:
        if value is None or isinstance(value, (str, float)) or math.isfinite(value):
            return
    except (TypeError, OverflowError):
        pass
    raise HTTPException(422, f"The value of '{key}' must be one text or one number.")


def _normalise_flag_column(n, attr: str) -> None:
    """Phase 12h: keep `p_max_pu_includes_outages` a real `bool` column.

    A first `n.add` on a frame that lacks the column creates it as `object`,
    and an `object` column of PURE bools is the one shape netCDF refuses
    (`unsupported dtype for netCDF4 variable: bool`) — so the next project
    save is a 500 and the undo snapshot fails silently. Called at every
    boundary that can add a row or replace a frame; a no-op on anything but
    generators, and 0.17 ms on a 300-row frame.
    """
    if attr in ("buses", "links", "generators"):
        # P14: a first write of an eh_* tag (or a grid-to-process column, such
        # as a generator's process_role) creates the column with NaN for every
        # other row — make it typed (False / "") before anything saves.
        try:
            from services.adequacy.eh_columns import normalise_eh_columns
            normalise_eh_columns(n)
        except Exception:                                     # noqa: BLE001
            pass
    if attr != "generators":
        return
    try:
        from services.adequacy.occurrence import normalise_flag_column
        normalise_flag_column(n)
    except Exception:                                         # noqa: BLE001
        pass


def _project_rates(*, own=None) -> Rates:
    """The open project's rates for `effective_discount_rate`. With an asset's `own` rate only the inflation is
    read: a bad project rate must not refuse an asset that never uses it."""
    cfg = PyPSAService.get_solver_state().get("solver_config")
    inflation = 0.0
    if cfg is not None and basis_in_force(cfg) == "real":
        inflation = float(getattr(cfg, "inflation_rate", None) or 0.0)
    return Rates(_global_discount_rate() if number(own) is None else 0.0, inflation)


def _global_discount_rate() -> float:
    """The rate in force: the open project's, else the `SolverConfig` default. A stored null or unusable rate
    refuses (422) rather than reading as the default (TCU 12)."""
    from services.solver.periodized_costs import rate_in_force
    from services.solver_service import SolverConfig

    cfg = PyPSAService.get_solver_state().get("solver_config")
    if cfg is None:
        return float(SolverConfig().discount_rate)
    raw = cfg.get("discount_rate", SolverConfig().discount_rate) if isinstance(cfg, dict) \
        else getattr(cfg, "discount_rate", SolverConfig().discount_rate)
    try:
        return rate_in_force(raw)
    except ValueError as exc:
        raise HTTPException(422, {"error_kind": "invalid_discount_rate",
                                  "message": f"The project's discount rate is unusable: {exc}"}) from exc


def refusal_text(exc: HTTPException) -> str:
    """A refusal's words: a typed refusal's `message`, else its plain detail."""
    return str(exc.detail["message"]) if isinstance(exc.detail, dict) and "message" in exc.detail else str(exc.detail)


def _check_investment_parts(component_class: str, parts: dict, *, row: dict, name: str | None = None) -> None:
    """Refuse a priced part without a lifetime BEFORE anything is mutated (422). `row`: the asset's other
    columns as they will be written (they hold the parts' scales, `max_hours` or `length`). A rate or lifetime
    the annuity cannot take (an own rate at or below -1, an overflowing lifetime) is the typed
    `invalid_edit_value`, naming the row (`name`) and the part (TCU 14)."""
    if not has_parts(component_class, parts):
        return
    flat = {**row, **parts}
    own = flat.get("discount_rate")
    # The project rate is read only when the row has no rate of its own (a bad project rate must not
    # refuse an asset that never uses it).
    label = f"{class_label(component_class)} “{name}”" if name else class_label(component_class)

    def refuse(problem: str):
        return HTTPException(422, {"error_kind": "invalid_edit_value", "message": f"{label}: {problem}."})

    try:
        rate = effective_discount_rate(own, _project_rates(own=own))
    except ValueError as exc:      # the inflation leaves no usable real rate
        raise refuse(str(exc)) from exc
    if why := discount_rate_problem(rate):
        raise refuse(f"its discount rate {rate:g} cannot be used ({why})")
    try:
        derive_composite(component_class, parts, scales=part_scales(component_class, row),
                         discount_rate=rate, asset_lifetime=row.get("lifetime"))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except ArithmeticError as exc:  # (1 + r)^L overflows (an enormous lifetime), or divides by zero
        named = ", ".join(
            f"{spec.name} part {life:g} years" for spec in composite_parts(component_class)
            if number(flat.get(spec.column("overnight"))) is not None
            and (life := number(flat.get(spec.column("lifetime")) if spec.own_lifetime
                                else flat.get("lifetime"))) is not None)
        raise refuse(f"its investment parts cannot be annuitised at rate {rate:g} ({named})") from exc


def _as_float(v) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def check_parts_own_costs(component_class: str, parts: dict, *, before: dict, submitted: dict) -> None:
    """Refuse (422) an edit of a cost column the investment parts own (`derive.owned_columns`) when the row as
    written still prices a part: the value would be reported written and then re-derived away. Like the fuel
    curve's guard (`fuel_curve.guard`), a blank or the stored value is not an edit, since the form may send its
    read-only rows. The single and bulk edits and the sweep share it."""
    if not has_parts(component_class, parts):
        return
    for col in owned_columns(component_class):
        if col not in submitted:
            continue
        fv = _as_float(submitted[col])
        if fv is None or math.isnan(fv):
            continue  # a blank (None, "", NaN) is not an edit; a non-number is the type check's to refuse
        # Exact (GK B, TCU 09 P1): the form echoes the stored float, which JSON round-trips; no tolerance.
        if fv == _as_float(before.get(col)):
            continue
        # overnight_cost has no field spec on a composite class (it stays empty there): its plain name.
        label = next((f.label for f in asset_fields.fields_for(component_class) if f.key == col),
                     col.replace("_", " ").capitalize())
        raise HTTPException(
            422,
            f"{label}: set by the investment parts. Change a part's overnight cost, lifetime "
            "or FOM share, or clear the parts to enter it directly")


def _apply_investment_parts(n, component_class: str, name: str, parts: dict) -> None:
    """
    Write a composite asset's investment parts and derive its PyPSA cost columns (`services/asset_schema`).
    The parts bypass the catalog whitelist because they are GUI columns, not PyPSA attributes; an asset with no
    priced part is left exactly as `n.add` wrote it. Callers run `_check_investment_parts` first.
    """
    if not parts:
        return
    df = getattr(n, CLASS_ATTR[component_class])
    own_rate = df.at[name, "discount_rate"] if "discount_rate" in df.columns else None
    apply_parts(n, component_class, name, parts,
                discount_rate=effective_discount_rate(own_rate, _project_rates(own=own_rate)))


def check_fuel_curve(component_class: str, row: dict, *, n=None, name: str | None = None,
                     before: dict | None = None, submitted: dict | None = None) -> str | None:
    """Refuse a generator fuel curve write `fuel_curve.guard` refuses (homer-parity 02a), before anything is
    written; else the notice of what a newly set curve replaces (None when nothing). The single and bulk
    edits share it."""
    if component_class != "Generator":
        return None
    series = fuel_curve.cost_series(n, name) if n is not None and name is not None else []
    if msg := fuel_curve.guard(row, before=before, submitted=submitted, cost_series=series):
        raise HTTPException(422, msg)
    return fuel_curve.replace_notice(row, before=before)


def _apply_fuel_curve(n, component_class: str, name: str, *, stamp: bool) -> None:
    """Derive a curve generator's marginal_cost and stand_by_cost from its fuel curve (`services.fuel_curve`)."""
    if component_class == "Generator":
        fuel_curve.apply(n, [name], stamp=stamp)


def rederive_scaled_parts(n, component_class: str, name: str, *, global_rate: Rates | float | None = None) -> None:
    """
    Re-derive a composite asset's cost columns after one of its parts' scales changed outside the edit form
    (a line's `length` rewritten from coordinates or map geometry). A no-op for an asset without priced
    parts. The caller holds `PyPSAService.get_lock()`. `global_rate`: the project rate when the asset has
    none of its own (default: the open project's).
    """
    df = getattr(n, CLASS_ATTR[component_class])
    if not has_parts(component_class, df.loc[name]):
        return
    own_rate = df.at[name, "discount_rate"] if "discount_rate" in df.columns else None
    project_rate = _project_rates() if global_rate is None else global_rate
    # A row loaded or imported with a rate or lifetime the annuity cannot take is a typed refusal here too,
    # not a raw ZeroDivisionError / OverflowError (TCU 14).
    if problem := _imported_parts_problem(component_class, df.loc[name], project_rate):
        raise HTTPException(422, {"error_kind": "invalid_edit_value",
                                  "message": f"{class_label(component_class)} “{name}”: {problem}."})
    apply_parts(n, component_class, name, {}, discount_rate=effective_discount_rate(own_rate, project_rate))


def _imported_parts_problem(component_class: str, row, global_rate: Rates | float) -> str | None:
    """Why an imported priced row's parts cannot be derived, in words; None when they can."""
    for spec in composite_parts(component_class):
        for field in spec.fields:
            v = _as_float(row.get(spec.column(field)))
            if v is not None and math.isinf(v):
                return f"the {spec.name} part's {field.replace('_', ' ')} must be a finite number"
    try:
        rate = effective_discount_rate(row.get("discount_rate"), global_rate)
    except ValueError as exc:      # the inflation leaves no usable real rate
        return str(exc)
    # The row's own rate, else the rate in force, held to the rate rule first (GK B 65): at -1 or below
    # (1 + r)^L is zero, negative or complex, which the annuity below would not catch.
    if why := discount_rate_problem(rate):
        return f"its discount rate {rate:g} cannot be used ({why})"
    try:
        derived = derive_composite(component_class, dict(row), scales=part_scales(component_class, row),
                                   discount_rate=rate, asset_lifetime=row.get("lifetime"))
    except ValueError as exc:
        return str(exc)
    except ArithmeticError:  # (1 + r)^L overflows, or 1 + r = ±1 divides by zero (GK B 64)
        lives = sorted({life for spec in composite_parts(component_class)
                        if number(row.get(spec.column("overnight"))) is not None
                        and (life := number(row.get(spec.column("lifetime")) if spec.own_lifetime
                                            else row.get("lifetime"))) is not None})
        over = " and ".join(f"{life:g}" for life in lives)
        return f"its investment parts cannot be annuitised at rate {rate:g} over {over} years"
    if not all(math.isfinite(derived[c]) for c in ("capital_cost", "fom_cost")):
        scale = ", ".join(sorted({s.scale_by for s in composite_parts(component_class) if s.scale_by}))
        return f"its derived cost is not finite (check {scale or 'the parts'})"
    return None


def rederive_imported_parts(n, *, global_rate: Rates | float | None = None, new_project: bool = False) -> list[str]:
    """An imported network's composite rows (TCU 10, N5). Every priced row is checked first, as the create path
    checks one (`_check_investment_parts`), and also for a non-finite part or scale: the first bad row refuses
    the import (422 `invalid_edit_value`, naming it) before anything is written. Then every priced row is
    re-derived so its parts own its costs (a stale `capital_cost`, `fom_cost` or `lifetime` from the file
    included) at the rate in force: the asset's own, else the open project's (a network file carries no
    solver settings; a project bundle does, and passes its rate as `global_rate`). Returns the re-derived rows
    as "Storage 'name'". `n` is the import's candidate, not yet open, so no lock is needed. `new_project`: the
    upload would create a new project (the Excel input workbook), so the refusal says nothing was imported
    rather than that the open network is unchanged."""
    if global_rate is None:
        global_rate = _project_rates()
    priced = []
    for component_class in COMPOSITE:
        df = getattr(n, CLASS_ATTR[component_class])
        for name in df.index:
            row = df.loc[name]
            if not has_parts(component_class, row):
                continue
            if problem := _imported_parts_problem(component_class, row, global_rate):
                raise HTTPException(422, {
                    "error_kind": "invalid_edit_value",
                    "message": f"{class_label(component_class)} “{name}”: {problem}. "
                               + ("Nothing was imported." if new_project else "The open network is unchanged.")})
            priced.append((component_class, name))
    for component_class, name in priced:
        rederive_scaled_parts(n, component_class, name, global_rate=global_rate)
    return [f"{class_label(component_class)} “{name}”" for component_class, name in priced]


def _refuse_edit_during_live_study() -> None:
    """P27a (A1): the chat path's chokepoint. The chat tools reach these
    handlers in process, never through `main.py`'s middleware, so a
    live-network study (sweep, frontier, coupling / margin loop) refuses the
    edit here with the same `study_in_flight` dict. The bus cascade / rename,
    bulk and global-constraint handlers do not route through the three below
    and call `study_state.refuse_edit_during_live_study` themselves."""
    refuse_edit_during_live_study()


def _refuse_cost_basis_mismatch(n, component_class: str, row: dict, claimed: str | None,
                                stored_row: dict | None = None) -> None:
    """05d: a client that scaled a typed cost sends the basis it assumed (``X-Cost-Basis``: tonne or energy). When the
    asset's bus, as it will be stored, says otherwise (the bus or its unit changed under the form, a restore
    rewound the network, or the same save moved the bus) nothing is written: 409 ``cost_basis_mismatch``."""
    if claimed is None:
        return
    if claimed not in ("tonne", "energy"):
        raise HTTPException(400, "X-Cost-Basis must be 'tonne' or 'energy'.")
    actual = asset_fields.cost_basis_of_row(n, component_class, row)
    if actual is not None and actual != claimed:
        words = {"tonne": "t/h or t", "energy": "kW or kWh"}
        col = asset_fields._SIZE_BUS.get(component_class)
        if stored_row is not None and col is not None and stored_row.get(col) != row.get(col):
            # U1: the card prices in the stored bus's unit; a bus move saves alone, then the costs follow the new bus.
            message = (f"This save moves the asset to a bus priced per {words[actual]}, but the costs on the form "
                       f"are per {words[claimed]}. Nothing was saved. Save the bus change on its own first, then "
                       "enter the costs in the new unit.")
        else:
            message = (f"This asset's costs are per {words[actual]}, but the form assumed per {words[claimed]}. "
                       "Nothing was saved; reopen the card and enter the costs again.")
        raise HTTPException(409, detail={
            "error_kind": "cost_basis_mismatch", "claimed": claimed, "actual": actual, "message": message})


def _refuse_reversed_grid_strength(component_class: str, row: dict, submitted=None) -> None:
    """Catalogue 06: 422 when an edit leaves a slack's `sk_min_mva` above its `sk_max_mva`, or a generator's least
    reactive power above its most (E2-21)."""
    from services.adequacy.eh_columns import check_grid_strength_pair, check_reactive_pair

    try:
        check_grid_strength_pair(component_class, row, submitted)
        check_reactive_pair(component_class, row, submitted)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


def _refuse_unknown_connection(n, edit: dict) -> None:
    """422 when an edit names a connection for a battery's control that is no grid connection of the site."""
    if not edit.get("relief_protects"):
        return
    from services.adequacy.grid_connection import check_protected

    try:
        check_protected(n, edit["relief_protects"])
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


def _link_power_inputs(row: dict) -> dict:
    return {key: value for key, value in row.items()
            if key in {"bus0", "bus1", "efficiency", "p_min_pu", "p_max_pu"} or _LINK_PORT_RE.fullmatch(key)}


def _link_power_inputs_changed(inputs: dict, stored) -> bool:
    # Compare identifiers exactly and leave the physical tolerance to validation.
    for key, value in inputs.items():
        previous = stored.get(key)
        if not pd.api.types.is_scalar(value):
            return True
        if pd.isna(value):
            if not pd.isna(previous):
                return True
        elif pd.isna(previous) or value != previous:
            return True
    return False


def _refuse_link_power_gain(n, links, links_t) -> None:
    from types import SimpleNamespace

    from services.validation_service import _check_link_same_carrier_efficiency

    candidate = SimpleNamespace(links=links, links_t=links_t, buses=n.buses, snapshots=n.snapshots)
    if issues := _check_link_same_carrier_efficiency(candidate):
        issue = issues[0]
        raise HTTPException(422, {"error_kind": issue.code, "message": issue.message})


def _refuse_readded_link_power_gain(n, name: str, row: dict, saved_series=()) -> None:
    # Use PyPSA's own defaults and coercion for the remove+add path, including
    # lazily defined extra ports. Only the Link under edit needs staging.
    from dataclasses import replace

    import pypsa

    candidate = pypsa.Network()
    candidate.set_snapshots(n.snapshots)
    candidate.buses = n.buses
    links = candidate.components.links
    # PyPSA registers new ports in the ComponentType shared by all networks.
    links.ctype = replace(links.ctype, defaults=links.defaults.copy())
    candidate.add("Link", name, **_link_power_inputs(row))
    _reattach_component_series(candidate, "links", name, saved_series)
    _refuse_link_power_gain(n, candidate.links, candidate.links_t)


def _create_component(component_class: str, attr: str, name: str, kwargs: dict,
                      cost_basis: str | None = None) -> dict:
    _refuse_edit_during_live_study()
    # Dispatch invalidation lives in the undo middleware (main.py) — it runs
    # after every successful /api/network/* mutation, so cascade-delete,
    # /bulk writes, rename, and global-constraint mutations all benefit
    # without each having to call an invalidation helper here.
    n = PyPSAService.get_network()
    # OPEN-ITEMS item 8: the character class of a NEW name, for every class.
    require_valid_name(name, component_class=component_class)
    if component_class == "Bus":
        from services.commercial.settlement_inputs import reserved_bus_name

        if reserved_bus_name(name):
            # `ic:` names the commercial reference frames' columns (P2 WP2.2-0).
            raise HTTPException(422, f"bus names starting 'ic:' are reserved (got {name!r})")
    kwargs, parts = split_parts(component_class, kwargs)
    _refuse_bad_technology(component_class, name, kwargs)
    kwargs = _drop_unknown_extras(component_class, attr, kwargs)
    _check_investment_parts(component_class, parts, row=kwargs, name=name)
    _refuse_reversed_grid_strength(component_class, kwargs)
    _refuse_unknown_connection(n, kwargs)
    asset_ranges.check(component_class, kwargs)
    notice = check_fuel_curve(component_class, kwargs)
    with PyPSAService.get_lock():
        _refuse_cost_basis_mismatch(n, component_class, kwargs, cost_basis)
        df = getattr(n, attr)
        if name in df.index:
            raise HTTPException(409, f"{component_class} '{name}' already exists")
        if component_class == "Link":
            _refuse_readded_link_power_gain(n, name, kwargs)
        if component_class != "Carrier":
            ensure_carrier(n, kwargs.get("carrier", ""))
        n.add(component_class, name, **kwargs)
        _apply_investment_parts(n, component_class, name, parts)
        _apply_fuel_curve(n, component_class, name, stamp=False)
        _normalise_flag_column(n, attr)
    change_log_service.log("add", component_class, name,
                           f"Added {component_class.lower()} '{name}'" + (f". {notice}" if notice else ""))
    return {"name": name, "notice": notice} if notice else {"name": name}


def _refuse_bad_technology(component_class: str, name: str, kwargs: dict) -> None:
    """M1e: the mix's technology label takes only the values the mix knows."""
    from services.study_chain.mix import TECHNOLOGY, technology_problem

    if TECHNOLOGY in kwargs and (problem := technology_problem(kwargs[TECHNOLOGY])):
        raise HTTPException(422, {"error_kind": "invalid_edit_value",
                                  "message": f"{component_class} '{name}': {problem}."})


def _merge_partial_update(n, attr: str, name: str, submitted: dict) -> dict:
    """
    Merge a partial PUT onto the existing row for a remove+add update.

    Reads the current INPUT-column values from `n.{attr}.loc[name]` (PyPSA
    distinguishes input vs output cols via `components.<attr>.defaults["status"]`;
    fall back to all columns), drops non-finite floats (n.add fills its own
    defaults; passing NaN upcasts to object dtype), and overlays `submitted`
    (the user's `model_dump(exclude_unset=True)`). Fields the user didn't send
    keep their current value instead of resetting to schema defaults — the
    partial-PUT footgun. Caller holds the PyPSA lock and has validated `name`.
    """
    df = getattr(n, attr)
    try:
        defaults = getattr(n.components, attr).defaults
        # PyPSA writes one status with a space before it, that of a transformer's `model`.
        mask = defaults["status"].str.strip().str.startswith("Input", na=False)
        input_cols = list(defaults.index[mask])
        # AND custom GUI-added columns (curtailment_cost, etc.) — any column on
        # the DataFrame that PyPSA's defaults don't know about. They are inputs
        # by construction (the GUI put them there), but they never appear in
        # `defaults`, so filtering on `defaults` alone drops them from `current`
        # and the remove+add cycle silently resets them on every partial PUT.
        # Mirrors the same widening in services/vintage_service.py.
        known_defaults = set(defaults.index)
        input_cols += [c for c in df.columns if c not in known_defaults]
    except Exception:
        input_cols = list(df.columns)
    current = {c: df.at[name, c] for c in input_cols if c in df.columns}
    current = {k: v for k, v in current.items()
               if not (isinstance(v, float) and (math.isnan(v) or math.isinf(v)))}
    return {**current, **submitted}


def _detach_component_series(n, attr: str, name: str, *,
                             keep_results: bool = False) -> list[tuple[str, "pd.Series"]]:
    """Every time-varying INPUT column this component owns, copied out before
    a remove+add drops it (IEEE 39-bus review, F2).

    ``_update_component`` updates by ``n.remove`` + ``n.add``, and PyPSA drops
    the component's columns from every ``n.<attr>_t`` table when it is
    removed — so saving a generator's row from the Properties panel, with no
    field changed, silently deleted its availability profile. Measured on the
    IEEE 39-bus network: the 500 MW wind farm became a firm must-take at
    ``p_max_pu`` 1.0, the COPT LOLE fell 0.831 h -> 0.319 h, its ELCC
    candidate nameplate went 306 MW -> 500 MW, and the next solve was refused
    by the margin's own `reserve_margin_unpriceable_assets`. Nothing warned:
    the Time Series view is served from the saved project and still showed the
    profile.

    INPUT attributes only, the same filter ``_backup_network_ts_to_user_ts``
    documents: an edit invalidates the solve, so carrying a stale ``_t.p``
    across it would leave one component holding dispatch the rest of the
    network no longer has. If the component defaults cannot be read, every
    column is carried — preserving is strictly safer than dropping, which is
    the behaviour this exists to end.

    ``keep_results`` (provenance-graph 13) carries the solver OUTPUT columns too. An in-place value edit leaves
    the last run's dispatch the same shape as the network, so it reads stale by the input fingerprint (slice 04
    D1 a) and Results keeps the figures, marked out of date; dropping this component's columns made the shape
    differ and the route middleware clear the lot.
    """
    ts_store = getattr(n, f"{attr}_t", None)
    if ts_store is None:
        return []
    input_attrs: set[str] | None = None
    try:
        comp_defaults = getattr(n.components, attr).defaults
        mask = comp_defaults["status"].astype(str).str.startswith("Input", na=False)
        input_attrs = set(comp_defaults.index[mask])
    except Exception:                                         # noqa: BLE001
        input_attrs = None
    saved: list[tuple[str, pd.Series]] = []
    try:
        ts_attrs = list(ts_store.keys()) if hasattr(ts_store, "keys") else []
    except Exception:                                         # noqa: BLE001
        return []
    for ts_attr in ts_attrs:
        if not keep_results and input_attrs is not None and ts_attr not in input_attrs:
            continue
        df = (ts_store.get(ts_attr) if hasattr(ts_store, "get")
              else getattr(ts_store, ts_attr, None))
        if df is None or not hasattr(df, "columns") or name not in df.columns:
            continue
        try:
            saved.append((ts_attr, df[name].copy()))
        except Exception:                                     # noqa: BLE001
            continue
    return saved


def _reattach_component_series(n, attr: str, name: str,
                               saved: list[tuple[str, "pd.Series"]]) -> None:
    """Put back what ``_detach_component_series`` took out, under the SAME
    name — a rename runs afterwards through ``rename_component_names``, which
    re-keys the ``_t`` columns with everything else that refers to the
    component (F2)."""
    if not saved:
        return
    ts_store = getattr(n, f"{attr}_t", None)
    if ts_store is None:
        return
    for ts_attr, series in saved:
        df = (ts_store.get(ts_attr) if hasattr(ts_store, "get")
              else getattr(ts_store, ts_attr, None))
        if df is None or not hasattr(df, "columns"):
            continue
        try:
            df[name] = series.reindex(df.index)
        except Exception:                                     # noqa: BLE001
            continue


def _table_order(n, attr: str) -> list[tuple[str | None, pd.Index]]:
    """``(table, its labels in order)`` for the component's row table (None) and every ``n.<attr>_t``
    table, read before a remove+add."""
    ts_store = getattr(n, f"{attr}_t", None)
    out = [(None, getattr(n, attr).index.copy())]
    for ts_attr in (list(ts_store.keys()) if ts_store is not None else []):
        out.append((ts_attr, ts_store[ts_attr].columns.copy()))
    return out


def _keep_table_order(n, attr: str, order: list[tuple[str | None, pd.Index]]) -> None:
    """Put the re-added component back in its place, in its row table and its time-series tables.

    ``n.add`` appends, so an edit moved the asset to the end of its table. The solve's input
    fingerprint reads the tables in order, and a save writes the profiles back in their old order:
    an edited project read out of date even after its next solve (engine check E7-03), and so did
    one whose edit was undone. Labels not in ``order`` go last."""
    ts_store = getattr(n, f"{attr}_t", None)
    for ts_attr, labels in order:
        rows = ts_attr is None
        df = getattr(n, attr) if rows else ts_store[ts_attr]
        now = df.index if rows else df.columns
        if now.equals(labels):
            continue
        place = {label: i for i, label in enumerate(labels)}
        df.sort_index(axis=0 if rows else 1, inplace=True, kind="stable",
                      key=lambda ix, place=place: pd.Index([place.get(x, len(place)) for x in ix]))


def _rename_component_safely(n, component_class: str, old: str, new: str) -> None:
    if component_class == "Bus":
        from services.commercial.settlement_inputs import reserved_bus_name

        if reserved_bus_name(new):
            # `ic:` names the commercial reference frames' columns (P2
            # WP2.2-0; the PUT rename path, review 0b #1).
            raise HTTPException(422, f"bus names starting 'ic:' are reserved (got {new!r})")
    _rename_component_safely_impl(n, component_class, old, new)


def _rename_component_safely_impl(n, component_class: str, old: str, new: str) -> None:
    """Rename a component, re-pointing whatever refers to it — without the
    ``KeyError`` PyPSA raises for every class but ``Bus``.

    ``rename_component_names`` renames the static index and the dynamic
    columns, then walks every component re-pointing cross references. That
    walk derives the column from the RENAMED class and asks each component
    for one per port:

        col = self.name.lower()                       # "generator"
        cols = [f"{col}{port}" for port in component.ports]
        component.static[cols] = component.static[cols].replace(kwargs)

    which holds only when the class's own name IS a port column. That is true
    of ``Bus`` (`bus`, `bus0`, `bus1`) and of nothing else: a Generator rename
    looks for a `generator` column, a Line rename for `line0`/`line1`, and a
    Carrier rename for `carrier0`/`carrier1` on Lines — each a KeyError, so
    renaming a generator from the Properties panel was a 500. Verified on
    PyPSA 1.1.2 (the pinned version) and 1.3.0; PyPSA's own source carries a
    "TODO: Generalize" on that line (IEEE 39-bus review, F9).

    The predicate is the walk's own precondition rather than a hardcoded
    "Bus": where every derived column exists, PyPSA's function runs and
    re-points dependents as before; where one does not, the walk would have
    nothing to re-point anyway — no component carries a `generator` column —
    so the rename is completed here exactly as PyPSA does it before that walk,
    the static index and every dynamic column. Our own references (the vintage
    bounds and the `_user_ts` keys) are re-keyed by the callers, as they were.
    """
    col = component_class.lower()
    for comp in n.components:
        ports = list(getattr(comp, "ports", None) or [])
        if not ports or comp.static.empty:
            continue
        if not all(f"{col}{port}" in comp.static.columns for port in ports):
            break
    else:
        n.rename_component_names(component_class, **{old: new})
        return

    comp = n.components[component_class]
    comp.static = comp.static.rename(index={old: new})
    for key in list(comp.dynamic.keys()):
        comp.dynamic[key] = comp.dynamic[key].rename(columns={old: new})


def _typed_schema_fields(component_class: str, kwargs: dict) -> list[str]:
    """The submitted keys a person types on this class's card (derived rows and the name excluded)."""
    try:
        specs = asset_fields.fields_for(component_class)
    except KeyError:
        return []
    typed = {f.key for f in specs if not f.derived and f.key != "name"}
    return [k for k in kwargs if k in typed]


def _same_value(a, b) -> bool:
    """Equal for provenance purposes: blank (None/NaN) equals blank, floats compare with a tolerance."""
    a = float("nan") if a is None else a
    b = float("nan") if b is None else b
    try:
        fa, fb = float(a), float(b)
    except (TypeError, ValueError):
        return a == b
    if math.isnan(fa) or math.isnan(fb):
        return math.isnan(fa) and math.isnan(fb)
    return math.isclose(fa, fb, rel_tol=1e-12, abs_tol=1e-12)


def _update_component(component_class: str, attr: str, name: str, kwargs: dict,
                      cost_basis: str | None = None) -> dict:
    """
    Update by remove+add. `kwargs` should be the user's *partial* dict
    (produced via `model_dump(exclude_unset=True)`). Reads the current row from
    `n.{attr}.loc[name]` and merges the user's fields on top — fields the user
    didn't send keep their current values instead of resetting to Pydantic
    defaults. This avoids the partial-PUT footgun where a one-line `{"control":
    "PV"}` PUT would otherwise wipe `marginal_cost`, `p_nom`, etc. to schema
    defaults via the destructive remove+add cycle.
    """
    _refuse_edit_during_live_study()
    n = PyPSAService.get_network()
    typed = _typed_schema_fields(component_class, kwargs)
    kwargs, submitted_parts = split_parts(component_class, kwargs)
    _refuse_bad_technology(component_class, name, kwargs)
    kwargs = _drop_unknown_extras(component_class, attr, kwargs)
    with PyPSAService.get_lock():
        df = getattr(n, attr)
        if name not in df.index:
            raise HTTPException(404, f"{component_class} '{name}' not found")
        before = {k: (df.at[name, k] if k in df.columns else None) for k in typed}
        # Read current row + overlay the user's partial dict (shared helper).
        merged = _merge_partial_update(n, attr, name, kwargs)
        merged, current_parts = split_parts(component_class, merged)
        _refuse_cost_basis_mismatch(n, component_class, merged, cost_basis,
                                    stored_row=df.loc[name].to_dict() if cost_basis else None)
        parts = {**current_parts, **submitted_parts}
        _check_investment_parts(component_class, parts, row=merged, name=name)
        _refuse_reversed_grid_strength(component_class, merged, submitted=kwargs)
        if "relief_protects" not in df.columns or kwargs.get("relief_protects") != df.at[name, "relief_protects"]:
            # The card sends its whole form: a name that has gone since does not block another edit.
            _refuse_unknown_connection(n, kwargs)
        stored = df.loc[name].to_dict()
        asset_ranges.check(component_class, kwargs, stored=stored)
        check_parts_own_costs(component_class, parts, before=stored, submitted=kwargs)
        notice = check_fuel_curve(component_class, merged, n=n, name=name, before=stored, submitted=kwargs)
        if component_class == "Generator":
            notice = fuel_curve.clear_notice(merged, before=stored) or notice
            merged.update(fuel_curve.cleared(merged, before=stored))
        if merged.get("name", name) != name:
            # OPEN-ITEMS item 8. Before `ensure_carrier`, which can add a
            # carrier: a refused rename must leave nothing behind.
            require_valid_name(merged["name"], component_class=component_class)
        if component_class not in {"Carrier", "Link"}:
            ensure_carrier(n, merged.get("carrier", ""))
        new_name = merged.pop("name", name)
        if component_class == "Bus" and new_name != name:
            from services.commercial.settlement_inputs import reserved_bus_name

            if reserved_bus_name(new_name):
                # Before any mutation (review 0b #1): nothing half-applied.
                raise HTTPException(422, f"bus names starting 'ic:' are reserved "
                                         f"(got {new_name!r})")
        # Refuse to rename onto an occupied name. Without this the remove+add
        # below silently destroyed the source component and (once the rename
        # goes through PyPSA) would drag its dependents onto the target — a
        # merge the user never asked for, reported as a 200.
        if new_name != name and new_name in df.index:
            raise HTTPException(409, f"{component_class} '{new_name}' already exists")
        # F2: PyPSA drops this component's columns from every `_t` table on
        # remove, so carry them across the remove+add. Taken BEFORE the
        # remove and put back straight after the add, under the old name, so
        # the rename below re-keys them with everything else.
        saved_series = _detach_component_series(n, attr, name, keep_results=new_name == name)
        if component_class == "Link":
            # Permit an unrelated edit or an unchanged full form on a legacy Link.
            if _link_power_inputs_changed(_link_power_inputs(kwargs), stored):
                _refuse_readded_link_power_gain(n, name, merged, saved_series)
            ensure_carrier(n, merged.get("carrier", ""))
        # An edit keeps the instance: the remove drops its uid (D06), put back after the add.
        held_uid = component_identity.get(n, component_class, name)
        order = _table_order(n, attr)
        n.remove(component_class, name)
        # Re-add under the OLD name and rename separately. A rename by
        # remove+add does NOT re-point the components that REFER to this one:
        # `loads.bus`, `generators.bus`, `lines.bus0/bus1` (and `carrier` on
        # everything, for a Carrier rename) keep the old string, so renaming a
        # bus orphaned everything attached to it. The orphans are invisible
        # until the preflight reports `bus_ref_unknown`, and contribute nothing
        # to the solve in the meantime. PyPSA's `rename_component_names` is the
        # primitive that re-points dependents — and it also invalidates the
        # cached `n.components` accessors and sub-network membership that a
        # manual column rewrite would leave stale. `POST /buses/{name}/rename`
        # already used it; this path is the one the Properties panel's edit
        # cards take, and it did not.
        n.add(component_class, name, **merged)
        component_identity.keep(n, component_class, name, held_uid)
        _apply_investment_parts(n, component_class, name, parts)
        _apply_fuel_curve(n, component_class, name, stamp=True)
        _reattach_component_series(n, attr, name, saved_series)
        _keep_table_order(n, attr, order)
        if new_name == name:
            from services.dispatch_status import note_edit_kept

            note_edit_kept(n)
        # Re-key any saved per-period bounds so the modal data follows the
        # rename instead of stranding under the old key.
        if new_name != name:
            _rename_component_safely(n, component_class, name, new_name)
            vintage_service.rename_asset(n, component_class, name, new_name)
            asset_provenance.rename(n, component_class, name, new_name)
            component_identity.rename(n, component_class, name, new_name)
            if component_class == "Link":
                from services.adequacy.grid_connection import rename_protected

                rename_protected(n, name, new_name)
            # Same fix for the time-series store — _user_ts keys carry the
            # column name, and without this the profile would be silently
            # lost on the next save+reload (re-apply skips entries whose
            # column is no longer in the network DataFrame).
            _user_ts_rename_asset(attr, name, new_name)
            # The 3D site view keys placements by "<Class>:<name>"; re-key the
            # sidecar so the asset keeps its position (D14). Best-effort: a
            # sidecar problem never fails a rename the model already did.
            _rename_site_placement(component_class, name, new_name)
            # The map view keys a branch's route by "<kind>:<name>" in the
            # `map_layout.json` sidecar; re-key it so a renamed Line / Link /
            # Transformer keeps its route. Best-effort: a sidecar problem
            # never fails a rename the model already did.
            _rename_map_route(component_class, name, new_name)
        # An edit that CHANGES a typed field stamps it customised (S1a); the
        # card sends its whole form, so an unchanged field is not an edit.
        after = getattr(n, attr)
        changed = [k for k, v in before.items()
                   if k in after.columns and not _same_value(v, after.at[new_name, k])]
        if changed:
            asset_provenance.mark_customised(n, component_class, new_name, {k: before[k] for k in changed})
        _normalise_flag_column(n, attr)
    if new_name != name:
        move_unit_size(n, name, new_name)
    desc = (f"Renamed {component_class.lower()} '{name}' → '{new_name}'"
            if new_name != name else f"Updated {component_class.lower()} '{name}'")
    change_log_service.log("update", component_class, new_name, desc + (f". {notice}" if notice else ""))
    return {"name": new_name, "notice": notice} if notice else {"name": new_name}


def move_unit_size(n, old: str, new: str | None) -> None:
    """Keep the unit size entered for a renamed asset, and drop a deleted one's (``new`` None), which a later asset of
    that name would inherit: the solver settings hold it by name. Call it after the network lock is free."""
    from dataclasses import replace

    from services.adequacy import unit_size_entry

    state = PyPSAService.get_solver_state()
    with PyPSAService.get_solver_state_lock():
        cfg = state.get("solver_config")
        if (sizes := unit_size_entry.renamed(n, cfg, old, new)) is not None:
            state["solver_config"] = replace(cfg, **{unit_size_entry.FIELD: sizes})


def _rename_map_route(component_class: str, old: str, new: str) -> None:
    """Re-key the active project's `map_layout.json` route; no-op for a scratch network."""
    from services import map_layout_service

    try:
        storage_dir = getattr(PyPSAService.get_active_context(), "storage_dir", None)
    except Exception:  # noqa: BLE001 — no active context is a no-op, not an error
        storage_dir = None
    map_layout_service.rename_component_on_disk(storage_dir, component_class, old, new)


def purge_component_side_data(n, component_class: str, attr: str, name: str) -> None:
    """Drop the side data a removed component leaves behind.

    Two stores outlive `n.remove`, and both bite later rather than now:

      * per-period vintage bounds (and any stored vintage results) — stale
        entries are expanded by the solver for an asset that is gone;
      * `_user_ts` profile entries — they accumulate forever in project saves,
        are re-injected on every solve, and a future component reusing the
        same name inherits the deleted asset's profile.

    EVERY path that removes a component must call this, not just the CRUD
    delete. It is a free function taking `n` so the cascade delete — which
    removes up to seven component classes in one call and lives in
    `services.network_buses` — can share it without either module importing
    the other's callers. Call it inside the same `PyPSAService.get_lock()`
    block as the `n.remove` it follows.
    """
    vintage_service.delete_bounds_for_asset(n, component_class, name)
    _user_ts_delete_asset(attr, name)
    asset_provenance.drop(n, component_class, name)
    # A same-name recreation must get a fresh identity, so nothing bound to
    # this instance (a 3D placement or footprint, D06) can alias it.
    component_identity.drop(n, component_class, name)
    from services import site_service

    storage_dir = getattr(PyPSAService.get_active_context(), "storage_dir", None)
    # AA 39 (b): under the chat write gate the disk half waits for its commit,
    # so a rolled-back delete leaves the footprint and 3D placement in place.
    from harness import write_gate

    if not write_gate.defer_disk(
        site_service.remove_asset_footprint_on_disk, storage_dir, component_class, name
    ):
        site_service.remove_asset_footprint_on_disk(storage_dir, component_class, name)



def _delete_component(component_class: str, attr: str, name: str) -> None:
    _refuse_edit_during_live_study()
    n = PyPSAService.get_network()
    with PyPSAService.get_lock():
        df = getattr(n, attr)
        if name not in df.index:
            raise HTTPException(404, f"{component_class} '{name}' not found")
        n.remove(component_class, name)
        purge_component_side_data(n, component_class, attr, name)
    move_unit_size(n, name, None)
    change_log_service.log("delete", component_class, name, f"Deleted {component_class.lower()} '{name}'")


def _rename_site_placement(component_class: str, old: str, new: str) -> None:
    """Re-key the active project's `sites.json` placement; no-op for a scratch network."""
    from services import site_service

    try:
        storage_dir = getattr(PyPSAService.get_active_context(), "storage_dir", None)
    except Exception:  # noqa: BLE001 — no active context is a no-op, not an error
        storage_dir = None
    site_service.rename_component_on_disk(storage_dir, component_class, old, new)
