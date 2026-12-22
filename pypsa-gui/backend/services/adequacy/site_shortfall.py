# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The one way a site's shortfall is worked out and held against a goal (E4-13).

The energy hub study, the Monte Carlo run on the Reliability tab, both sizing
loops and the COPT screening read the same site: its own fleet, the grid behind
the import link with that grid's outages, and the feeders of loads that must
stay on. Before, only the study did, and the others could call a goal met that
the plan misses.
"""

from __future__ import annotations

import dataclasses
import hashlib
from dataclasses import dataclass, field

import numpy as np

from services.adequacy import critical_feeders as cf
from services.adequacy.scope_statements import (
    feeders_bar_text,
    feeders_held_text,
    feeders_miss_text,
    no_rate_text,
    not_started_text,
    supply_not_counted_text,
    supply_not_sized_text,
)


@dataclass
class SampledSite:
    """What the sampler reads of a network, taken under the PyPSAService lock.

    ``zonal`` is None when nothing on the grid's side can fail. ``feeders``:
    ``critical_feeders``' rows. ``uncounted``: ``single_feeds.uncounted_feeds``.
    ``one_sided``: why the grid's units, which can
    fail, are not sampled; None when they are, or when there are none."""

    inputs: object
    zonal: object = None
    pockets: list = field(default_factory=list)
    mc_pockets: tuple = ()
    feeders: list = field(default_factory=list)
    uncounted: list = field(default_factory=list)
    one_sided: str | None = None
    #: ``single_feeds.supply_to_build``: what a sizing loop may build, by bus
    to_build: dict[str, list[str]] = field(default_factory=dict)

    @property
    def years(self) -> float:
        return float(getattr(self.inputs, "nyears", 0.0) or 0.0)


#: ``out_of_reach``'s ``error_kind``; ``run_gates`` reads it from the stored refusal.
OUT_OF_REACH = "goal_out_of_reach"
#: ... and for a feed whose outages no figure counts: no evidence either way.
FEED_NOT_COUNTED = "feeder_not_counted"

#: ``SampledSite.one_sided`` for a project with common-cause groups.
GROUPS = "common_cause"
GROUPS_LEFT_OUT_TEXT = (
    "This project has common-cause groups, and this search does not count them. The "
    "Monte Carlo run on the Reliability tab does: enter this plan's sizes and run it."
)
#: ... where the search found no plan
GROUPS_NO_PLAN_TEXT = (
    "This project has common-cause groups, and this search does not count them. They "
    "can also lower the expected shortfall, so a plan may still reach the goal."
)
#: ... and for one with maintenance windows, which only take capacity away.
MAINTENANCE = "maintenance"
WINDOWS_LEFT_OUT_TEXT = GROUPS_LEFT_OUT_TEXT.replace(
    "common-cause groups", "maintenance windows"
)
ONE_SIDED_TEXT = (
    "The outages of the grid's own units are not counted, because this project "
    "has common-cause groups. The energy hub study counts them."
)


def read_site(network, scope, *, cfg=None, import_model="auto", **fleet) -> SampledSite:
    """``network`` as ``scope`` sees it. ``fleet``: ``assemble_fleet``'s options."""
    from services.adequacy.eh_stages import _critical_pockets, scope_fleet
    from services.adequacy.single_feeds import supply_to_build

    inputs, zonal = scope_fleet(
        network, scope, cfg=cfg, import_model=import_model, **fleet
    )
    pockets = _critical_pockets(network, scope, inputs, cfg=cfg)
    mc_pockets = cf.mc_pocket_specs(network, scope.critical_feeders, pockets, inputs)
    return SampledSite(
        inputs,
        zonal,
        pockets,
        mc_pockets,
        scope.critical_feeders,
        scope.uncounted_feeds,
        to_build=supply_to_build(network, network.buses.index),
    )


def loop_site(network, cfg) -> SampledSite:
    """What both sizing loops sample. Units without capacity are kept, so every
    plan of a search has the same units and draws. Call under the lock."""
    from services.adequacy.link_supply import loop_scope

    return read_site(
        network,
        loop_scope(network, keep_zero_capacity=True),
        cfg=cfg,
        keep_zero_capacity=True,
    )


def with_fleet(site: SampledSite, inputs) -> SampledSite:
    """``site`` with its own fleet replaced by ``inputs`` (the same units, with
    the project's common-cause groups or maintenance on them). The two-area
    sampler has no shared events, so groups keep the run to the site's side."""
    zonal, why = site.zonal, None
    if zonal is not None:
        if getattr(inputs, "common_cause", ()):
            zonal, why = None, GROUPS
        else:
            zonal = dataclasses.replace(zonal, hub=inputs)
    return dataclasses.replace(site, inputs=inputs, zonal=zonal, one_sided=why)


def sampled_rates(site: SampledSite) -> list[tuple[str, float, float]]:
    """``(name, q, mttr)`` of everything whose outages a run draws."""
    units = list(site.inputs.units)
    for area in getattr(site.zonal, "areas", None) or ():
        if area.grid is not None:
            units += list(area.grid.units)
    return [(u.name, u.q, u.mttr_hours) for u in units] + [
        (str(f[0]), float(f[1]), float(f[2]))
        for p in site.mc_pockets
        for f in p.feeders
    ]


