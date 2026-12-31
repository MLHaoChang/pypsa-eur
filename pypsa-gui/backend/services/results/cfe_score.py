"""
`/results/cfe_score`: hourly 24/7 carbon-free energy matching of the site
(Edge Investment Case P2 WP2.5; spec §5 CFE).

    score = (Σ_h min(load_h, clean_h) − R) / (Σ_h load_h − R)    per investment period

  * `load_h` — the ELECTRICITY used behind the commercial meter (on the site
    side of the import Links, `lp_bindings._meter_sides`): the loads on
    electric buses, plus what the converters draw (an electrolyser, a heat
    pump, a mill; `cfe_converters`), in the hour they draw it. A load of
    hydrogen, heat or ore is not load: its electricity is that draw. Storage
    charging is not load;
  * `R` — electricity that came back: what a fuel cell burns, as the
    electricity it took to make. The site used it once, so it leaves both
    sums. At most what the converters drew; a share below 0 reads 0;
  * `clean_h` —
      - on-site generation of clean carriers (`co2_emissions == 0`, or the
        `clean_carriers` override) CONSUMED on site: minus its share of the PoC
        export, pro rata to all on-site generation (the WP2.2a rule);
      - plus the volume of OFF-site PPAs the site buys whose assets are all
        clean (pay-as-produced / sleeved / market-plus-premium: the assets'
        output; baseload: `baseload_mw`); on-site PPA assets are already in
        on-site generation;
      - plus grid import × `ic_grid_cfe_share` (absent ⇒ the grid counts 0,
        flagged `grid_cfe_share_missing`);
  * energy per row = MW × its represented hours (objective weighting), summed
    into local clock hours. In the hourly rows (`?hourly=true`), R leaves the
    load of the hours that drew, pro rata to their draw, and their matched
    energy first: other hours lose matched energy only when those have none
    left (`_less_returned`).

Disclosed limitation: storage-shifted clean energy is not credited (charging
counts as consumption of what charged it; discharge is not clean supply).

Returns None (the route's 204) without a commercial config or before a solve.
Pure service: imports neither routers nor `solver_service`.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from collections.abc import Callable

import numpy as np
import pandas as pd

from services.adequacy.demand import loads_in_service
from services.commercial import lp_bindings as _lp
from services.commercial import settlement_inputs as _SI
from services.results.cfe_converters import (
    Converters,
    converters_per_period,
    drawn,
    left_in_stores,
    returned,
    thrown_away,
)

_NOTES = ["storage_shifted_clean_not_credited"]


def _frame(n, attr: str, col: str) -> pd.DataFrame | None:
    df = getattr(getattr(n, attr), col, None)
    return None if df is None or df.empty else df


@dataclass
class Definition:
    """What the score counts, read from the network and the commercial config
    alone (no dispatch): the score reads the dispatch through it, and the LP
    constraint (`services.solver.cfe_constraint`, DC-CHAIN-D6) writes its rows
    from it, so the two cannot drift apart."""

    site_buses: list
    loads: list            # loads behind the meter
    curtailment: dict      # {site load: DC-curtailment generator} (LP side)
    clean: set             # clean carriers
    onsite: list           # every on-site generator
    onsite_clean: list     # the clean ones whose output the site keeps
    export_link: str | None
    offsite_assets: list   # off-site clean PPA assets, output credited
    offsite_baseload_mw: float
    import_links: list
    grid_cfe: pd.Series | None   # per snapshot; None = the grid counts 0
    flags: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    converters: Converters = field(default_factory=Converters)
    left_out: list = field(default_factory=list)   # loads behind the meter that are not electricity
    # {load or generator: per snapshot} of those that a branch built or retired between the periods puts behind
    # the meter in some of them only.
    hours: dict = field(default_factory=dict)

    def at(self, name) -> np.ndarray | bool:
        """The snapshots in which `name` is behind the meter."""
        return self.hours.get(name, True)


def definition(n, c, *, clean_carriers: list[str] | None = None) -> Definition:
    """The score's terms on ``n`` for the parsed commercial config ``c``."""
    flags: list[str] = []
    notes = list(_NOTES)
    site_buses, _ = _lp._meter_sides(n, c)
    behind = [str(l) for l in loads_in_service(n) if str(n.loads.at[l, "bus"]) in site_buses]
    electric = _lp._electric_bus_test(n, c)
    loads = [l for l in behind if electric(str(n.loads.at[l, "bus"]))]
    from services.solver import dc_curtailment as _dc_curt

    curtailment = ({_dc_curt.COOLING_LOAD: _dc_curt.GENERATOR}
                   if _dc_curt.COOLING_LOAD in loads else {})

    # Clean carriers.
    if clean_carriers is None:
        co2 = (n.carriers["co2_emissions"] if "co2_emissions" in n.carriers.columns
               else pd.Series(dtype=float))
        clean = {str(k) for k, v in co2.items() if float(v) == 0.0}
    else:
        clean = set(clean_carriers)
    unknown = sorted({str(n.generators.at[g, "carrier"]) for g in n.generators.index}
                     - set(map(str, n.carriers.index)))
    if unknown and clean_carriers is None:
        notes.append(f"carriers_not_defined_counted_not_clean:{','.join(unknown)}")

    from services.adequacy.slack import is_slack_carrier, is_slack_name

    # LP slacks (lost load, DC curtailment) are no assets: their carriers keep
    # PyPSA's default co2_emissions of 0, and the LP rows would otherwise
    # count them as clean supply while the solved network no longer has them.
    onsite = [g for g in _lp.site_generators(n, c)
              if not (is_slack_carrier(str(n.generators.at[g, "carrier"])) or is_slack_name(g))]
    # An on-site asset whose output the site SELLS under a PPA carries its
    # clean attribute away with it (review F12).
    sold = {a for k in c.contracts if k.type == "ppa" and _lp.same_party(k.seller, c.site_party)
            and k.kind != "baseload"   # a financial baseload PPA sells no output (R2-3)
            for a in k.asset_ids}
    onsite_clean = [g for g in onsite if str(n.generators.at[g, "carrier"]) in clean
                    and g not in sold]
    if sold & set(onsite):
        notes.append(f"onsite_output_sold_under_ppa_not_credited:{','.join(sorted(sold))}")
    if clean_carriers is None:
        zero = sorted({str(n.generators.at[g, "carrier"]) for g in onsite_clean})
        if zero:
            # PyPSA's default co2_emissions is 0: say which carriers counted as
            # clean on that basis, so a gas unit left at the default shows (F8).
            notes.append(f"clean_by_zero_co2_emissions:{','.join(zero)}")

    # Off-site PPAs the site buys, on clean assets.
    offsite: list[str] = []
    baseload = 0.0
    for k in c.contracts:
        if k.type != "ppa" or not _lp.same_party(k.buyer, c.site_party):
            continue
        assets = list(k.asset_ids)
        if any(a in onsite for a in assets):
            continue   # on-site PPA assets are in on-site generation already
        if any(a not in n.generators.index or str(n.generators.at[a, "carrier"]) not in clean
               for a in assets):
            continue
        if k.kind == "baseload":
            if k.baseload_mw is None:
                flags.append(f"ppa_volume_not_established:{k.id}")
                continue
            baseload += float(k.baseload_mw)
        elif k.kind == "as_consumed_btm":
            continue   # behind the meter by definition: not an off-site volume
        else:
            offsite += assets
        if k.volume_cap_mwh_per_year is not None:
            notes.append(f"ppa_volume_cap_not_applied:{k.id}")

    cfe, cfe_flags = _SI.grid_cfe_share(n, c)
    if cfe is None:
        flags += cfe_flags
    buses = {l: str(n.loads.at[l, "bus"]) for l in behind}
    buses |= {g: str(n.generators.at[g, "bus"]) for g in onsite}
    hours = _lp.hours_behind(n, c, buses)
    hours |= {g: hours[l] for l, g in curtailment.items() if l in hours}
    return Definition(
        hours=hours,
        site_buses=sorted(site_buses), loads=loads, curtailment=curtailment, clean=clean,
        onsite=list(onsite), onsite_clean=onsite_clean, export_link=c.export_link or None,
        offsite_assets=offsite, offsite_baseload_mw=baseload,
        import_links=list(_lp.import_links(c)),
        grid_cfe=None if cfe is None else cfe.reindex(n.snapshots).astype(float),
        flags=flags, notes=notes, converters=converters_per_period(n, c, _lp.sites(n, c)),
        left_out=[l for l in behind if l not in loads])


