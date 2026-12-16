"""The data-centre candidate toggles after creation (DC COH 12b, issue 12).

The CCGT, simple-cycle gas turbine and fuel-cell candidates are creation
toggles (``ccgt_candidate``, ``scgt_candidate``, ``fuel_cell_candidate``). Each
one moves three things together: its generators on the network
(``ccgt_new``, or ``ccgt_new_{year}`` per staged period), its assumed ledger
rows in the marker, and its finance settings in the solver config (a 0 %/yr
degradation entry, and for the fuel cell an asset owner and, under the German
tax pack, a depreciation class). This module changes all three for the units
whose toggle moved, so an edited project equals one created with the new
toggles; a unit whose toggle stayed keeps its rows and any finance edit made
to them.

The rows come from a build of the template with the new spec (the create
path's own adders, never a second copy), priced from the template's defaults
pack. A project whose priced rows come from another pack is refused a new
candidate rather than given rows from a pack the rest of its network does not
use.
"""

from __future__ import annotations

import copy
import dataclasses
import re

#: patch key → (unit prefix, label). The labels are the Backup and power
#: card's row labels: a refusal opens with one (#1199).
UNITS = {
    "ccgt_candidate": ("ccgt", "Combined-cycle gas turbine (CCGT)"),
    "scgt_candidate": ("scgt", "Open-cycle gas turbine (OCGT)"),
    "fuel_cell_candidate": ("fuel_cell", "Fuel cell"),
}
KEYS = tuple(UNITS)
LABELS = {key: label for key, (_, label) in UNITS.items()}
FUEL_CELL_WORDS = {"sofc": "Solid oxide (natural gas)", "pem": "PEM (hydrogen)"}
_PACK_SOURCE = re.compile(r"^[^@]+@([^#+]+)")


class CandidateError(ValueError):
    """A refused candidate change: ``field`` is the input, ``kind`` the error kind."""

    def __init__(self, message: str, field: str, kind: str = "dc_load_invalid"):
        super().__init__(message)
        self.field = field
        self.kind = kind


def normalised(key: str, value):
    """``value`` as the spec stores it: on is ``True`` (or the fuel-cell kind),
    off is ``None``, so an all-off spec dumps as a default create does."""
    if value is None or value is False:
        return None
    if key == "fuel_cell_candidate":
        if value in FUEL_CELL_WORDS:
            return value
        raise CandidateError(
            f"{LABELS[key]}: choose Off, {FUEL_CELL_WORDS['sofc']} or {FUEL_CELL_WORDS['pem']}",
            f"dc_load.{key}",
        )
    if value is True:
        return True
    raise CandidateError(f"{LABELS[key]}: choose on or off", f"dc_load.{key}")


def stated(spec) -> dict:
    """The three toggles of ``spec`` as stored (off is None)."""
    return {k: normalised(k, getattr(spec, k, None)) for k in KEYS}


def changed(old, new) -> list[str]:
    """The patch keys whose toggle differs between two specs."""
    a, b = stated(old), stated(new)
    return [k for k in KEYS if a[k] != b[k]]


def _is_unit(name, keys) -> bool:
    return isinstance(name, str) and any(
        re.fullmatch(rf"{UNITS[k][0]}_new(_\d{{4}})?", name) for k in keys
    )


def _names(n, keys) -> list[str]:
    return [g for g in n.generators.index if _is_unit(g, keys)]


def _params(n) -> dict:
    return ((n.meta or {}).get("asset_params") or {}).get("Generator") or {}


def _unit_params(n, keys) -> dict:
    """The provenance of ``keys``' units, also of a name the network no longer
    holds (the staged build keeps the single-year unit's, as create does)."""
    return {g: copy.deepcopy(v) for g, v in _params(n).items() if _is_unit(g, keys)}


# ── the network ─────────────────────────────────────────────────────────────


def pinned_pack(n) -> str | None:
    """The defaults pack version the project's priced template generators came
    from (``asset_params`` provenance), or None when none says."""
    params = _params(n)
    for name in sorted(params):
        if not str(name).startswith("genset_new"):
            continue
        for rec in (params[name] or {}).values():
            m = _PACK_SOURCE.match(str((rec or {}).get("source") or ""))
            if m:
                return m.group(1)
    return None


