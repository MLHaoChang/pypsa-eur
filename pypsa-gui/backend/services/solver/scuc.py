"""Generator-contingency SCUC (DC study chain 22).

A security-constrained unit commitment on the committable fleet, alongside the branch-only SCLOPF. For each
credible contingency ``k`` (the loss of one generator, battery or grid import) and each snapshot ``t``:

    Σ_{j ≠ k} r_j(t) ≥ loss_k(t) + R_op(t)

- ``loss_k(t)`` is the lost element's own output variable, so an extendable element is lost at its solved size:
  ``Generator-p`` for a generator, ``StorageUnit-p_dispatch`` for a battery (a charging battery's loss sheds load
  and is not a supply loss), and what a Link gives to electric buses, ``Link-p × efficiency`` summed over those
  ports, for a grid import or a unit built as a Link. Only what it gives counts: an exporting import link has ``p < 0``, its row has a negative right-hand side and binds nothing.
- ``R_op(t)`` is the operating-reserve requirement (`operating_reserve`: ``a·load + b·PV + c·wind``) when that
  reserve is on, else 0, so one unit of headroom never satisfies both rows (GK A S1).
- ``r_j(t) ≥ 0`` is the post-contingency response of responder ``j``, which never includes ``k`` itself:
  - a dispatchable Generator (`operating_reserve.assets`): its headroom in the forms the operating reserve uses,
    per unit: committed ``status·p_nom·avail − p``; extendable ``p_nom·avail − p``; fixed ``p_nom·avail − p``;
    committable and extendable with a finite ``p_nom_max``: both ``p_nom·avail − p`` and
    ``status·p_nom_max·avail − p``; committable and extendable without one holds none, with the same warning.
    A unit with a finite ``ramp_limit_up`` (per unit of p_nom per snapshot, as PyPSA reads it) also gets
    ``r ≤ (status·)p_nom·ramp_limit_up·T/Δ``, with ``T`` the response time and ``Δ`` the snapshot length in
    minutes, taken from the snapshot spacing (its most common step), never assumed hourly.
  - a StorageUnit the operating reserve counts (electrical bus; with DC 04, a battery whose role takes reserve):
    the power it could still add, cancelling its charge included, capped by its stored energy, in the reserve's
    three forms, and sustained over the spinning product's duration, ``D_spin·r − min(D_spin, w(t))·p_store(t) ≤ η_d·soc(t)`` (chain 23;
    ``reserve_spinning_duration_min``, assumed 60 min).

With the fast reserve product on (chain 23), each unit's own fast holding (a ramped generator's or a battery's
fast variable in `operating_reserve`) is bounded by its response here, ``fast_j ≤ r_j`` (row
``scuc_contingency-fast-within-*``), so the MW that cover a loss are never also the fast MW.

``T`` is ``scuc_response_min`` (default 10 minutes: the post-contingency response window as the SAGC (May 2026)
frames frequency containment, used here generically). The contingency list ``scuc_contingencies`` is editable:
component names (Generator, StorageUnit or Link). Empty means the automatic list:

- every committable Generator on an electric bus, and every committable Link that turns a fuel or another energy into
  electricity (a fuel cell, a turbine); every responding battery StorageUnit (carrier names a battery or BESS). Each
  only when it has or can get a size: the largest one may stay off, or stand in another period, and then says nothing
  about the loss of those that run (E1-52). A bus whose carrier the app doesn't know counts as electric here;
- every grid-import Link (``eh_role == "grid_import"``). What stands behind one is on no list and holds no response
  (`operating_reserve.behind_imports`): the site loses no more by it than the import.

A loss is the whole output of one row of the network, or one module that runs of an on/off plant of modules (its other
modules respond); a string of single units is one loss each. The module counts at what it gives
(`module_shares`). In a plan over several periods a part has its rows in the periods it is in service.

``not_covered`` names everything else that can give power to the site: units without on/off decisions, storage that
holds no reserve, the link that discharges a battery built as a Store, a Store on an electric bus. A part
that is switched off is on neither list: its loss is no loss. One that the user named gets a note.

A name that is not exactly one Generator, StorageUnit or Link, or a response time that is not a positive finite
number, is refused before any build (`issues`, `ValidationRefused`). Each LP build appends a record to
``n.meta["scuc"]["builds"]`` (one per LP build: one per rolling window; the rolling run's reference solve works on a copy and is not recorded) with its row count, build time
and solve time in seconds, so the runtime of every window is reported.
"""

from __future__ import annotations

import functools
import math
import time
from typing import Any, NamedTuple

import numpy as np
import pandas as pd
import xarray as xr