def hour_keys(sns, timezone) -> np.ndarray:
    """Each snapshot's local clock hour (int64 ns), the score's matching unit."""
    local = _lp._local_clock(sns, timezone).as_unit("ns")   # `asi8` counts in the index's own unit
    return np.asarray(local.floor("h").asi8) if local.tz is None else \
        np.asarray(local.asi8 - (local.tz_localize(None).asi8
                                 - local.tz_localize(None).floor("h").asi8))


def _names(names) -> str:
    """Up to five names in quotes, then how many more."""
    shown = [f"“{x}”" for x in names[:5]]
    if len(names) > 5:
        shown.append(f"{len(names) - 5} more")
    return shown[0] if len(shown) == 1 else ", ".join(shown[:-1]) + " and " + shown[-1]


def _words(n, d: Definition, per_period: dict) -> list[str]:
    """What the share counts beyond the site's electric loads, in sentences."""
    from services.solver.storage_inventory import list_storages

    out: list[str] = []
    conv = d.converters
    draws = [k for k, e in conv.electric.items() if (e > 0).any() or k in conv.reversible]
    most = {k: max((v[k] for v in per_period.values()), default=0.0) for k in ("returned_mwh", "not_used_mwh")}

    def mwh(key: str) -> str:
        return f"{most[key]:,.0f} MWh" if len(per_period) == 1 else f"Up to {most[key]:,.0f} MWh a year"

    if conv.unfollowed:
        return [f"{_names(conv.unfollowed)} join too many buses in too many ways to follow what the "
                "site's electricity made. The share is therefore not shown."]
    if draws:
        out.append(f"Counts the electricity {_names(draws)} drew, in the hour it was drawn.")
    if d.left_out:
        out.append(f"{_names(d.left_out)} "
                   + ("is not electricity, so it is" if len(d.left_out) == 1 else "are not electricity, so they are")
                   + " not counted as load.")
    if most["returned_mwh"] >= 0.5:
        out.append(f"{mwh('returned_mwh')} went into energy that {_names(list(conv.returned))} "
                   "turned back into electricity; it is counted once, when it is used.")
        if conv.mixed:
            out.append(f"{_names(conv.mixed)} also burnt fuel; all of its input is counted as made from "
                       "the site's electricity.")
        leaky = [str(s) for comp in ("stores", "storage_units") for s in getattr(n, comp).index
                 if str(getattr(n, comp).at[s, "bus"]) in conv.product
                 and float(getattr(n, comp).at[s, "standing_loss"]) > 0]
        if leaky:
            out.append(f"What {_names(leaky)} lost while standing is not taken off.")
    if most["not_used_mwh"] >= 0.5:
        out.append(f"{mwh('not_used_mwh')} of the electricity counted made something that was thrown "
                   "away or is still in a store at the end.")
    if any(s.bus in d.site_buses for s in list_storages(n)):
        out.append("Electricity from a battery is not counted as carbon-free.")
    return out