def pack_reason(pinned: str, current: str) -> str:
    """Why a candidate cannot be added, cause first (UX 52 on #2798)."""
    return (
        f"This project's costs come from defaults pack {pinned}. Candidates are priced "
        f"from defaults pack {current} only. Create a new project to study one."
    )


def pack_view(n, tpl) -> dict:
    """The project's pack (None when the network is not open or names none)
    and whether a candidate can be added to it."""
    pinned = pinned_pack(n) if n is not None else None
    current = tpl.TEMPLATE_PACK_VERSION
    usable = pinned is None or pinned == current
    return {
        "project": pinned,
        "current": current,
        "usable": usable,
        "reason": None if usable else pack_reason(pinned, current),
    }


def check_pack(n, tpl, keys: list[str], new: dict) -> None:
    """Refuse turning a candidate on in a project priced from another pack."""
    on = [k for k in keys if new[k] is not None]
    pinned = pinned_pack(n)
    if on and pinned is not None and pinned != tpl.TEMPLATE_PACK_VERSION:
        raise CandidateError(
            f"{LABELS[on[0]]}: {pack_reason(pinned, tpl.TEMPLATE_PACK_VERSION)}",
            f"dc_load.{on[0]}",
            "dc_candidate_pack",
        )


def capture(n) -> dict:
    """What ``restore`` needs to put every candidate's network side back."""
    names = _names(n, KEYS)
    gens = n.components["Generator"]
    return {
        "rows": n.generators.loc[names].copy(),
        "columns": list(n.generators.columns),
        "dynamic": {
            a: df.loc[:, df.columns.intersection(names)].copy()
            for a, df in gens.dynamic.items()
        },
        "carriers": n.carriers.copy(),
        "params": _unit_params(n, KEYS),
    }


def restore(n, saved: dict) -> None:
    """Put back what ``capture`` took."""
    _remove(n, _names(n, KEYS), KEYS)
    _add(n, saved["rows"], saved["dynamic"], saved["params"])
    extra = [c for c in n.generators.columns if c not in saved["columns"]]
    if extra:
        n.generators.drop(columns=extra, inplace=True)
    carriers = saved["carriers"]
    extra = n.carriers.index.difference(carriers.index)
    if len(extra):
        n.remove("Carrier", extra)
    missing = carriers.loc[carriers.index.difference(n.carriers.index)]
    if len(missing):
        n.add("Carrier", missing.index, **{c: missing[c] for c in missing.columns})


def apply(n, ref, keys: list[str]) -> None:
    """Make ``keys``' generators on ``n`` those of ``ref`` (the template built
    with the new spec), with their carriers and provenance. A carrier only a
    removed generator used, and that ``ref`` does not hold, goes with it."""
    if not keys:
        return
    old = _names(n, keys)
    carriers = set(n.generators.loc[old, "carrier"]) if old else set()
    _remove(n, old, keys)
    new = _names(ref, keys)
    rows = ref.generators.loc[new]
    gone = [c for c in carriers if c not in ref.carriers.index and not _used(n, c)]
    if gone:
        n.remove("Carrier", gone)
    need = ref.carriers.loc[
        ref.carriers.index.intersection(rows["carrier"].unique()).difference(
            n.carriers.index
        )
    ]
    if len(need):
        n.add("Carrier", need.index, **{c: need[c] for c in need.columns})
    gens = ref.components["Generator"]
    _add(
        n,
        rows,
        {a: df.loc[:, df.columns.intersection(new)] for a, df in gens.dynamic.items()},
        _unit_params(ref, keys),
    )
    # A column only the removed units filled (their fuel curve, say) goes
    # with them, as a build without them never has it.
    bare = [
        c
        for c in n.generators.columns
        if c not in ref.generators.columns and n.generators[c].isna().all()
    ]
    if bare:
        n.generators.drop(columns=bare, inplace=True)


def _used(n, carrier) -> bool:
    for c in n.components:
        static = c.static
        if "carrier" in static.columns and (static["carrier"] == carrier).any():
            return True
    return False