def fingerprint(site: SampledSite) -> str:
    """sha256 over what a plan's sizes change in ``site``: within one loop, an
    equal one gives the same ``sample`` for the same seed and draws."""
    from services.adequacy.coupling import snapshot_hash

    out = hashlib.sha256(snapshot_hash(site.inputs).encode())
    for area in getattr(site.zonal, "areas", None) or ():
        if area.grid is not None:
            out.update(snapshot_hash(area.grid).encode())
        out.update(np.asarray(area.firm_import_mw, dtype=float).tobytes())
        out.update(np.asarray(area.delivery_ratio, dtype=float).tobytes())
    for p in site.pockets:
        out.update(repr((p.feeders, p.u, p.bound, p.sampled)).encode())
        out.update(np.asarray(p.load, dtype=float).tobytes())
    for m in site.mc_pockets:
        out.update(repr((m.name, m.feeders)).encode())
    return out.hexdigest()


def sample(site: SampledSite, **sampling) -> dict:
    """``mc.mc_adequacy``'s result for ``site``, with the feeders in it.
    ``sampling``: draws, seed, cov_target, max_draws, stop_event."""
    from services.adequacy import mc, mc_zonal

    hub = site.inputs
    if site.mc_pockets:
        hub = dataclasses.replace(hub, pockets=tuple(site.mc_pockets))
    if site.zonal is None:
        res = mc.mc_adequacy(hub, **sampling)
    else:
        res = mc_zonal.zonal_mc_adequacy(
            dataclasses.replace(site.zonal, hub=hub), **sampling
        )
    return add_feeders(site, res)


def add_feeders(site: SampledSite, res: dict) -> dict:
    """``res`` with the outages of the feeders the draws do not hold. A must-stay-on
    bus whose only feeder is out loses supply whatever the fleet does. Raises
    ``critical_feeders.PeriodMismatch``."""
    shape = {"weights": site.inputs.weights, "periods": site.inputs.periods}
    res = cf.compose(res, site.pockets, **shape)
    # DC COH 29b: a sampled pocket whose draws held no outage carries its
    # closed-form figure on the interval's upper end, not a bare [0, 0].
    return cf.bound_undrawn(res, site.pockets, site.feeders, years=site.years, **shape)


def screened(site: SampledSite, metrics: dict) -> dict:
    """The screening's ``metrics`` with the closed-form feeders added by the
    study's own rule (``critical_feeders.compose``)."""
    exact = [p for p in site.pockets if not p.bound and not p.sampled]
    if not exact:
        return metrics

    def ranged(m):
        return {**m, "lole_ci": [m["lole_hours"]] * 2}

    res = ranged(metrics)
    res["by_period"] = {k: ranged(v) for k, v in metrics["by_period"].items()}
    res = cf.compose(
        res, exact, weights=site.inputs.weights, periods=site.inputs.periods
    )
    res.pop("lole_ci")
    for v in res["by_period"].values():
        v.pop("lole_ci")
    on = np.ones(len(site.inputs.weights))
    for p in exact:
        on *= 1.0 - p.u * (p.load > 0)
    res["lolp_max"] = 1.0 - (1.0 - float(metrics["lolp_max"])) * float(on.min())
    res["lolp_max_is_upper_bound"] = True  # the two worst hours may differ
    return res


def _supply_behind(site: SampledSite, target_h: float, pockets, *, counted: bool):
    """``[(feeders, names)]`` for each of ``pockets`` whose feeders alone are above
    the goal and behind which a loop may build supply that the figures count, or
    that none does."""
    drawn = {str(x.name) for x in (*site.inputs.units, *site.inputs.storage)}
    out = []
    for p in pockets:
        # Behind a sampled feeder the draws run on the supply they carry.
        known = drawn if p.sampled else set()
        built = [x for bus in p.pocket_buses for x in site.to_build.get(bus, ())
                 if (x in known) == counted]  # fmt: skip
        hours, _ = cf.pocket_terms([p], np.asarray(site.inputs.weights, dtype=float))
        if built and hours > target_h:
            out.append((sorted({*p.feeders, *p.no_data}), built))
    return out


