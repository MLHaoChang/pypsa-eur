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


def packs(n) -> list[str]:
    """The defaults pack versions the project's priced template generators came
    from (``asset_params`` provenance), sorted. Empty when no generator says
    (deleted, every field overridden, or a project that predates provenance)."""
    found = set()
    for name, recs in _params(n).items():
        if not str(name).startswith("genset_new"):
            continue
        for rec in (recs or {}).values():
            m = _PACK_SOURCE.match(str((rec or {}).get("source") or ""))
            if m:
                found.add(m.group(1))
    return sorted(found)


def pinned_pack(n) -> str | None:
    """The one pack the project is priced from; None when none or several."""
    found = packs(n)
    return found[0] if len(found) == 1 else None


def pack_reason(pinned: str, current: str) -> str:
    """Why a candidate cannot be added, cause first (UX 52 on #2798)."""
    return (
        f"This project's costs come from defaults pack {pinned}. Candidates are priced "
        f"from defaults pack {current} only. Create a new project to study one."
    )


def _pack_problem(n, tpl) -> str | None:
    """Why a candidate cannot be added to ``n``, in words; None when it can.
    Only a project priced from exactly the current pack takes one."""
    current = tpl.TEMPLATE_PACK_VERSION
    found = packs(n)
    if len(found) == 1:
        return None if found[0] == current else pack_reason(found[0], current)
    if found:
        return (
            f"This project's costs come from several defaults packs ({', '.join(found)}). "
            f"Candidates are priced from defaults pack {current} only. "
            "Create a new project to study one."
        )
    return (
        "This project does not say which defaults pack its costs come from. "
        f"Candidates are priced from defaults pack {current} only. "
        "Create a new project to study one."
    )


def pack_view(n, tpl) -> dict:
    """The project's pack (None when the network is not open or names none)
    and whether a candidate can be added to it. A project that is not open
    reads as not usable: its pack is not known."""
    current = tpl.TEMPLATE_PACK_VERSION
    if n is None:
        return {
            "project": None,
            "current": current,
            "usable": False,
            "reason": "Open the project to change its candidates.",
        }
    reason = _pack_problem(n, tpl)
    return {
        "project": pinned_pack(n),
        "current": current,
        "usable": reason is None,
        "reason": reason,
    }