from services.adequacy.slack import LOST_SLACK_PREFIX, slack_generator_mask
from services.carrier_kind import (
    BATTERY,
    carrier_kind,
    electric_buses,
    power_buses,
)
from services.solver import cover_start, module_shares, module_stages
from services.solver.bess_roles import is_battery
from services.solver.operating_reserve import (
    FAST_RAMPED,
    FAST_STORAGE,
    _active,
    _avail,
    _dense,
    _load_mw,
    _sustain_bound,
    assets,
    behind_imports,
    by_module,
    grid_imports,
    hold_in_time,
    in_service,
    most,
    on_size,
    products_of,
    refusal,
    shares_of,
)
from services.solver.operational import _get
from services.solver.renewable_fraction import (
    _two_way_withdrawers,
    _withdrawing_generators,
    classify,
)
from services.solver.runtime import _safe_log

ROW = "scuc_contingency"
LABEL = "Generator-contingency SCUC"
META_KEY = "scuc"
DEFAULT_RESPONSE_MIN = 10.0
_AUX_G = "SCUC-response-generator"
_AUX_S = "SCUC-response-storage"
_AUX_L = "SCUC-import-loss"
_AUX_T = "SCUC-spare"
# How a refusal names each component: words, never class names.
_WORDS = {"Generator": "a unit", "StorageUnit": "a battery", "Link": "a grid link"}
_COMPONENTS = (
    ("Generator", "generators"),
    ("StorageUnit", "storage_units"),
    ("Link", "links"),
)


def enabled(cfg) -> bool:
    return bool(_get(cfg, "scuc", False))


def response_min(cfg) -> float:
    v = _get(cfg, "scuc_response_min", None)
    return DEFAULT_RESPONSE_MIN if v is None else float(v)


# ── the contingency list ────────────────────────────────────────────────────


def _size(df, name) -> float:
    """``p_nom_max`` when extendable and finite, else ``p_nom`` (GK A S3)."""
    if bool(df.at[name, "p_nom_extendable"]):
        big = float(df.at[name, "p_nom_max"])
        if math.isfinite(big):
            return big
    return float(df.at[name, "p_nom"])


def _largest(df, names) -> list[str]:
    if not names:
        return []
    sizes = {x: _size(df, x) for x in names}
    top = max(sizes.values())
    return sorted(x for x in names if sizes[x] == top and top > 0)


def _can_run(df, name, size="p_nom") -> bool:
    """Whether the part has a size, or can get one."""
    col = f"{size}_max" if bool(df.at[name, f"{size}_extendable"]) else size
    return float(df.at[name, col]) > 0


def _batteries(n, units) -> list[str]:
    return [str(s) for s in units.index if is_battery(units.at[s, "carrier"])]


def _ports(n, name: str, elec: set[str]) -> list[str]:
    """The efficiency columns of the Link's outputs on electric buses."""
    links = n.links
    imports = grid_imports(links)
    ends = [
        c
        for c in links.columns
        if c.startswith("bus") and c[3:].isdigit() and c != "bus0"
    ]
    return [
        "efficiency" if c == "bus1" else f"efficiency{c[3:]}"
        for c in ends
        if str(links.at[name, c]) in elec or (c == "bus1" and name in imports)
    ]


def module_response(n, cfg) -> bool:
    """Whether a run before issue 33 credited a plant of modules with too much response, or lost it as a whole
    (`solve_rules`)."""
    if not enabled(cfg) and shares_of(cfg) is None:
        return False
    gens = n.generators
    size = by_module(gens, assets(n)["dispatchable"])
    whole = gens.loc[size.index, "p_nom"].where(
        ~gens.loc[size.index, "p_nom_extendable"].astype(bool)
    )
    return bool((size != whole).any()) or (
        enabled(cfg) and any(x in _modules(n, c) for c, x in contingencies(n, cfg))
    )


def supply_links(n) -> list[str]:
    """The Links in service that turn a fuel or another energy into electricity, or discharge a battery built as a
    Store: they give power to an electric bus and take none. A grid import is not one of them."""
    links = in_service(n, "Link")
    elec, power = electric_buses(n), power_buses(n)
    fed = set(
        classify(n)["source_links"]
    )  # from a fuel bus that doesn't say what it carries
    imports = set(grid_imports(links))
    out = []
    for name in sorted(map(str, links.index)):
        if name in imports or not _can_run(links, name):
            continue
        ports = _ports(n, name, power)
        bus0 = str(links.at[name, "bus0"])
        if ports:  # not a feeder between two electric buses
            gives = bus0 not in elec or name in fed
            gives = gives and sum(most(n, "Link", name, p) for p in ports) > 0
        else:  # one link for both directions, drawn from the site
            gives = bus0 in power and most(n, "Link", name, "p_min_pu", least=True) < 0
        if gives:
            out.append(name)
    return out


def _on_off(df) -> pd.Index:
    return df.index[df["committable"].astype(bool)]


