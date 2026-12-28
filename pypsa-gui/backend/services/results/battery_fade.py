# SPDX-License-Identifier: MIT
"""
What the owner's own batteries bring to the site's cash (E5-23).

A battery that has lost capacity runs the same schedule at a smaller size, so a year's cash is the cash
without it + the capacity left × (the cash with it − the cash without it). This module makes the site's
flows WITHOUT the batteries; the finance case runs its own ledger and line builder on them, so nothing is
priced a second way, and takes the difference line by line (`parts`). `cashflow.build_operating` fades it.

The flows, interval by interval: the batteries' discharge is taken away and their charge given back. What
is then missing is imported, what is left over is exported, each up to the connection as built; nothing
more is exported at a negative export price; energy bought and resold in the same interval stays. Where
the connection cannot replace the discharge, that part stays with the same share of the charge, and does
not fade (an island: all of it). Surplus the solve curtailed is not known here, so a battery that charged
from it is valued at a little less.
"""

from __future__ import annotations

import contextlib
import dataclasses
from dataclasses import dataclass, field

import numpy as np

from services.commercial import lp_bindings as _lp
from services.finance.case import BatteryPart, TemplateLine

_EPS = 1e-9
#: A size without a limit, MW: room is counted against it.
_NO_LIMIT_MW = 1e9


@dataclass(frozen=True)
class Without:
    """The solved frames of the site without the batteries, `{(accessor, attribute): frame}`; per period
    key each battery's `share` of the energy taken away and the MWh a year it still has to give
    (`stays`), and the grid energy the batteries add (`import_mwh`); the periods with an interval that the
    batteries turn from buying to selling while the export price is above the import price (`resale`)."""

    frames: dict
    share: dict[str, dict[str, float]] = field(default_factory=dict)
    stays: dict[str, dict[str, float]] = field(default_factory=dict)
    import_mwh: dict[str, float] = field(default_factory=dict)
    resale: frozenset[str] = frozenset()


def _dense(n, link: str, attr: str) -> np.ndarray:
    return n.get_switchable_as_dense("Link", attr, inds=[link])[link].to_numpy(
        dtype=float
    )


def _room_of(n, link: str) -> np.ndarray:
    """What the Link can carry as built, MW at its bus0 per interval."""
    size = n.links.at[link, "p_nom_opt"] if "p_nom_opt" in n.links.columns else np.nan
    size = float(
        size if np.isfinite(size) or size == np.inf else n.links.at[link, "p_nom"]
    )
    return np.maximum(min(size, _NO_LIMIT_MW) * _dense(n, link, "p_max_pu"), 0.0)


def _takes_export(n, supply: list[str]) -> bool:
    """Whether the grid's supply also takes what the site exports: it may run below zero. With a price it
    does so before a free taker beside it, since that lowers the solve's cost."""
    from services.results import finance_case as F

    return any(
        (
            F._series(n, "generators_t", "p_min_pu", g, n.generators.at[g, "p_min_pu"])
            < 0.0
        ).any()
        for g in supply
    )


def beside_two_way_supply(n, commercial) -> bool:
    """Whether a battery that wears stands on a site whose export goes back into a priced grid supply: its
    fade once counted the import alone. `commercial` is the stored form; every owner's battery counts."""
    from models.commercial import CommercialConfig
    from services.commercial import participants
    from services.results import finance_case as F

    export = commercial.get("export_link") if isinstance(commercial, dict) else None
    if not export or export not in n.links.index:
        return False
    try:
        parsed = CommercialConfig.model_validate(commercial)
    except ValueError:  # no case can be built from it either
        return False
    vf = commercial.get("value_flows")
    owned = vf.get("asset_owners") if isinstance(vf, dict) else None
    batteries = [
        (o.get("component"), o.get("asset_id"))
        for o in owned or ()
        if isinstance(o, dict)
    ]
    if not any(
        comp in F._STORAGE_FRAMES
        and name in getattr(n, F._STORAGE_FRAMES[comp][0]).index
        and F.can_degrade(n, comp, name)
        for comp, name in batteries
    ):
        return False
    supply, _why = F._supply(n, parsed, participants.classify_buses(n, parsed))
    priced = any(
        np.any(
            F._series(
                n,
                "generators_t",
                "marginal_cost",
                g,
                n.generators.at[g, "marginal_cost"],
            )
        )
        for g in supply
    )
    return priced and _takes_export(n, supply)