# DC 27 PR1: the hourly rows behind each period's score, served only on request (`hourly=True`): the default
# payload is master's, which the chat and the study chain read whole. Capped per period (MAX_HOURLY_ROWS) and over
# the response (MAX_HOURLY_ROWS_RESPONSE shared among the periods); above the cap a run of consecutive rows is kept,
# chosen by the fewest null rows, then the most unmatched energy (load − matched) over its known rows, then the
# earliest, so an unknown hour never counts as 0. Runs within HOURLY_TIE_RTOL of the largest run's load tie: that is
# rounding or solver noise. The true row count is served beside it (ruling #1353). Rows are
# per period, so a run never spans periods.
MAX_HOURLY_ROWS = 8784
MAX_HOURLY_ROWS_RESPONSE = 17_568
HOURLY_TIE_RTOL = 1e-6
HOURLY_NOTE = (
    "Each row is one local clock hour of the model's snapshots: weighted energy (Σ w·MW). The rows add up to the "
    "period only when none is cut or null. On a sampled network, consecutive rows are not consecutive hours of the "
    "year. Electricity that came back through a converter is taken off the load of the hours that drew it, and off "
    "the matched energy of those hours first: other hours lose matched energy only when those have none left. "
    "A null is a value the run did not establish, never 0."
)
HOURLY_MISSING = "No hourly rows: {what} has no dispatch row in this run."  # a load, clean unit, link or converter