def auto_contingencies(n) -> list[tuple[str, str]]:
    """``(component, name)`` of the automatic list (module docstring)."""
    gens, units, links = (
        in_service(n, c) for c in ("Generator", "StorageUnit", "Link")
    )
    site = power_buses(n) - behind_imports(n)
    responding = set(assets(n)["storage_units"])
    on_off = set(_on_off(links))
    return [
        *(
            ("Generator", str(g))
            for g in sorted(_on_off(gens))
            if str(gens.at[g, "bus"]) in site and _can_run(gens, g)
        ),
        *(
            ("StorageUnit", s)
            for s in sorted(_batteries(n, units))
            if s in responding and _can_run(units, s)
        ),
        *(("Link", x) for x in supply_links(n) if x in on_off and _joins(n, x, site)),
        *(("Link", x) for x in grid_imports(links)),
    ]


def _joins(n, link: str, buses: set[str]) -> bool:
    """Whether the Link has a port on one of ``buses``."""
    cols = [c for c in n.links.columns if c.startswith("bus") and c[3:].isdigit()]
    return any(str(n.links.at[link, c]) in buses for c in cols)


def not_covered(n) -> list[tuple[str, str]]:
    """``(component, name)`` of everything else that can give power to the site (module docstring). A supply behind a
    grid import is not named: the import is on the list."""
    gens, units, stores = (
        in_service(n, c) for c in ("Generator", "StorageUnit", "Store")
    )
    fuel = set(n.links.loc[classify(n)["source_links"], "bus0"].astype(str))
    site = power_buses(n) - behind_imports(n) - fuel
    slack = slack_generator_mask(n.generators)
    draws = set(_withdrawing_generators(n))
    draws -= set(_two_way_withdrawers(n, draws))
    named = [
        *(
            ("Generator", str(g))
            for g in sorted(gens.index)
            if str(gens.at[g, "bus"]) in site
            and g not in draws
            and not slack[g]
            and not str(g).startswith(LOST_SLACK_PREFIX)
            and _can_run(gens, g)
        ),
        *(
            ("StorageUnit", str(s))
            for s in sorted(units.index)
            if str(units.at[s, "bus"]) in site and _can_run(units, s)
        ),
        *(
            ("Store", str(s))
            for s in sorted(stores.index)
            if str(stores.at[s, "bus"]) in site and _can_run(stores, s, "e_nom")
        ),
        *(("Link", x) for x in supply_links(n) if _joins(n, x, site)),
    ]
    listed = set(auto_contingencies(n))
    return [x for x in named if x not in listed]


#: The noun the page puts before a part's name; `_nouns` says where a part has another one.
KIND = {"Generator": "Unit", "StorageUnit": "Battery", "Link": "Grid link"}
#: The noun of a loss that is one module of a plant.
MODULE = "One module of"


def _nouns(n, parts) -> list[str]:
    """The noun of each part: a fuel cell built as a Link is a unit, pumped storage no battery."""
    supply = set(supply_links(n))

    def noun(comp, name):
        if comp == "Store":
            return "Energy store"
        if comp == "StorageUnit" and not is_battery(
            n.storage_units.at[name, "carrier"]
        ):
            return "Storage"
        if comp != "Link" or name not in supply:
            return KIND[comp]
        link = n.links.loc[name]
        carriers = [
            link["carrier"],
            *(n.buses["carrier"].get(link[b]) for b in ("bus0", "bus1")),
        ]
        return (
            "Battery" if any(carrier_kind(c) == BATTERY for c in carriers) else "Unit"
        )

    return [noun(comp, name) for comp, name in parts]


def other_storage(n) -> list[str]:
    """The StorageUnits that are no battery (pumped storage), which the picker calls Storage."""
    batteries = _batteries(n, n.storage_units)
    return sorted(set(map(str, n.storage_units.index)).difference(batteries))


def pickable_links(n) -> list[dict[str, str]]:
    """The Links the picker of Losses to cover offers, each with its noun."""
    parts = [
        ("Link", x) for x in [*supply_links(n), *grid_imports(in_service(n, "Link"))]
    ]
    return [
        {"kind": kind, "name": x}
        for kind, (_, x) in zip(_nouns(n, parts), parts, strict=True)
    ]


def cover_grew(n, cfg) -> bool:
    """Whether a run before E1-52 covered other losses (`solve_rules`): its automatic list held the `_largest` on/off
    generator and battery, and it read a Link's first output only, electric or not."""
    if not enabled(cfg):
        return False
    listed = contingencies(n, cfg)
    power = power_buses(n)
    if any(c == "Link" and _ports(n, x, power) != ["efficiency"] for c, x in listed):
        return True
    if _get(cfg, "scuc_contingencies", None):
        return False
    gens = in_service(n, "Generator")
    batteries = [x for c, x in listed if c == "StorageUnit"]
    before = {
        *(("Generator", str(g)) for g in _largest(gens, list(_on_off(gens)))),
        *(("StorageUnit", s) for s in _largest(n.storage_units, batteries)),
        *(("Link", x) for x in grid_imports(in_service(n, "Link"))),
    }
    return before != set(listed)