def without(
    n, parsed, sides, batteries: list[tuple[str, str]], result_df
) -> Without | str:
    """The site without `batteries` [(component, name)], or why it cannot be told."""
    from services.results import finance_case as F

    size = len(n.snapshots)
    p0 = n.links_t.p0
    members = [m for m in _lp.import_links(parsed) if m in n.links.index]
    export = parsed.export_link if parsed.export_link in n.links.index else None
    if any(
        link not in p0.columns for link in [*members, *([export] if export else [])]
    ):
        return "flow"
    flows = {b: F._charge_discharge(n, result_df, *b) for b in batteries}
    if any(ch is None or di is None for ch, di in flows.values()):
        return "dispatch"
    ch = np.sum([c for c, _d in flows.values()], axis=0)
    di = np.sum([d for _c, d in flows.values()], axis=0)
    drawn = {
        m: np.clip(p0[m].reindex(n.snapshots).to_numpy(dtype=float), 0.0, None)
        for m in members
    }
    eff = {m: _dense(n, m, "efficiency") for m in members}
    imp = (
        np.sum([drawn[m] * eff[m] for m in members], axis=0)
        if members
        else np.zeros(size)
    )
    out = (
        np.clip(p0[export].reindex(n.snapshots).to_numpy(dtype=float), 0.0, None)
        if export
        else np.zeros(size)
    )
    room = {m: np.maximum(_room_of(n, m) - drawn[m], 0.0) for m in members}
    more = (
        np.sum([room[m] * eff[m] for m in members], axis=0)
        if members
        else np.zeros(size)
    )
    if (
        np.isnan(imp).any()
        or np.isnan(out).any()
        or np.isnan(ch).any()
        or np.isnan(di).any()
    ):
        return "flow"
    earns = np.zeros(size)
    if export:
        net = F._committed_price(n, export, n.meta.get(_lp.META_LINKS) or {})
        if net is None:
            return "export_price"
        earns = -net
    supply, why = F._supply(n, parsed, sides)
    if supply and why is not None:
        return f"supply_price:{why}"

    w = n.snapshot_weightings.objective.to_numpy(dtype=float)
    # The discharge the connection can replace: what now leaves the site, and what it can still bring.
    gone = np.minimum(di, out + more)
    kept = np.ones(size)  # the part of each battery that stays, by interval
    got = Without(frames={})
    for p in F._periods(n):
        m, k = F._mask(n, p), F._key(p)
        total = float((w * di)[m].sum())
        taken = 1.0 if total <= _EPS else float((w * gone)[m].sum()) / total
        if taken > 1.0 - _EPS:
            taken = 1.0
        kept[m] = 1.0 - taken
        by = {name: float((w * d)[m].sum()) for (_c, name), (_x, d) in flows.items()}
        got.share[k] = {a: v / total if total > _EPS else 0.0 for a, v in by.items()}
        got.stays[k] = {a: v * (1.0 - taken) for a, v in by.items()}

    net = imp - out + gone - (1.0 - kept) * ch
    resold = np.minimum(imp, out)
    imp2 = np.minimum(np.maximum(net, 0.0) + resold, imp + more)
    resold = np.minimum(resold, np.maximum(imp + more - np.maximum(net, 0.0), 0.0))
    out2 = np.maximum(-net, 0.0) + resold
    if export:
        out2 = np.minimum(out2, np.maximum(_room_of(n, export), out))
    out2 = np.where(earns < 0.0, np.minimum(out2, out), out2)
    still = (ch <= _EPS) & (di <= _EPS)  # the batteries rest: nothing moves
    imp2, out2 = np.where(still, imp, imp2), np.where(still, out, out2)

    frames = got.frames
    lp0 = p0.copy()
    more_grid = np.zeros(size)
    for m in members:
        # Less import comes off every Link alike; more is shared by the room each has left.
        up = np.divide(room[m], more, out=np.zeros(size), where=more > _EPS)
        down = np.divide(imp2, imp, out=np.zeros(size), where=imp > _EPS)
        new = np.where(imp2 >= imp, drawn[m] + (imp2 - imp) * up, drawn[m] * down)
        more_grid += new - drawn[m]
        lp0[m] = new
    if export:
        lp0[export] = np.where(
            still, p0[export].reindex(n.snapshots).to_numpy(dtype=float), out2
        )
    frames["links_t", "p0"] = lp0
    lp1 = n.links_t.p1.copy()
    for link in [*members, *([export] if export else [])]:
        if link in lp1.columns:
            lp1[link] = -lp0[link] * _dense(n, link, "efficiency")
    frames["links_t", "p1"] = lp1
    if supply:
        gp = n.generators_t.p.copy()
        if any(g not in gp.columns for g in supply):
            return "flow"
        now = np.clip(gp[supply].to_numpy(dtype=float), 0.0, None).sum(axis=1)
        more_supply = more_grid
        if export and _takes_export(n, supply):
            more_out = lp0[export].to_numpy(dtype=float) - p0[export].reindex(
                n.snapshots
            ).to_numpy(dtype=float)
            more_supply = more_grid - more_out * _dense(n, export, "efficiency")
        for g in supply:  # one price: which of them gives more does not matter
            part = np.divide(
                np.clip(gp[g].to_numpy(dtype=float), 0.0, None),
                now,
                out=np.full(size, 1.0 / len(supply)),
                where=now > _EPS,
            )
            gp[g] = gp[g].to_numpy(dtype=float) + more_supply * part
        frames["generators_t", "p"] = gp
    for comp, name in batteries:
        accessor = F._STORAGE_FRAMES[comp][1]
        for attr in ("p", "p_dispatch", "p_store", "state_of_charge", "e", "spill"):
            old = frames.get((accessor, attr), getattr(n, accessor).get(attr))
            if old is not None and name in old.columns:
                frames[accessor, attr] = old.assign(
                    **{name: old[name].to_numpy(dtype=float) * kept}
                )

    price = F._import_price(n, parsed, sides)[1]
    # Money bends only where the battery turns the site from buying to selling: with an export price above
    # the import price there, a smaller battery can earn less than its share.
    dear = (earns > price + _EPS) & ((imp - out) * (imp2 - out2) < -_EPS)
    for p in F._periods(n):
        got.import_mwh[F._key(p)] = -float((w * more_grid)[F._mask(n, p)].sum())
    return dataclasses.replace(
        got,
        resale=frozenset(F._key(p) for p in F._periods(n) if dear[F._mask(n, p)].any()),
    )


