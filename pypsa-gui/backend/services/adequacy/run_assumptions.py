"""The run inputs a study falls back on when the project does not set them
(template-e2e 08, DECISION-GAPS-1: nothing silent).

``run_assumptions`` is the one place that names them. Readiness raises each
row before the run (``flow_service``), the study's run record carries them,
and the report prints them — so the value the run used is the value the user
was shown. The function only reads; the engines keep their own fallbacks and
arithmetic, and these rows describe exactly those fallbacks:

* ``mc_draws`` / ``site_archetype`` — ``reliability_goal.effective_goal``,
  any source but ``stored``;
* per-carrier outage rate and repair time — ``occurrence.resolve_outage_params``
  (``carrier_default``, or an asset rate whose repair time is the carrier's);
* link efficiency — a value ``eh_stages.link_attr_series`` falls back on
  (``LINK_EFFICIENCY_DEFAULT``, lossless), and a conversion Link (its two
  buses carry different carriers) at exactly 1.0: PyPSA fills a blank
  efficiency with 1.0 on import, and lossless conversion is never measured.
  Slack and study-internal Links are left out.
"""

from __future__ import annotations

import math
import re
from typing import Any

import pandas as pd

from services.adequacy.assumed_ranges import SOURCE as RANGE_SOURCE

GOAL_SECTION = "scenarios"
ASSET_SECTION = "assets"
CARD = "reliability"

_COMPONENTS = (
    ("generators", "Generator", "generating units"),
    ("storage_units", "StorageUnit", "storage units"),
    ("links", "Link", "links"),
    # A split storage takes its outage rate from its Store, as the Monte Carlo
    # does (mc.py, eh_readiness); other Stores have none.
    ("stores", "Store", "storage units"),
)


def _row(
    key: str,
    label: str,
    value: Any,
    shown: str,
    source: str,
    reason: str,
    section: str,
    *,
    component: str = "",
    entity: str = "",
    field: str = "",
) -> dict:
    return {
        "key": key,
        "label": label,
        "value": value,
        "shown": shown,
        "source": source,
        "reason": reason,
        "section": section,
        "card": CARD,
        "component": component,
        "entity": entity,
        "field": field,
    }


def _plain(raw: str) -> str:
    text = str(raw).replace("_", " ").strip()
    return text[:1].upper() + text[1:]


# The outage-rate bases in words (the asset form's `outage_rate_basis` values).
BASIS_WORDS = {
    "FOR": "forced outage rate",
    "EFORd": "forced outage rate on demand",
}
_BASIS_RE = re.compile(r"\b(" + "|".join(BASIS_WORDS) + r")\b")


def _basis(code: str) -> str:
    return BASIS_WORDS.get(code, code)


def _plain_source(source: str) -> str:
    """A carrier default's citation in words: bases spelled out, ≈ as "about"."""
    text = _BASIS_RE.sub(lambda m: BASIS_WORDS[m.group(1)], source)
    return text.replace("≈", "about").strip()


def _number(v: float) -> str:
    return str(int(v)) if float(v).is_integer() else f"{v:g}"


def _goal_rows(cfg: Any, template: dict | None) -> list[dict]:
    from services.reliability_goal import STORED, TEMPLATE, effective_goal

    goal = effective_goal(cfg if cfg is not None else {}, template)
    out: list[dict] = []
    for key, label in (
        ("mc_draws", "Simulation runs per reliability check"),
        ("site_archetype", "Site type"),
    ):
        g = goal[key]
        if g["source"] == STORED:
            continue
        value = g["value"]
        reason = (
            "the template's recommendation"
            if g["source"] == TEMPLATE
            else "the engine default"
        )
        shown = f"{value} runs" if key == "mc_draws" else _plain(value)
        out.append(
            _row(key, label, value, shown, g["source"], reason, GOAL_SECTION, field=key)
        )
    return out


def _carrier_label(n, carrier: str) -> str:
    nice = n.carriers["nice_name"].get(carrier)
    if isinstance(nice, str) and nice.strip():
        return nice.strip()
    return _plain(carrier) if carrier else "Unnamed carrier"