def issues(n, cfg) -> list[tuple[str, str, str, str]]:
    """``(severity, code, name, message)`` for a SCUC run; empty when SCUC is off."""
    if not enabled(cfg):
        return []
    out = []
    try:
        t = response_min(cfg)
    except (TypeError, ValueError):
        t = float("nan")
    if not (math.isfinite(t) and t > 0):
        now = f"it is {t:g} now" if math.isfinite(t) else "it is not a number now"
        out.append(
            (
                "error",
                "scuc_response_time",
                "",
                f"Response time: enter a positive number of minutes ({now}).",
            )
        )
    if (why := refusal(n, cfg)) and assets(n)["loads"]:
        out.append(("error", "scuc_nothing_covers_a_loss", "", f"{LABEL}: {why}"))
    gone = _removed(n)
    for name in _get(cfg, "scuc_contingencies", None) or []:
        hits = [c for c, attr in _COMPONENTS if str(name) in getattr(n, attr).index]
        if not hits and str(name) in gone:
            continue  # removed by the fork's mix: not built, so not a loss to cover (GK A R2)
        if not hits:
            msg = (
                f"Losses to cover: \u201c{name}\u201d is not a unit, battery or grid link of this network. "
                "Correct the name or remove it."
            )
        elif len(hits) > 1:
            words = [_WORDS[c] for c in hits]
            both = ", ".join(words[:-1]) + " and " + words[-1]
            msg = f"Losses to cover: \u201c{name}\u201d names both {both}. Rename one of them."
        elif str(name) not in in_service(n, hits[0]).index:
            msg = (
                f"Losses to cover: \u201c{name}\u201d is switched off, so the run doesn't cover its loss. "
                "Switch it on or remove it from the list."
            )
            out.append(("warning", "scuc_contingency_switched_off", str(name), msg))
            continue
        else:
            continue
        out.append(("error", "scuc_contingency_unknown", str(name), msg))
    return out


def _removed(n) -> frozenset[str]:
    """The names the fork's mix removed from ``n`` (``mix.removed_names``); empty on any other network."""
    from services.study_chain.mix import removed_names

    return removed_names(n)


def contingencies(n, cfg) -> list[tuple[str, str]]:
    """The edited list when one is set, else the automatic list. Call `issues` first."""
    named = [str(x) for x in (_get(cfg, "scuc_contingencies", None) or [])]
    if not named:
        return auto_contingencies(n)
    out = []
    gone = _removed(n)
    for name in dict.fromkeys(named):
        if name in gone:
            continue
        comp = next(c for c, attr in _COMPONENTS if name in getattr(n, attr).index)
        if name in in_service(n, comp).index:
            out.append((comp, name))
    return out


# ── the snapshot length ─────────────────────────────────────────────────────


def snapshot_minutes(n, sns) -> float:
    """The snapshot length in minutes: the most common step between consecutive timestamps (a gap between
    representative days is not a step); with one snapshot or snapshots that are not timestamps, the first
    generator weighting in hours (60 minutes when it is not positive)."""
    times = sns.get_level_values(-1) if isinstance(sns, pd.MultiIndex) else sns
    if isinstance(times, pd.DatetimeIndex):
        # The most common step: a MultiIndex's jump back at each period, or a gap between days, is rarer.
        steps = pd.Series(times).diff().dropna()
        if len(steps):
            return float(steps.mode().iloc[0] / pd.Timedelta(minutes=1))
    w = float(n.snapshot_weightings["generators"].reindex(sns).astype(float).iloc[0])
    return w * 60.0 if w > 0 else 60.0


# ── the rows ────────────────────────────────────────────────────────────────


def _wrap_with_scuc(network, user_fn, cfg, log_queue=None):
    """Chain the contingency rows after ``user_fn``; ``user_fn`` unchanged when SCUC is off. Refuses an invalid
    contingency list or response time before any build."""
    if not enabled(cfg):
        if isinstance(network.meta, dict):
            network.meta.pop(META_KEY, None)  # no stale record from an earlier run
        return user_fn
    found = issues(network, cfg)
    bad = [i for i in found if i[0] == "error"]
    if bad:
        from services.solver.runtime import ValidationRefused
        from services.validation_service import Issue

        raise ValidationRefused(
            "in the SCUC settings",
            [
                Issue(severity=s, code=c, component_class="", name=nm, message=msg)
                for s, c, nm, msg in bad
            ],
        )
    for *_, msg in found:
        _safe_log(log_queue, f"{LABEL}: WARNING {msg}")
    t = response_min(cfg)
    listed = contingencies(network, cfg)
    unbuilt = [
        x
        for x in dict.fromkeys(map(str, _get(cfg, "scuc_contingencies", None) or []))
        if x in _removed(network)
    ]
    if unbuilt:
        from services.study_chain.mix import said

        _safe_log(log_queue, f"{LABEL}: losses to cover {said(network, unbuilt)}.")
    shares = shares_of(cfg)
    duration_h = products_of(cfg)[0].duration_h
    network.meta[META_KEY] = {
        "response_min": t,
        # The spinning duration a battery's response is sustained for (its sustain row), read even with the
        # operating reserve off; recorded so the run states what it used.
        "spinning_duration_min": duration_h * 60.0,
        "contingencies": [
            part | {"kind": MODULE}
            if part["name"] in _modules(network, part["component"])
            else part
            for part in _record(network, listed)
        ],
        # Only where the run chose the list itself: a named list is the user's own choice.
        "not_covered": []
        if _get(cfg, "scuc_contingencies", None)
        else _record(network, not_covered(network)),
        "builds": [],
    }

    def wrapped(n, snapshots):
        if user_fn is not None:
            user_fn(n, snapshots)
        _close_last(n)
        t0 = time.perf_counter()
        rows = add_rows(n, snapshots, listed, t, shares, log_queue, duration_h)
        now = time.perf_counter()
        n.meta[META_KEY]["builds"].append(
            {
                "window": _window_index(),
                "snapshots": len(snapshots),
                "rows": rows,
                "build_s": round(now - t0, 6),
                "solve_s": None,
                "_built_at": now,
            }
        )

    return wrapped