def _hour_label(key: int, tz) -> str:
    """A local hour key (`hour_keys`) as its local ISO time, with its UTC offset in a zone (the two repeated
    hours of an autumn clock change differ by it); a plain ISO time without a zone."""
    t = pd.Timestamp(int(key))
    return (t if tz is None else t.tz_localize("UTC").tz_convert(tz)).isoformat()


def _less_returned(load, matched, draw, back: float, matched_total: float):
    """The rows' load and matched energy with the period's returned electricity ``back`` taken off, so that they
    add up to the period's figures. The load leaves the hours that drew it, pro rata to their draw: it is counted
    once, when it is used. The period takes all of it off the matched part too, in this order: (a) each hour that
    drew gives up as much matched energy as load, as far as it has any; (b) what is missing comes off the matched
    energy left in the hours that drew; (c) only then off the other hours. A draw at solver noise
    (`HOURLY_TIE_RTOL` of the largest) is no draw."""
    gone = back * draw / draw.sum()
    if matched_total <= 0:   # nothing matched is left
        return load - gone, np.zeros(len(load))
    drew = draw > HOURLY_TIE_RTOL * draw.max()
    own = np.where(drew, np.minimum(gone, np.maximum(matched, 0.0)), 0.0)   # (a)
    left = matched - own
    short = back - own.sum()
    for hours in (drew, ~drew):   # (b), (c)
        pool = np.where(hours, np.maximum(left, 0.0), 0.0)
        have = pool.sum()
        if have > 0:
            off = min(short, have)
            left = left - pool * (off / have)
            short -= off
    return load - gone, left