def _range_row(component: str, names: list[str], choice: str, found) -> dict:
    """The units of one kind on one assumed range (ASSUMED-RANGE-1): both cases of it. ``choice``: their class, or
    "own" where the cases are typed on the asset."""
    from services.adequacy.assumed_ranges import CLASSES, OWN

    own = choice == OWN
    who = ", ".join(f"“{x}”" for x in names[:5]) + (
        f" and {len(names) - 5} more" if len(names) > 5 else ""
    )
    kind = CLASSES[choice].label if choice in CLASSES else None

    def case(end) -> str:
        per_year, hours = end.failures_per_year, end.hours_to_repair
        if choice in CLASSES and CLASSES[choice].by_length:  # calculated, not quoted
            per_year, hours = float(f"{per_year:.3g}"), float(f"{hours:.3g}")
        return f"{_number(per_year)} failures a year, {_number(hours)} h to repair each"

    if found is None:
        shown = "the good and bad case cannot be read"
    else:
        bad = "no bad case" if found.bad is None else f"bad case {case(found.bad)}"
        shown = f"good case {case(found.good)}; {bad}"
    return _row(
        f"outage_range:{component}:{names[0]}",
        f"Failure data, {kind[:1].lower()}{kind[1:]} ({who})"
        if kind
        else f"Failure data of {who}",
        None if found is None or found.bad is None else found.bad.out,
        shown,
        RANGE_SOURCE,
        f"a good and a bad case are entered on {'it' if len(names) == 1 else 'them'}, and both are simulated"
        if own
        else "no failure data was entered, so both cases are simulated",
        ASSET_SECTION,
        component=component,
        entity=", ".join(names),
        field="outage_range",
    )


def _outage_rows(n) -> list[dict]:
    from services.adequacy.assumed_ranges import OWN
    from services.adequacy.occurrence import (
        CARRIER_DEFAULTS,
        _is_set,
        resolve_outage_params,
    )

    from services.solver.storage_inventory import SPLIT, list_storages

    out: list[dict] = []
    for attr, component, noun in _COMPONENTS:
        df = getattr(n, attr)
        if attr == "stores":
            split = {e.name for e in list_storages(n) if e.layout == SPLIT}
            df = df[df.index.isin(split)]
            if df.empty:
                continue
        params = resolve_outage_params(n, attr)
        carriers = df["carrier"].astype(str).str.strip().str.lower()
        groups: dict[tuple[str, str], list[str]] = {}
        no_basis: list[str] = []
        # One row per kind and pair of cases: units with other values have a row of their own.
        ranged: dict[tuple, list[str]] = {}
        for name in df.index:
            src = params.at[name, "source"]
            # "Outages already in availability" zeroes the rate the run uses,
            # so nothing about that unit's outages is assumed.
            if params.at[name, "outages_in_availability"]:
                continue
            if src == RANGE_SOURCE:
                choice = str(df.at[name, "outage_range"]).strip()
                same = (choice, carriers[name] if choice == OWN else "")
                ranged.setdefault((*same, params.at[name, "range"]), []).append(
                    str(name)
                )
            elif src == "carrier_default":
                groups.setdefault(("rate", carriers[name]), []).append(str(name))
            # Otherwise the unit has its own rate (source "asset") or none at
            # all, and then its carrier has no default either.
            elif (
                not _is_set(
                    df.at[name, "mttr_hours"] if "mttr_hours" in df.columns else None
                )
                and carriers[name] in CARRIER_DEFAULTS
            ):
                groups.setdefault(("mttr", carriers[name]), []).append(str(name))
            if src == "asset" and not _is_set(
                df.at[name, "outage_rate_basis"]
                if "outage_rate_basis" in df.columns
                else None
            ):
                no_basis.append(str(name))
        for (choice, _carrier, found), names in ranged.items():
            out.append(_range_row(component, names, choice, found))
        for (kind, carrier), names in groups.items():
            d = CARRIER_DEFAULTS[carrier]
            what = _carrier_label(n, carrier)
            reason = (
                f"the typical value for {what.lower()} units, {_plain_source(d.source)}"
            )
            entity = ", ".join(names)
            if kind == "rate":
                out.append(
                    _row(
                        f"outage_rate:{component}:{carrier}",
                        f"Outage rate of {what.lower()} {noun} ({', '.join(names)})",
                        d.rate,
                        f"{_number(d.rate * 100)} % {_basis(d.basis)}, repair {_number(d.mttr_hours)} h",
                        "carrier_default",
                        reason,
                        ASSET_SECTION,
                        component=component,
                        entity=entity,
                        field="outage_rate_value",
                    )
                )
            else:
                out.append(
                    _row(
                        f"mttr:{component}:{carrier}",
                        f"Repair time of {what.lower()} {noun} ({', '.join(names)})",
                        d.mttr_hours,
                        f"{_number(d.mttr_hours)} h",
                        "carrier_default",
                        reason,
                        ASSET_SECTION,
                        component=component,
                        entity=entity,
                        field="mttr_hours",
                    )
                )
        if no_basis:
            # resolve_outage_params reads an asset rate without a basis as FOR.
            out.append(
                _row(
                    f"outage_basis:{component}",
                    f"Outage rate basis of {noun} ({', '.join(no_basis)})",
                    "FOR",
                    _basis("FOR"),
                    "default",
                    "an outage rate without a basis is read as a forced outage rate",
                    ASSET_SECTION,
                    component=component,
                    entity=", ".join(no_basis),
                    field="outage_rate_basis",
                )
            )
    return out