def _record(n, parts) -> list[dict[str, str]]:
    return [
        {"component": c, "name": x} | ({} if kind == KIND.get(c) else {"kind": kind})
        for kind, (c, x) in zip(_nouns(n, parts), parts, strict=True)
    ]


def _window_index():
    """The rolling window being built (`operational._WINDOW`), else None (a full-horizon or reference build)."""
    from services.solver.operational import _WINDOW

    w = _WINDOW.get()
    return int(w["index"]) if isinstance(w, dict) else None


def _close_last(n) -> None:
    """Stamp the solve time of the previous build: the time from its build's end to now."""
    builds = n.meta[META_KEY]["builds"]
    if not builds:
        return
    last = builds[-1]
    if "_built_at" in last:  # still open: its solve time is not stamped yet
        last["solve_s"] = round(time.perf_counter() - last.pop("_built_at"), 6)


def finish(n) -> dict[str, Any] | None:
    """After the solve: stamp the last build's solve time and return the record (None when SCUC was off)."""
    rec = n.meta.get(META_KEY) if isinstance(n.meta, dict) else None
    if not isinstance(rec, dict):
        return None
    _close_last(n)
    builds = rec[
        "builds"
    ]  # every build but the last was closed by the next one, the last just now
    rec["build_s"] = round(sum(b["build_s"] for b in builds), 6)
    rec["solve_s"] = round(sum(b["solve_s"] for b in builds), 6)
    return rec