def _remove(n, names, keys) -> None:
    from services.asset_schema import provenance

    if names:
        n.remove("Generator", names)
    for g in list(_params(n)):
        if _is_unit(g, keys):
            provenance.drop(n, "Generator", g)


def _add(n, rows, dynamic: dict, params: dict) -> None:
    from services.dc_cooling_plant import _keep_bool_columns

    if rows.empty:
        return
    dtypes = n.generators.dtypes.copy()
    n.add("Generator", rows.index, **{c: rows[c] for c in rows.columns})
    _keep_bool_columns(n.generators, dtypes)
    gens = n.components["Generator"]
    for attr, df in dynamic.items():
        if not df.empty:
            gens.dynamic[attr].loc[:, df.columns] = df
    if params:
        root = n.meta.setdefault("asset_params", {}).setdefault("Generator", {})
        root.update(copy.deepcopy(params))


# ── the ledger and the finance settings ─────────────────────────────────────


def ledger(rows: list, tpl, tid: str, planning, spec, keys: list[str]) -> list:
    """``rows`` with ``keys``' assumed rows replaced by those ``spec`` offers."""
    if not keys:
        return rows
    kept = [
        r
        for r in rows
        if not (r.get("component") == "Generator" and _is_unit(r.get("entity"), keys))
    ]
    return [*kept, *tpl.candidate_ledger(tid, planning, _only(spec, keys))]


def _only(spec, keys: list[str]):
    """``spec`` with every toggle but ``keys`` off: the create helpers then
    write the entries of the units that moved and no others."""
    return spec.model_copy(update={k: None for k in KEYS if k not in keys})


def finance(cfg: dict, tpl, tid: str, planning, spec, keys: list[str]) -> dict:
    """The solver config's ``finance``/``commercial``/``finance_assumed`` with
    ``keys``' entries replaced by those ``spec`` offers; an unchanged unit's
    entries (and any edit to them) stay."""
    if not keys or not cfg.get("finance"):
        return cfg
    fin = copy.deepcopy(cfg["finance"])
    for field in ("degradation_by_asset", "depreciation_class_by_asset"):
        if isinstance(fin.get(field), dict):
            fin[field] = {a: v for a, v in fin[field].items() if not _is_unit(a, keys)}
    out = {**cfg, "finance": fin, "finance_assumed": tpl.finance_assumed(fin)}
    vf = (cfg.get("commercial") or {}).get("value_flows") or {}
    if isinstance(vf.get("asset_owners"), list):
        owners = [
            o for o in vf["asset_owners"] if not _is_unit(o.get("asset_id"), keys)
        ]
        out["commercial"] = {
            **cfg["commercial"],
            "value_flows": {**vf, "asset_owners": owners},
        }
    only = _only(spec, keys)
    return tpl._with_fuel_cell_owned(
        tpl._with_ccgt_degradation(out, tid, planning, only), tid, planning, only
    )


_CONFIG_FIELDS = ("finance", "commercial", "finance_assumed")


def config_dict(cfg) -> dict:
    """The three solver-config fields ``finance`` reads, from a SolverConfig."""
    return {
        f: copy.deepcopy(getattr(cfg, f, None))
        for f in _CONFIG_FIELDS
        if getattr(cfg, f, None) is not None
    }


def with_config(cfg, fields: dict):
    """``cfg`` (a SolverConfig) with ``fields`` from ``finance``."""
    return dataclasses.replace(
        cfg, **{f: fields.get(f) for f in _CONFIG_FIELDS if f in fields}
    )


# ── the read route ──────────────────────────────────────────────────────────


def view(tpl, spec, user_set=()) -> dict:
    """Each toggle with its value, its cost source (``{"text",
    "illustrative"}``; UX rules aj/ak: data separated by "·", no engine keys)
    and ``assumed``: off as the template left it, never stated (a create body
    that turns it on, or a patch that names it, states it)."""
    on = stated(spec)
    return {
        UNITS[k][0]: {
            "value": on[k] if on[k] is not None else False,
            "assumed": on[k] is None and k not in set(user_set),
            "cost_source": tpl.candidate_cost_source(UNITS[k][0], on[k]),
        }
        for k in KEYS
    }


# ── undo ────────────────────────────────────────────────────────────────────