def _efficiency_rows(n) -> list[dict]:
    from models.energy_hub import EH_INTERNAL_ROLES
    from services.adequacy.eh_stages import LINK_EFFICIENCY_DEFAULT, link_attr_series
    from services.adequacy.slack import is_slack_name

    links = n.links
    bus_carrier = n.buses["carrier"].astype(str)
    out: list[dict] = []
    for name in links.index:
        role = str(links.at[name, "eh_role"]) if "eh_role" in links.columns else ""
        if is_slack_name(str(name)) or role in EH_INTERNAL_ROLES:
            continue
        _, fell_back = link_attr_series(n, name, "efficiency", LINK_EFFICIENCY_DEFAULT)
        if fell_back:
            reason = "no efficiency is set, so the study reads it as lossless"
        elif (
            name not in n.links_t.efficiency.columns
            and bus_carrier.get(links.at[name, "bus0"])
            != bus_carrier.get(links.at[name, "bus1"])
            and float(links.at[name, "efficiency"]) == LINK_EFFICIENCY_DEFAULT
        ):
            reason = (
                "a conversion at exactly 100 % is the value a blank efficiency gets"
            )
        else:
            continue
        out.append(
            _row(
                f"efficiency:{name}",
                f"Conversion efficiency of {name}",
                LINK_EFFICIENCY_DEFAULT,
                "100 % (lossless)",
                "default",
                reason,
                ASSET_SECTION,
                component="Link",
                entity=str(name),
                field="efficiency",
            )
        )
    return out


def voll_is_set(cfg: Any) -> bool:
    """A usable VOLL: a finite number above 0. Missing, None, NaN, inf and
    0 are "not set" — never priced as 0.0 (template-e2e 06)."""
    get = cfg.get if isinstance(cfg, dict) else (lambda k: getattr(cfg, k, None))
    try:
        v = float(get("voll"))
    except (TypeError, ValueError):
        return False
    return math.isfinite(v) and v > 0


def voll_missing_row() -> dict:
    """The row a surface that serves unpriced figures carries (GK B Q1)."""
    return _row(
        "voll",
        "Value of lost load",
        None,
        "not set",
        "missing",
        "unserved energy is not priced, so every cost of it is left blank",
        GOAL_SECTION,
        field="voll",
    )


def common_cause_row(note: str) -> dict:
    """The row a surface that does not model the project's stored
    common-cause groups carries (DC chain 72 PR 1b): ``note`` is
    ``ram_inputs.not_modelled_note``'s."""
    return _row(
        "common_cause",
        "Common-cause groups",
        None,
        note,
        "not_modelled",
        "stored with the project; this view treats their members as independent",
        ASSET_SECTION,
    )


def maintenance_row(note: str) -> dict:
    """The row a surface that does not model the project's stored
    maintenance windows carries (DC chain 72 PR 2b): ``note`` is
    ``ram_inputs.maintenance_note``'s."""
    return _row(
        "maintenance_windows",
        "Maintenance windows",
        None,
        note,
        "not_modelled",
        "stored with the project; this view treats every unit as available "
        "outside its random failures",
        ASSET_SECTION,
    )


def loads_off_rows(n) -> list[dict]:
    """One row naming the loads that are switched off: they draw nothing, so
    no figure counts them (``demand.loads_in_service``)."""
    from services.adequacy.demand import loads_off, off_words

    off = loads_off(n)
    if not off:
        return []
    return [
        _row(
            "loads_off",
            "Loads switched off",
            off,
            off_words(off),
            "user",
            "they draw nothing, so no shortfall, peak or energy counts them",
            ASSET_SECTION,
            component="Load",
            entity=off[0] if len(off) == 1 else "",
            field="active",
        )
    ]