def add_rows(
    n, snapshots, listed, response, shares, log_queue=None, duration_h=None
) -> int:
    """Add one row per contingency and snapshot; returns the number of rows added."""
    m = n.model
    gvar = m.variables["Generator-p"] if "Generator-p" in m.variables else None
    svar = (
        m.variables["StorageUnit-p_dispatch"]
        if "StorageUnit-p_dispatch" in m.variables
        else None
    )
    lvar = m.variables["Link-p"] if "Link-p" in m.variables else None
    if not listed:
        _safe_log(log_queue, f"{LABEL}: no contingency to cover; no row ({ROW}) added.")
        return 0
    # A listed element has its output variable in the LP (`issues` checked each name), so one exists.
    ref = next(v for v in (gvar, svar, lvar) if v is not None)
    coord = ref.coords["snapshot"]
    sns = coord.to_index()

    def da(frame: pd.DataFrame, names):
        return xr.DataArray(
            frame[names].to_numpy(dtype=float),
            dims=["snapshot", "name"],
            coords={"snapshot": coord, "name": names},
        )

    def series(s: pd.Series):
        return xr.DataArray(
            s.reindex(sns).to_numpy(dtype=float),
            dims=["snapshot"],
            coords={"snapshot": coord},
        )

    def names_in(var, wanted):
        return [x for x in wanted if var is not None and x in var.indexes["name"]]

    sel = assets(n)
    ramp_factor = response / snapshot_minutes(n, sns)
    # (component, name) → its r_j(t) variable slice: a Generator and a StorageUnit may share a name.
    responders: dict[tuple[str, str], Any] = {}

    # Generators: per-unit headroom in the operating reserve's forms, plus the response-time ramp cap.
    gens = n.generators
    disp = names_in(gvar, sel["dispatchable"])
    stat = (
        m.variables["Generator-status"] if "Generator-status" in m.variables else None
    )
    gext = m.variables["Generator-p_nom"] if "Generator-p_nom" in m.variables else None
    ext_names = set(names_in(gext, disp)) - set(by_module(gens, disp).index)
    committed = [g for g in names_in(stat, disp) if g not in ext_names]
    both = [g for g in names_in(stat, disp) if g in ext_names]
    extendable = [g for g in disp if g in ext_names and g not in set(both)]
    fixed = [g for g in disp if g not in set(committed) | ext_names]
    big = gens.loc[both, "p_nom_max"].astype(float) if both else pd.Series(dtype=float)
    unbounded = [g for g in both if not math.isfinite(big[g])]
    if unbounded:
        _safe_log(
            log_queue,
            f"{LABEL}: WARNING committable and extendable generator(s) {', '.join(unbounded)} have no finite "
            "p_nom_max, so they hold no reserve here.",
        )
    bounded = [g for g in both if g not in unbounded]
    holders = [g for g in disp if g not in set(unbounded)]
    if holders:
        avail = _avail(n, "Generator", sns, holders)
        r = m.add_variables(
            lower=0.0, coords=[sns, pd.Index(holders, name="name")], name=_AUX_G
        )
        p = gvar.sel(name=holders)
        ramp = gens.loc[holders, "ramp_limit_up"].astype(float)
        ramped = [g for g in holders if math.isfinite(ramp[g])]
        # An inactive unit's headroom rows already hold its r at 0, so the ramp cap needs no activity factor.
        rf = pd.DataFrame({g: ramp_factor * ramp[g] for g in ramped}, index=sns)

        def rows(group, rhs_var, coef: pd.DataFrame, tag):
            m.add_constraints(
                r.sel(name=group)
                + p.sel(name=group)
                - rhs_var.sel(name=group) * da(coef, group)
                <= 0,
                name=f"{_AUX_G}-{tag}",
            )

        if committed:
            rows(
                committed,
                stat,
                avail[committed].mul(on_size(gens, committed)),
                "status",
            )
        if extendable:
            rows(extendable, gext, avail, "capacity")
        if bounded:
            rows(bounded, gext, avail, "capacity-committable")
            rows(bounded, stat, avail[bounded].mul(big[bounded]), "status-committable")
        if fixed:
            m.add_constraints(
                r.sel(name=fixed) + p.sel(name=fixed)
                <= da(avail[fixed].mul(gens.loc[fixed, "p_nom"]), fixed),
                name=f"{_AUX_G}-fixed",
            )
        for group, var, size, tag in (
            (
                [g for g in ramped if g in set(committed)],
                stat,
                on_size(gens, committed),
                "ramp-status",
            ),
            (
                [g for g in ramped if g in set(extendable) | set(bounded)],
                gext,
                None,
                "ramp-capacity",
            ),
        ):
            if group:
                coef = rf[group] if size is None else rf[group].mul(size[group])
                m.add_constraints(
                    r.sel(name=group) - var.sel(name=group) * da(coef, group) <= 0,
                    name=f"{_AUX_G}-{tag}",
                )
        ramp_fixed = [g for g in ramped if g in set(fixed)]
        if ramp_fixed:
            m.add_constraints(
                r.sel(name=ramp_fixed)
                <= da(rf[ramp_fixed].mul(gens.loc[ramp_fixed, "p_nom"]), ramp_fixed),
                name=f"{_AUX_G}-ramp-fixed",
            )
        for g in holders:
            responders[("Generator", g)] = r.sel(name=g)
        hold_in_time(
            n,
            sns,
            [
                g
                for g in ramped
                if g in set(committed) and ("Generator", g) not in listed
            ],
            r,
            rf,
            _AUX_G,
        )

    # Storage: the operating reserve's three forms (power, energy, cancelled charge).
    sus = names_in(svar, sel["storage_units"])
    if sus:
        su = n.storage_units
        rs = m.add_variables(
            lower=0.0, coords=[sns, pd.Index(sus, name="name")], name=_AUX_S
        )
        pdis = svar.sel(name=sus)
        pst = m.variables["StorageUnit-p_store"].sel(name=sus)
        soc = m.variables["StorageUnit-state_of_charge"].sel(name=sus)
        su_avail = _avail(n, "StorageUnit", sns, sus)
        sext = (
            m.variables["StorageUnit-p_nom"]
            if "StorageUnit-p_nom" in m.variables
            else None
        )
        ext = names_in(sext, sus)
        fix = [s for s in sus if s not in ext]
        power = rs + pdis - pst
        if fix:
            m.add_constraints(
                power.sel(name=fix) <= da(su_avail[fix].mul(su.loc[fix, "p_nom"]), fix),
                name=f"{_AUX_S}-power-fixed",
            )
        if ext:
            m.add_constraints(
                power.sel(name=ext) - sext.sel(name=ext) * da(su_avail, ext) <= 0,
                name=f"{_AUX_S}-power-ext",
            )
        w = n.snapshot_weightings["stores"].reindex(sns).astype(float)
        eta_d = su.loc[sus, "efficiency_dispatch"].astype(float)
        eta_s = su.loc[sus, "efficiency_store"].astype(float)
        soc_coef = pd.DataFrame(
            {s: eta_d[s] / w.where(w > 0, np.inf) for s in sus}, index=sns
        )
        store_coef = pd.DataFrame(
            {s: 1.0 - eta_d[s] * eta_s[s] for s in sus}, index=sns
        )
        m.add_constraints(
            rs - pst * da(store_coef, sus) - soc * da(soc_coef, sus) <= 0,
            name=f"{_AUX_S}-energy",
        )
        cancel_coef = pd.DataFrame({s: w * eta_s[s] for s in sus}, index=sns)
        m.add_constraints(
            rs * da(cancel_coef, sus) - soc <= 0, name=f"{_AUX_S}-energy-cancel"
        )
        # Sustained over the spinning product's duration, as the operating reserve's battery (chain 23, Q3).
        _sustain_bound(
            m,
            rs,
            pst,
            soc,
            eta_d,
            products_of({})[0].duration_h if duration_h is None else duration_h,
            w,
            sus,
            f"{_AUX_S}-duration",
        )
        for s in sus:
            responders[("StorageUnit", s)] = rs.sel(name=s)

    # The fast product (chain 23) is a part of R_op: a unit's fast holding stays within its response here, so the
    # MW that cover the loss are never also the fast MW (GK A R3; `operating_reserve` docstring).
    for var, comp in ((FAST_RAMPED, "Generator"), (FAST_STORAGE, "StorageUnit")):
        if var not in m.variables:
            continue
        fv = m.variables[var]
        names = [x for x in fv.indexes["name"] if (comp, x) in responders]
        if names:
            r_all = _AUX_G if comp == "Generator" else _AUX_S
            m.add_constraints(
                fv.sel(name=names) - m.variables[r_all].sel(name=names) <= 0,
                name=f"{ROW}-fast-within-{comp}",
            )

    # R_op(t): the operating-reserve requirement, so the same headroom never satisfies both rows (GK A S1).
    req_const = pd.Series(0.0, index=sns)
    req_var = None
    if shares is not None:
        a, b, c = shares
        req_const = a * _load_mw(n, sel["loads"], sns)
        for share, group in (
            (b, names_in(gvar, sel["pv"])),
            (c, names_in(gvar, sel["wind"])),
        ):
            if share and group:
                term = share * gvar.sel(name=group).sum("name")
                req_var = term if req_var is None else req_var + term

    # What the whole fleet can still add beyond R_op, as one variable: each loss's row then has three terms, however
    # many units there are.
    spare = m.add_variables(coords=[sns], name=_AUX_T)
    held = spare
    for v in responders.values():
        held = held - v
    if req_var is not None:
        held = held + req_var
    m.add_constraints(held == -series(req_const), name=_AUX_T)

    shared: list[tuple[str, str]] = []  # the plants whose modules share
    added = 0
    for i, (comp, name) in enumerate(listed):
        on = _active(n, comp, sns, [name])[name] > 0
        if not on.any():
            continue  # in no period of this build: no loss
        own = responders.get((comp, name))
        modules = _modules(n, comp).get(name)
        ramped = comp == "Generator" and math.isfinite(
            float(gens.at[name, "ramp_limit_up"])
        )
        lhs = spare
        if modules is None:
            lhs = lhs if own is None else lhs - own
            loss = _loss(n, comp, name, gvar, svar, lvar, sns, da)
        elif comp == "Generator" and own is not None and not ramped:
            # One module at the most it can give. Exact without a ramp limit: the row counts the plant's whole headroom,
            # and what the lost module gave below that is room the others don't have.
            full = _avail(n, comp, sns, [name]) * modules.size
            loss = _runs(m, comp, name, modules, sns) * da(full, [name]).isel(name=0)
        else:
            shared.append((comp, name))
            loss = _loss_of_one(
                n, comp, name, modules, sns, own, ramp_factor if ramped else None
            )
        m.add_constraints(
            lhs - loss >= 0,
            name=f"{ROW}-{i}",
            mask=xr.DataArray(
                on.to_numpy(), dims=["snapshot"], coords={"snapshot": coord}
            ),
        )
        added += int(on.sum())
    if shared:
        _at_most(n, m)
    write = functools.partial(_write_modules, sns, holders, shared, ramp_factor)
    module_stages.beside(n, m, write)
    _safe_log(
        log_queue,
        f"{LABEL} (rows {ROW}-*, one per contingency and snapshot): {len(listed)} contingency(ies) "
        f"({', '.join(x for _, x in listed)}) covered by {len(responders)} responder(s) within {response:g} min"
        + (" on top of the operating reserve" if shares is not None else "")
        + ".",
    )
    return added