def check_pack(n, tpl, keys: list[str], new: dict) -> None:
    """Refuse turning a candidate on in a project not priced from the current
    pack (another, several, or none it names). Turning one off is allowed."""
    on = [k for k in keys if new[k] is not None]
    reason = _pack_problem(n, tpl) if on else None
    if reason:
        raise CandidateError(
            f"{LABELS[on[0]]}: {reason}", f"dc_load.{on[0]}", "dc_candidate_pack"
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


# The finance inputs typed per asset, which a changed unit takes along.
ASSET_FIELDS = (
    "degradation_by_asset",
    "depreciation_class_by_asset",
    "fuel_share_by_asset",
)


def finance(cfg: dict, tpl, tid: str, planning, spec, keys: list[str]) -> dict:
    """The solver config's ``finance``/``commercial``/``finance_assumed`` with
    ``keys``' entries replaced by those ``spec`` offers; an unchanged unit's
    entries (and any edit to them) stay."""
    if not keys or not cfg.get("finance"):
        return cfg
    fin = copy.deepcopy(cfg["finance"])
    for field in ASSET_FIELDS:
        if isinstance(fin.get(field), dict):
            fin[field] = {a: v for a, v in fin[field].items() if not _is_unit(a, keys)}
    out = {
        **cfg,
        "finance": fin,
        "finance_assumed": _assumed(tpl, fin),
    }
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


def _unit_rows(rows: list, key: str) -> list:
    return sorted(
        repr(sorted(r.items()))
        for r in rows
        if r.get("component") == "Generator" and _is_unit(r.get("entity"), [key])
    )


def snapshot_config(ctx) -> dict | None:
    """The solver config's finance fields for the undo stack (None when the
    project has no solver config): an undo puts a toggled unit's finance
    entries back as the user had them, not as the template has them."""
    from services.pypsa_service import PyPSAService

    with PyPSAService.get_solver_state_lock():
        cfg = (getattr(ctx, "solver_state", None) or {}).get("solver_config")
        return config_dict(cfg) if cfg is not None else None


class UndoRefused(Exception):
    """The candidates' marker rows could not be put back; nothing was."""


def _ordered(then: dict, now: dict) -> dict:
    """``now`` in the order ``then`` had its keys (others after), so putting a
    unit's entries back leaves the stored file as it was."""
    order = {k: i for i, k in enumerate(then)}
    return dict(sorted(now.items(), key=lambda kv: order.get(kv[0], len(order))))


def _assumed(tpl, fin: dict) -> dict:
    """``tpl.finance_assumed(fin)`` with every key sorted, the order the
    shipped files and a stored project hold (GK B (100) 4: the save is
    unsorted, so a rebuilt record must not change the file's bytes)."""
    import json

    return json.loads(json.dumps(tpl.finance_assumed(fin), sort_keys=True))


def _put_back(fields: dict, then: dict, keys: list[str]) -> dict:
    """``fields`` with ``keys``' finance entries as ``then`` (the config at the
    undo step) held them; every other entry stays as it is now."""
    out = copy.deepcopy(fields)
    fin, was = out.get("finance"), then.get("finance") or {}
    if isinstance(fin, dict):
        for f in ASSET_FIELDS:
            now = fin.get(f)
            if not isinstance(now, dict):
                if not was.get(f):
                    continue
                now = {}  # an empty fuel share map is not stored
            kept = {a: v for a, v in now.items() if not _is_unit(a, keys)}
            kept.update(
                {a: v for a, v in (was.get(f) or {}).items() if _is_unit(a, keys)}
            )
            fin[f] = _ordered(was.get(f) or {}, kept)
    vf = (out.get("commercial") or {}).get("value_flows") or {}
    owners = vf.get("asset_owners")
    if isinstance(owners, list):
        then_vf = (then.get("commercial") or {}).get("value_flows") or {}
        then_owners = then_vf.get("asset_owners") or []
        kept = [o for o in owners if not _is_unit(o.get("asset_id"), keys)]
        kept += [o for o in then_owners if _is_unit(o.get("asset_id"), keys)]
        order = {o.get("asset_id"): i for i, o in enumerate(then_owners)}
        vf["asset_owners"] = sorted(
            kept, key=lambda o: order.get(o.get("asset_id"), len(order))
        )
    return out


class UndoPlan:
    """The candidate keys an undo changes: their stored toggle and ledger rows
    are already back; ``finish`` puts the finance entries back, ``rollback``
    puts the marker as it was when the network could not be restored."""

    def __init__(self, project_dir, keys, before, then, tpl):
        self.project_dir, self.keys, self.before = project_dir, keys, before
        self.then, self.tpl = then, tpl

    def finish(self, ctx) -> None:
        from services.pypsa_service import PyPSAService

        with PyPSAService.get_solver_state_lock():
            old = ctx.solver_state.get("solver_config")
            if old is None:
                return
            fields = config_dict(old)
            if self.then is not None:
                fields = _put_back(fields, self.then, self.keys)
            else:  # no snapshot of the config: the template's entries
                from services.adequacy.dc_backup import project_spec

                tid, spec, planning = project_spec(self.project_dir, self.tpl)
                fields = finance(fields, self.tpl, tid, planning, spec, self.keys)
            fin = fields.get("finance")
            if isinstance(fin, dict):
                fields["finance_assumed"] = _assumed(self.tpl, fin)
            ctx.solver_state["solver_config"] = with_config(old, fields)

    def rollback(self) -> None:
        from services.adequacy.dc_backup import _write_meta
        from services.template_marker import write_lock

        try:
            with write_lock(self.project_dir):
                _write_meta(self.project_dir, self.before)
        except (OSError, TimeoutError):
            import logging

            logging.getLogger(__name__).warning(
                "undo: candidates' marker rows not put back", exc_info=True
            )


def _refuse_if_unreadable(project_dir, was_spec: dict) -> None:
    """The marker read gave no metadata. That is "no data-centre spec" only when
    there is no marker; a marker that exists (or is inherited) but does not
    parse leaves the candidates unchecked. The undo is refused when a candidate
    could be at stake: the step's spec names one, or the network holds a
    candidate unit now. An undo that touches no candidate keeps its established
    reading (``template_meta`` unreadable)."""
    from services import template_marker as tm
    from services.pypsa_service import PyPSAService

    if not (tm.own_path(project_dir).exists() or tm.inherits(project_dir)):
        return
    n = PyPSAService.get_network()
    held_now = n is not None and any(_names(n, [k]) for k in KEYS)
    if held_now or any(was_spec.get(k) is not None for k in KEYS):
        raise UndoRefused(
            "Nothing was undone: the project's template file could not be read. "
            "Try again."
        )


def undo_plan(entry: dict, project_dir=None) -> UndoPlan | None:
    """Before an undo restores the network (GK B (100) 1): put each candidate
    whose stored toggle or ledger rows differ from the undo step's marker back
    as the step held them, in one marker write. Raises ``UndoRefused`` (nothing
    written) when the marker cannot be written, so the caller keeps the step.
    None when no candidate differs or the project has no data-centre spec."""
    import json

    from routers.projects import _eh_templates_module
    from services.adequacy.dc_backup import DcBackupError, _meta, _write_meta
    from services.network_lengths import active_project_dir
    from services.template_marker import write_lock

    project_dir = project_dir if project_dir is not None else active_project_dir()
    tpl = _eh_templates_module()
    raw = entry.get("template_meta")
    if raw is None or project_dir is None or tpl is None:
        return None
    try:
        was = json.loads(raw.decode("utf-8"))
        was_spec = was["dc_load"]["spec"]
        was_rows = was.get("ledger", [])
        if not isinstance(was_spec, dict) or not isinstance(was_rows, list):
            return None
    except (UnicodeDecodeError, ValueError, KeyError, TypeError):
        return None

    def differing(meta) -> list[str]:
        stored, rows = meta["dc_load"]["spec"], meta.get("ledger", [])
        return [
            k
            for k in KEYS
            if stored.get(k) != was_spec.get(k)
            or _unit_rows(rows, k) != _unit_rows(was_rows, k)
        ]

    # An undo that leaves the candidates alone never takes the marker lock.
    try:
        if not differing(_meta(project_dir)):
            return None
    except DcBackupError:
        _refuse_if_unreadable(project_dir, was_spec)
        return None
    except (OSError, KeyError, TypeError, ValueError):
        pass  # not a clean read: the locked path below decides, and refuses
    try:
        with write_lock(project_dir):
            meta = _meta(project_dir)
            stored = meta["dc_load"]["spec"]
            rows = meta.get("ledger", [])
            keys = differing(meta)
            if not keys:
                return None
            before = copy.deepcopy(meta)
            for k in keys:
                if k in was_spec:
                    stored[k] = was_spec[k]
                else:
                    stored.pop(k, None)
            meta["ledger"] = [
                r
                for r in rows
                if not (
                    r.get("component") == "Generator"
                    and _is_unit(r.get("entity"), keys)
                )
            ] + [
                r
                for r in was_rows
                if r.get("component") == "Generator" and _is_unit(r.get("entity"), keys)
            ]
            _write_meta(project_dir, meta)
    except DcBackupError:
        _refuse_if_unreadable(project_dir, was_spec)
        return None
    except (OSError, TimeoutError) as exc:
        raise UndoRefused(
            "Nothing was undone: the project's files could not be written. Try again."
        ) from exc
    return UndoPlan(project_dir, keys, before, entry.get("candidate_config"), tpl)