def cable_length_rows(n) -> list[dict]:
    """The cables whose length nobody has stated, and those with a template's assumed length, one row each."""
    from services.adequacy.assumed_ranges import LENGTH_COL, machine_class
    from services.adequacy.occurrence import resolve_outage_params
    from services.asset_schema import provenance

    out = []
    if "outage_range" not in n.links.columns:
        return out
    source = resolve_outage_params(n, "links")["source"]
    for name in n.links.index[source == RANGE_SOURCE]:
        cls = machine_class(n.links.loc[name])
        if cls is None or cls.by_length is None:
            continue
        km = pd.to_numeric(n.links.loc[name].get(LENGTH_COL), errors="coerce")
        said = provenance.get(n, "Link", str(name)).get(LENGTH_COL) or {}
        if pd.notna(km) and said.get("status") != "default":
            continue
        bad = cls.range.bad.failures_per_year * cls.range.bad.hours_to_repair
        out.append(
            _row(
                f"cable_length:{name}",
                f"Length of the cable “{name}”",
                None if pd.isna(km) else float(km),
                "not stated" if pd.isna(km) else f"{_number(float(km))} km",
                "assumed",
                f"the good case assumes 1 km, the bad case {bad:.0f} hours out of service a year"
                if pd.isna(km)
                else "a longer cable fails more often",
                ASSET_SECTION,
                component="Link",
                entity=str(name),
                field=LENGTH_COL,
            )
        )
    return out


def feeder_pair_rows(n) -> list[dict]:
    """The feeders of one must-stay-on load of which nobody has stated whether they can fail together."""
    from services.adequacy.feeder_pairs import SHARED_COL, in_doubt
    from services.adequacy.link_supply import loop_scope
    from services.adequacy.rare_outages import quoted

    try:
        rows = loop_scope(n, keep_zero_capacity=True).critical_feeders
    except Exception:  # noqa: BLE001 - the study itself reports a network it cannot read
        return []
    return [
        _row(
            f"feeders_together:{group[0]}",
            f"Whether {quoted(group)} can fail together",
            None,
            "not stated",
            "assumed",
            "a goal that is reached only because they fail independently stays undecided",
            ASSET_SECTION,
            component="Link",
            entity=group[0],
            field=SHARED_COL,
        )
        for group, said in in_doubt(n, rows).items()
        if not said
    ]


def gas_supply_rows(n) -> list[dict]:
    """What nobody has stated of the site's gas supply, one row each; empty without a machine on piped gas."""
    from services.adequacy import gas_line

    said = gas_line.state(n)
    if not said["machines"]:
        return []

    def row(key: str, label: str, shown: str, reason: str) -> dict:
        return _row(
            key, label, None, shown, "assumed", reason, "connection", field="gas_supply"
        )

    out = []
    if not said["can_be_cut"]:
        out.append(
            row(
                "gas_contract",
                "Gas supply",
                "different answers are set on the buses of this site"
                if "can_be_cut" in said["mixed"]
                else "not stated whether the supplier may cut it",
                "the result assumes not, and says so where the goal depends on it",
            )
        )
    if said["good"] and not said["country"]:
        hours = said["bad"]["failures_per_year"] * said["bad"]["repair_hours"]
        out.append(
            row(
                "gas_country",
                "Country of the site, for its gas supply",
                "different countries are set on the buses of this site"
                if "country" in said["mixed"]
                else "not set",
                f"the bad case counts {hours:.2g} h a year without gas, the worst published figure",
            )
        )
    return out


def run_assumptions(n, cfg: Any, template: dict | None) -> list[dict]:
    """The rows, goal fields first. ``n`` None (no network loaded) gives the
    goal rows alone; ``cfg`` is a SolverConfig or its dict."""
    rows = _goal_rows(cfg, template)
    if n is not None:
        rows += (
            _outage_rows(n)
            + _efficiency_rows(n)
            + loads_off_rows(n)
            + gas_supply_rows(n)
            + cable_length_rows(n)
            + feeder_pair_rows(n)
        )
    return rows


def study_assumptions(
    rows: list[dict], goal_sources: dict[str, str], requested: dict[str, Any]
) -> list[dict]:
    """The rows a study run records. A goal field the request set to a value
    of its own (``override``, ``eh_request_with_goal``) was chosen for that
    run, so its row goes; one the request merely repeated is still the
    assumed value."""
    out = []
    for r in rows:
        key = r["field"] if r["section"] == GOAL_SECTION else None
        if (
            key
            and goal_sources.get(key) == "override"
            and requested.get(key) != r["value"]
        ):
            continue
        out.append(r)
    return out