_BOTH_WAYS = ("p_min_pu", "p_max_pu")


#: As many modules as a plant without a largest size is taken to have.
NO_LIMIT = 1e4


class _Module(NamedTuple):
    size: float
    most: float  # how many the plant can have


def _modules(n, comp: str) -> dict[str, _Module]:
    """The on/off plants that can have more than one module. The loss of one is one module that runs (GK A, after
    UNIT-TRIP-1)."""
    from services.solver.module_units import counts, several

    if comp not in ("Generator", "Link"):
        return {}
    g = n.static(comp)
    g = g.loc[several(g)]
    if g.empty:
        return {}
    size = g["p_nom_mod"].astype(float)
    number = counts(g, size).clip(upper=NO_LIMIT)  # a plant without a largest size
    return {str(x): _Module(size[x], number[x]) for x in g.index}


def _at_most(n, m) -> None:
    """Tell HiGHS how many modules of an on/off plant can run, start or stop in an hour: the most that the plan may
    build, 1 for a single unit, and no limit where the plant has none."""
    for comp in ("Generator", "Link"):
        most_ = pd.Series({x: float(v.most) for x, v in _modules(n, comp).items()})
        for what in ("status", "start_up", "shut_down"):
            key = f"{comp}-{what}"
            if key not in m.variables:
                continue
            labels = m.variables[key].labels
            limit = most_.reindex(labels.indexes["name"]).fillna(1.0)
            limit = limit.where(limit < NO_LIMIT, np.inf)
            limit = xr.DataArray(limit.to_numpy(), dims="name").broadcast_like(labels)
            cover_start.at_most(
                m, labels.to_numpy(), limit.transpose(*labels.dims).to_numpy()
            )