def _hourly(hourly: pd.DataFrame, clean_h: pd.Series, tz, cap: int, missing: str | None,
            back: float = 0.0, matched_total: float = 0.0) -> dict:
    """Per local hour, the weighted energy (Σ w·MW, the score's own basis): load, clean supply, the matched part,
    and ``weight_h``, the represented hours of the snapshots merged into that hour. A load not established in
    the hour nulls its load, clean and matched; an unestablished clean source nulls clean and matched. With
    electricity that came back (``back``, the period's), an unestablished clean source anywhere also nulls
    matched in every row: what each hour keeps of it depends on all of them."""
    total = len(hourly)
    if missing is not None:
        return {"rows": [], "total": total, "shown": 0, "truncated": total > 0, "reason": missing,
                "note": HOURLY_NOTE}
    load = hourly["load"].to_numpy(dtype=float)
    clean = clean_h.to_numpy(dtype=float)
    weight = hourly["w"].to_numpy(dtype=float)
    lnan = hourly["lnan"].to_numpy() > 0
    cnan = lnan | (hourly["cnan"].to_numpy() > 0)
    matched = np.minimum(load, clean)
    mnan = cnan
    if back > 0:
        load, matched = _less_returned(load, matched, hourly["draw"].to_numpy(dtype=float), back, matched_total)
        mnan = cnan | cnan.any()
    k = max(1, min(total, cap))
    start = 0
    if k < total:
        ones = np.ones(k)
        nulls = np.convolve(cnan.astype(float), ones, "valid")
        unmatched = np.convolve(np.where(mnan, 0.0, load - matched), ones, "valid")
        tol = HOURLY_TIE_RTOL * np.convolve(np.where(cnan, 0.0, np.abs(load)), ones, "valid").max()
        fewest = np.flatnonzero(nulls == nulls.min())
        start = int(fewest[np.argmax(unmatched[fewest] >= unmatched[fewest].max() - tol)])

    def v(x, null):
        return None if null else float(x)

    rows = [{"snapshot": _hour_label(hourly.index[j], tz), "weight_h": float(weight[j]),
             "load_mwh": v(load[j], lnan[j]), "clean_mwh": v(clean[j], cnan[j]),
             "matched_mwh": v(matched[j], mnan[j])}
            for j in range(start, min(total, start + k))]
    return {"rows": rows, "total": total, "shown": len(rows), "truncated": len(rows) < total,
            "reason": None, "note": HOURLY_NOTE}