def out_of_reach(site: SampledSite, target_h: float | None) -> dict | None:
    """The typed refusal of a sizing loop that can't end with the goal of
    ``target_h`` (over the horizon) met, whatever it builds. ``OUT_OF_REACH``: the
    feeders alone are above it, or one of them has no bound. ``FEED_NOT_COUNTED``:
    a feed that nothing replaces is in no figure, or what the loop may build behind
    a feeder isn't. None when nothing stands in the way; supply that it may build
    there and that the draws count leaves it open."""
    if target_h is None:
        return None
    barred = [f for f in site.uncounted if f["has_rate"] and f.get("no_way_round")]
    if barred:
        return {"error_kind": FEED_NOT_COUNTED, "message": not_started_text(barred)}
    # Every plan of the search would read the same hours for a pocket not sampled.
    unsampled = [p for p in site.pockets if not p.sampled]
    same = _supply_behind(site, target_h, unsampled, counted=False)
    if same:
        said = supply_not_counted_text(same)
        return {
            "error_kind": FEED_NOT_COUNTED,
            "message": f"The loop did not start: {said[0].lower()}{said[1:]}",
        }
    rows = [
        r for r in site.feeders if not site.to_build.keys() & set(r["pocket_buses"])
    ]
    chained = [r for r in rows if r.get("chained") and not r.get("no_load")]
    fed = {f for r in rows for f in r["feeders"]}
    fixed = [p for p in site.pockets
             if not p.sampled and (p.load > 0).any() and fed >= set(p.feeders)]  # fmt: skip
    hours, _ = cf.pocket_terms(fixed, np.asarray(site.inputs.weights, dtype=float))
    if not chained and hours <= target_h:
        return None
    entries = cf.left_out_feeders(chained, [] if chained else fixed, site.inputs)
    return {
        "error_kind": OUT_OF_REACH,
        "message": feeders_bar_text(entries, target_h / site.years),
    }


def loop_note(site: SampledSite, status: str, target_h: float) -> str:
    """What a loop's verdict adds about the feeds, with a leading space, or "":
    behind ``met`` those without outage data, behind a goal not reached the
    feeders whose own hours are above it."""
    note = None
    if status == "met":
        note = no_rate_text(site.uncounted)
    elif status in ("unreachable", "budget_exhausted"):
        entries = cf.left_out_feeders(site.feeders, site.pockets, site.inputs)
        over = [
            e
            for e in entries
            if e["known"] == "no" or e["h_per_year"] * site.years > target_h
        ]
        note = feeders_miss_text(over) if over else None
    return f" {note}" if note else ""


def not_shown(site: SampledSite, record: dict, status: str, target_h: float) -> dict | None:  # fmt: skip
    """Why a loop that ended ``unreachable`` proves nothing. Behind a feeder whose
    hours alone are above the goal it may build supply that the check does not
    count, or that it counts but never sizes for the feeder; or the project's
    common-cause groups are left out, which can also lower the hours, since a
    unit's own share of its outages falls. ``withheld``'s dict with
    ``found_no_plan``, or None. The record then reads ``not_confident``."""
    if status != "unreachable":
        return None
    for counted, reason, say in (
        (False, "supply_not_counted", supply_not_counted_text),
        (True, "supply_not_sized", supply_not_sized_text),
    ):
        if over := _supply_behind(site, target_h, site.pockets, counted=counted):
            names = [f for feeders, _ in over for f in feeders]
            return {
                "reason": reason,
                "names": names,
                "text": say(over),
                "found_no_plan": True,
            }
    if not record.get("common_cause_note"):
        return None
    return {
        "reason": GROUPS,
        "names": [],
        "text": GROUPS_NO_PLAN_TEXT,
        "found_no_plan": True,
    }


def beside(site: SampledSite, status: str) -> dict:
    """``{"not_counted": …}`` for the record of a loop that ended ``met``: the
    feeds without outage data, to stand beside it. ``{}`` with none."""
    note = no_rate_text(site.uncounted) if status == "met" else None
    return {"not_counted": note} if note else {}


def left_out_inputs(record: dict) -> dict | None:
    """``withheld`` for a loop on a project with stored common-cause groups or
    maintenance windows, which neither loop models yet (E4-22)."""
    for key, reason, text in (
        ("common_cause_note", GROUPS, GROUPS_LEFT_OUT_TEXT),
        ("maintenance_note", MAINTENANCE, WINDOWS_LEFT_OUT_TEXT),
    ):
        if record.get(key):
            return {"reason": reason, "names": [], "text": text}
    return None


def withheld(site: SampledSite, metrics: dict, target_h: float | None) -> dict | None:
    """Why ``metrics`` of ``site`` cannot show the goal met, whatever they read:
    ``{"reason", "names", "text"}``, or None. Reason ``common_cause``: the
    grid's units, which can fail, are not sampled. ``feeder``: the study's own
    rule (``critical_feeders.bounded_verdict``)."""
    if target_h is None:
        return None
    if site.one_sided:
        return {"reason": site.one_sided, "names": [], "text": ONE_SIDED_TEXT}
    _, _, why = cf.bounded_verdict(
        "pass", None, hi=float(metrics["lole_ci"][1]), pockets=site.pockets,
        rows=site.feeders, weights=site.inputs.weights, target_h=target_h,
        years=site.years, uncounted=site.uncounted,
    )  # fmt: skip
    if why is None:
        return None
    held = [p for p in site.pockets if p.bound] if why["pockets"] else []
    entries = cf.left_out_feeders(site.feeders, held, site.inputs)
    texts = [feeders_held_text(entries)] if entries else []
    if "uncounted" in why:
        texts.append(why["uncounted_text"])
    names = [f for e in entries for f in e["feeders"]] + why.get("uncounted", [])
    return {"reason": "feeder", "names": names, "text": " ".join(texts)}