def _runs(m, comp, name, modules: _Module, sns):
    """1 where any module of the plant runs."""
    status = m.variables[f"{comp}-status"]
    whole = status.attrs.get("integer") or status.attrs.get("binary")
    bounds = {} if whole else {"lower": 0.0, "upper": 1.0}
    key = f"{_AUX_L}-runs-{comp}-{name}"
    runs = m.add_variables(coords=[sns], name=key, binary=bool(whole), **bounds)
    m.add_constraints(
        status.sel(name=name) - modules.most * runs <= 0, name=f"{key}-any"
    )
    m.add_constraints(runs - status.sel(name=name) <= 0, name=f"{key}-none")
    return runs


def _loss(n, comp, name, gvar, svar, lvar, sns, da):
    var = {"Generator": gvar, "StorageUnit": svar, "Link": lvar}[comp]
    if comp == "Link":
        m = var.model
        loss = m.add_variables(lower=0.0, coords=[sns], name=f"{_AUX_L}-{name}")
        given = (var.sel(name=[name]) * da(_gives(n, name, sns), [name])).sum("name")
        m.add_constraints(loss - given >= 0, name=f"{_AUX_L}-{name}")
        return loss
    return var.sel(name=name)


def _gives(n, name, sns) -> pd.DataFrame:
    """What the site gets per MW of the Link. Only what it gives is a loss (GK A S5): loss ≥ Σ η·p and loss ≥ 0, so an
    exporting link (p < 0) loses nothing and never lowers the operating-reserve requirement the row also carries. A link
    without an electric output can give power at bus0 only, run backwards."""
    power = power_buses(n)
    ports = _ports(n, name, power)
    if ports:
        return sum(_dense(n, "Link", p, sns, [name]) for p in ports)
    back = -1.0 if str(n.links.at[name, "bus0"]) in power else 0.0
    return pd.DataFrame(back, index=sns, columns=[name])


def _loss_of_one(n, comp, name, modules: _Module, sns, own, ramp_factor):
    """The loss of a module, whichever it is: what it gives and what it would have added (`module_shares`)."""
    m = n.model
    loss = m.add_variables(lower=0.0, coords=[sns], name=f"{_AUX_L}-{comp}-{name}")
    x = module_shares.plant(n, comp, name, modules.most, modules.size, sns)
    cap = None
    if ramp_factor is not None:
        cap = ramp_factor * float(n.generators.at[name, "ramp_limit_up"]) * modules.size
    module_shares.lose_one(
        m, f"{_AUX_L}-{comp}-{name}", x, loss, _per(n, comp, name, sns), own, cap
    )
    return loss


def _per(n, comp, name, sns) -> xr.DataArray:
    """What the site loses per MW of the plant's own variable."""
    if comp == "Link":
        return xr.DataArray(_gives(n, name, sns)[name].to_numpy(), coords=[sns])
    return xr.DataArray(1.0, coords=[sns])


def _write_modules(sns, holders, shared, ramp_factor, n, m) -> None:
    """The rows of the plants whose modules have outputs of their own (`module_stages.beside`)."""
    label = module_shares.label
    gens = n.generators
    names = module_shares.planned_apart(m, "Generator", holders)
    if names:
        most = _avail(n, "Generator", sns, names)
        ramp = gens.loc[names, "ramp_limit_up"].astype(float)
        ramp = ramp.where(np.isfinite(ramp))
        cap = pd.DataFrame({g: ramp_factor * ramp[g] for g in names}, index=sns)
        held = m.variables[_AUX_G].sel(name=names)
        size = on_size(gens, names)
        adds = module_shares.of_modules(
            m, "Generator", "scuc", names, size, most, held, cap
        )
    for comp, name in shared:
        if not module_shares.planned_apart(m, comp, [name]):
            continue
        lost = m.variables[label(comp, "p")].sel(name=name) * _per(n, comp, name, sns)
        if comp == "Generator" and name in names:
            lost = lost + adds.sel(name=name)
        loss = m.variables[f"{_AUX_L}-{comp}-{name}"]
        m.add_constraints(loss - lost >= 0, name=label(comp, f"scuc-loss-{name}"))