def compute_cfe_score(n, cfg, *, result_df: Callable[..., Any] | None = None,
                      clean_carriers: list[str] | None = None, hourly: bool = False) -> dict | None:
    commercial = getattr(cfg, "commercial", None)
    p = _frame(n, "generators_t", "p")
    if not commercial or p is None:
        return None
    c = _lp._parse(commercial)
    d = definition(n, c, clean_carriers=clean_carriers)
    flags = list(d.flags)
    notes = d.notes
    site_buses = set(d.site_buses)
    loads = d.loads
    clean = d.clean
    onsite = d.onsite
    onsite_clean = d.onsite_clean
    sns = n.snapshots
    w = n.snapshot_weightings.objective.reindex(sns).to_numpy(dtype=float)

    # Loads behind the meter (served power; the set point before a solve).
    served = _frame(n, "loads_t", "p")
    load_mw = np.zeros(len(sns))
    load_nan = np.zeros(len(sns), dtype=bool)
    clean_nan = np.zeros(len(sns), dtype=bool)   # DC 27 PR1: hourly rows only; the score is unchanged
    missing: list[str] = []
    for l in loads:
        if served is not None and l in served.columns:
            col = served[l].reindex(sns).to_numpy(dtype=float)
            unknown = np.isnan(col) & d.at(l)
            if unknown.any():
                flags.append(f"load_not_established:{l}")   # never a silent 0 (F12)
                load_nan |= unknown
            load_mw += np.where(d.at(l), np.nan_to_num(col), 0.0)
        else:
            missing.append(f"load '{l}'")
            ps = _frame(n, "loads_t", "p_set")
            load_mw += np.where(d.at(l), ps[l].reindex(sns).to_numpy(dtype=float) if ps is not None
                                and l in ps.columns else float(n.loads.at[l, "p_set"] or 0.0), 0.0)
    # DC-07 S2: curtailed data-centre load was not consumed, so it is not in the CFE base.
    from services.solver import dc_curtailment as _dc_curt

    by_load, curt_flags = _dc_curt.curtailed_by_load(n)
    flags.extend(curt_flags)
    for l, mw in by_load.items():
        if l in loads:
            load_mw -= np.where(d.at(l), np.maximum(np.nan_to_num(mw.reindex(sns).to_numpy(dtype=float)), 0.0), 0.0)

    p0 = _frame(n, "links_t", "p0")

    def link_nan(link, what) -> np.ndarray:
        """Where the link's flow is not established. A save leaves out a table whose values are all the default 0
        (`dispatch_status.output_default`), so on a solved run a wholly empty `p0` means that every link was idle."""
        if p0 is None and link in n.links.index:
            return np.zeros(len(sns), dtype=bool)
        if p0 is None or link not in p0.columns:
            missing.append(f"{what} '{link}'")
            return np.zeros(len(sns), dtype=bool)
        return p0[link].reindex(sns).isna().to_numpy()

    # What the converters draw, and the electricity behind what they give back.
    conv = d.converters
    if conv.unfollowed:
        flags.append("converter_paths_not_followed")
        load_nan[:] = True
    conv_nan = np.zeros(len(sns), dtype=bool)
    draw_mw = np.zeros(len(sns))
    back_mw = np.zeros(len(sns))
    for link, e in conv.electric.items():
        link_nan(link, "converter")   # names one whose column is missing
        flow = (p0[link].reindex(sns).to_numpy(dtype=float) if p0 is not None and link in p0.columns
                else np.full(len(sns), 0.0 if p0 is None else np.nan))   # a wholly empty table: idle
        took = drawn(flow, e)
        gave = returned(flow, e, conv.returned[link]) if link in conv.returned else np.zeros(len(sns))
        unknown_draw = np.isnan(took) | np.isnan(gave)
        if unknown_draw.any():
            flags.append(f"load_not_established:{link}")
            load_nan |= unknown_draw
            conv_nan |= unknown_draw
        draw_mw += np.nan_to_num(took)
        back_mw += np.nan_to_num(gave)

    # Hourly rows: an unestablished curtailment nulls the load in every row (the series is read whole or not at all).
    hour_load_nan = load_nan | (_dc_curt.NOT_ESTABLISHED in curt_flags)

    def gen(names, *, clean_units=False) -> tuple[np.ndarray, np.ndarray]:
        """Summed output, and where any of it is not established (hourly rows only). A unit with no column is
        established nowhere; a clean one leaves no clean figure to serve, so it withholds the rows."""
        out = np.zeros(len(sns))
        nan = np.zeros(len(sns), dtype=bool)
        for g in names:
            if g in p.columns:
                col = p[g].reindex(sns)
                nan |= col.isna().to_numpy() & d.at(g)
                out += np.where(d.at(g), col.fillna(0.0).to_numpy(dtype=float).clip(min=0.0), 0.0)
            else:
                nan |= d.at(g)
                if clean_units:
                    missing.append(f"clean unit '{g}'")
        return out, nan

    total_site, site_nan = gen(onsite)
    clean_site, clean_site_nan = gen(onsite_clean, clean_units=True)

    exp_nan = link_nan(c.export_link, "export link") if c.export_link else np.zeros(len(sns), dtype=bool)
    exp = (p0[c.export_link].reindex(sns).fillna(0.0).to_numpy(dtype=float).clip(min=0.0)
           if c.export_link and p0 is not None and c.export_link in p0.columns
           else np.zeros(len(sns)))
    share = np.divide(clean_site, total_site, out=np.zeros(len(sns)), where=total_site > 0)
    consumed = clean_site - np.minimum(clean_site, exp * share)
    # A non-clean on-site unit reaches the clean figure only through the export's pro-rata share.
    clean_nan |= clean_site_nan | exp_nan | (site_nan & (exp > 0))

    offsite_mw, offsite_nan = gen(d.offsite_assets, clean_units=True)
    offsite = offsite_mw + d.offsite_baseload_mw
    clean_nan |= offsite_nan
    if any(f.startswith("ppa_volume_not_established:") for f in d.flags):   # a baseload PPA with no MW
        clean_nan[:] = True

    # Grid import × its carbon-free share.
    imp = np.zeros(len(sns))
    for link in d.import_links:
        clean_nan |= link_nan(link, "import link")
    if p0 is not None:
        for link in d.import_links:
            if link in p0.columns:
                imp += p0[link].reindex(sns).fillna(0.0).to_numpy(dtype=float).clip(min=0.0)
    grid = (np.zeros(len(sns)) if d.grid_cfe is None
            else imp * d.grid_cfe.to_numpy(dtype=float))
    # A share is read whole or not at all (`settlement_inputs._read`): one set but not readable leaves the import's
    # clean part unknown. With none set, the grid counts 0 by definition.
    if d.grid_cfe is None and c.grid_cfe_share_ref is not None:
        clean_nan |= imp > 0

    # Energy per row, summed into local hours, per investment period.
    hour = hour_keys(sns, c.timezone)
    tz = _lp._local_clock(sns, c.timezone).tz
    multi = isinstance(sns, pd.MultiIndex)
    period = np.asarray(sns.get_level_values(0)) if multi else np.full(len(sns), None)
    starts = np.asarray(~pd.Series(period).duplicated())
    frame = pd.DataFrame({"p": period, "h": hour, "load": (load_mw + draw_mw) * w, "nan": load_nan,
                          "draw": draw_mw * w, "back": back_mw * w, "w": w,
                          "thrown": thrown_away(n, conv.product) * w,
                          "left": left_in_stores(n, conv.product, starts),
                          "lnan": hour_load_nan, "cnan": clean_nan, "xnan": conv_nan,
                          "store_h": n.snapshot_weightings.stores.reindex(sns).to_numpy(dtype=float),
                          "onsite": consumed * w, "offsite": offsite * w, "grid": grid * w})
    per_period: dict = {}
    groups = list(frame.groupby("p", sort=True)) if multi else [(None, frame)]
    cap = min(MAX_HOURLY_ROWS, MAX_HOURLY_ROWS_RESPONSE // max(1, len(groups)))
    why = HOURLY_MISSING.format(what=missing[0]) if missing else None
    want_hourly = hourly
    for p_key, part in groups:
        hourly = part.groupby("h")[["load", "onsite", "offsite", "grid", "draw", "w", "lnan", "cnan"]].sum()
        clean_h = hourly["onsite"] + hourly["offsite"] + hourly["grid"]
        draw = float(part["draw"].sum())
        back = min(float(part["back"].sum()), draw)
        load_total = float(hourly["load"].sum()) - back
        if load_total <= 1e-9 * draw:      # all of it came back: nothing was used
            load_total = 0.0
        matched = max(float(np.minimum(hourly["load"], clean_h).sum()) - back, 0.0)
        years = float(part["w"].sum()) / max(float(part["store_h"].sum()), 1e-12)
        key = "_" if p_key is None else str(int(p_key))
        if load_total <= 0:
            flags.append(f"no_site_load:{key}")
        unknown_load = bool(part["nan"].any())      # per period (R2-3)
        per_period[key] = {
            "score": None if load_total <= 0 or unknown_load else matched / load_total,
            "load_mwh": load_total, "clean_mwh": float(clean_h.sum()),
            "matched_mwh": matched,
            "onsite_clean_consumed_mwh": float(hourly["onsite"].sum()),
            "offsite_ppa_mwh": float(hourly["offsite"].sum()),
            "grid_clean_mwh": float(hourly["grid"].sum()),
            "converter_draw_mwh": draw, "returned_mwh": back,
            "not_used_mwh": float(part["thrown"].sum()) + max(float(part["left"].sum()), 0.0) * years,
            "hours": int(len(hourly)),
        }
        if want_hourly:
            # With a way back, an unknown converter flow leaves what came back unknown, and so every row.
            if conv.returned and part["xnan"].any():
                hourly["lnan"] = 1
            per_period[key]["hourly"] = _hourly(hourly, clean_h, tz, cap, why, back, matched)
    return {"per_period": per_period, "flags": sorted(set(flags)), "notes": notes,
            "clean_carriers": sorted(clean), "site_buses": sorted(site_buses),
            "site_loads": loads, "onsite_clean_generators": onsite_clean,
            "words": _words(n, d, per_period)}