def held(n, tpl) -> dict:
    """The toggles the generators on ``n`` stand for (off is None)."""
    out = {}
    for key, (unit, _) in UNITS.items():
        names = _names(n, [key])
        if not names:
            out[key] = None
        elif key == "fuel_cell_candidate":
            carrier = n.generators.at[names[0], "carrier"]
            out[key] = next(
                (k for k, v in tpl.FUEL_CELLS.items() if v["carrier"] == carrier), None
            )
        else:
            out[key] = True
    return out


def _unit_rows(rows: list, key: str) -> list:
    return sorted(
        repr(sorted(r.items()))
        for r in rows
        if r.get("component") == "Generator" and _is_unit(r.get("entity"), [key])
    )


def _unit_ids(fields: dict, key: str) -> list:
    """The asset ids of ``key``'s unit in each finance entry (values aside: an
    edit to them is the user's and stays)."""
    fin = fields.get("finance") or {}
    owners = (
        ((fields.get("commercial") or {}).get("value_flows") or {}).get("asset_owners")
    ) or []
    return [
        sorted(a for a in (fin.get(f) or {}) if _is_unit(a, [key]))
        for f in ("degradation_by_asset", "depreciation_class_by_asset")
    ] + [
        sorted(o.get("asset_id") for o in owners if _is_unit(o.get("asset_id"), [key]))
    ]


def follow_network(ctx, project_dir=None) -> str | None:
    """After an undo (GK B (99) 1): the undo stack holds the network, not the
    marker or the solver config, so each candidate's toggle, ledger rows and
    finance entries follow the generators the restored network holds; the
    business and investment cases never read a mixed state. Returns None when
    they agree (or the project has no data-centre spec), else why the marker
    was left as it is (``busy``, ``write_failed``)."""
    import logging

    from routers.projects import _eh_templates_module
    from services.adequacy.dc_backup import (
        DcBackupError,
        _meta,
        _write_meta,
        project_spec,
    )
    from services.network_lengths import active_project_dir
    from services.pypsa_service import PyPSAService
    from services.template_marker import write_lock

    n = getattr(ctx, "network", None)
    project_dir = project_dir if project_dir is not None else active_project_dir()
    tpl = _eh_templates_module()
    if n is None or project_dir is None or tpl is None:
        return None
    try:
        tid, spec, planning = project_spec(project_dir, tpl)
    except DcBackupError:
        return None
    now = held(n, tpl)
    new = spec.model_copy(update=now)
    with PyPSAService.get_solver_state_lock():
        old = ctx.solver_state.get("solver_config")
        fields = config_dict(old) if old is not None else {}
        rows = _meta(project_dir).get("ledger", [])
        keys = [
            k
            for k in KEYS
            if now[k] != stated(spec)[k]
            or _unit_rows(rows, k)
            != _unit_rows(ledger([], tpl, tid, planning, new, [k]), k)
            or _unit_ids(fields, k)
            != _unit_ids(finance(fields, tpl, tid, planning, new, [k]), k)
        ]
        if not keys:
            return None
        if old is not None:
            ctx.solver_state["solver_config"] = with_config(
                old, finance(fields, tpl, tid, planning, new, keys)
            )
        set_cfg = ctx.solver_state.get("solver_config")

    def put_back() -> None:
        # The marker stayed: the solver config goes back with it, unless a
        # later writer replaced it meanwhile.
        with PyPSAService.get_solver_state_lock():
            if ctx.solver_state.get("solver_config") is set_cfg:
                ctx.solver_state["solver_config"] = old

    try:
        with write_lock(project_dir):
            meta = _meta(project_dir)
            stored = meta["dc_load"]["spec"]
            for k in keys:
                if now[k] is None:
                    stored.pop(k, None)
                else:
                    stored[k] = now[k]
            meta["ledger"] = ledger(
                meta.get("ledger", []), tpl, tid, planning, new, keys
            )
            _write_meta(project_dir, meta)
    except TimeoutError as exc:
        put_back()
        logging.getLogger(__name__).warning("undo: candidates not restored: %s", exc)
        return "busy"
    except OSError as exc:
        put_back()
        logging.getLogger(__name__).warning("undo: candidates not restored: %s", exc)
        return "write_failed"
    return None