@contextlib.contextmanager
def in_force(n, frames: dict):
    """`n` with `frames` in place of its solved ones; the same objects are put back at the end. The
    caller holds the network lock."""
    before = {(accessor, attr): getattr(n, accessor)[attr] for accessor, attr in frames}
    try:
        for (accessor, attr), frame in frames.items():
            getattr(n, accessor)[attr] = frame
        yield n
    finally:
        for (accessor, attr), frame in before.items():
            getattr(n, accessor)[attr] = frame


def live(n, accessor: str, attr: str, source: str = "lopf", **_kw):
    """A `result_df` that reads the network itself: a stored run does not know the frames in force."""
    return getattr(getattr(n, accessor), attr, None)


def _less(a: TemplateLine | None, b: TemplateLine | None) -> BatteryPart:
    """`a` − `b` in the lines' own terms; an absent line is 0."""

    def of(ln, what):
        return (getattr(ln, what) if ln is not None else None) or (
            () if what == "amount_by_year" else 0.0
        )

    qty = (
        None
        if (a or b).price_qty_mwh is None
        else of(a, "price_qty_mwh") - of(b, "price_qty_mwh")
    )
    ya, yb = dict(of(a, "amount_by_year")), dict(of(b, "amount_by_year"))
    return BatteryPart(
        "",
        of(a, "amount") - of(b, "amount"),
        qty,
        tuple((y, ya.get(y, 0.0) - yb.get(y, 0.0)) for y in sorted({*ya, *yb})),
    )


def parts(
    now: list[TemplateLine], then: list[TemplateLine], share: dict[str, float]
) -> list[TemplateLine] | str:
    """The lines `now`, each with what the batteries add to it (`TemplateLine.battery`): the line now less
    the line `then`, without them, shared by the energy each gives (`share`). A line that is there only
    without them (a charge they avoid in full) joins with an amount of 0. A string names a line that is
    known with the batteries and not without."""
    old = {ln.key: ln for ln in then}
    out = []
    for ln in [
        *now,
        *(
            dataclasses.replace(
                ln,
                amount=0.0,
                amount_by_year=tuple((y, 0.0) for y, _v in ln.amount_by_year),
                price_qty_mwh=None if ln.price_qty_mwh is None else 0.0,
            )
            for key, ln in old.items()
            if key not in {x.key for x in now} and ln.amount
        ),
    ]:
        was = old.get(ln.key)
        if ln.amount is None:
            out.append(ln)  # its year is not established, with or without a battery
            continue
        if was is not None and was.amount is None:
            return ln.key
        less = _less(ln, was)
        moved = (
            max(
                abs(less.amount),
                abs(less.price_qty_mwh or 0.0),
                *(abs(v) for _y, v in less.amount_by_year),
                0.0,
            )
            > 1e-6
        )
        out.append(
            dataclasses.replace(
                ln,
                battery=tuple(
                    dataclasses.replace(less.scaled(s), asset=a)
                    for a, s in sorted(share.items())
                    if s > 0.0
                ),
            )
            if moved
            else ln
        )
    return out


def falling_tiers(tariff) -> list[str]:
    """The tariff's items with a tier that is cheaper than the one before: for them the straight line
    between with and without a battery can lie above the bill of a smaller battery."""

    def falls(rates) -> bool:
        return any(b < a for a, b in zip(rates, rates[1:]))

    return [
        it.id
        for it in (tariff.items if tariff is not None else ())
        if falls([t.rate for t in it.tiers or ()])
        or any(falls(list(p.tier_rates or ())) for p in it.periods or ())
    ]


__all__ = ["Without", "falling_tiers", "in_force", "live", "parts", "without"]
