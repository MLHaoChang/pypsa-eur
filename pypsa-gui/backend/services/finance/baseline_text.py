"""The investment case's flags in plain words: the site-today baseline's
(`services.results.baseline` plans the baseline; the finance report states its
flags, so the wording lives here, on the finance side of the tripwire) and the
growth placeholders of an example built for entered planning years (E1)."""
from __future__ import annotations

_PLAIN = {
    "baseline_typing_mismatch": "{a} has no typed cost; treated as a new investment. "
                                "Type overnight 0 if it already exists.",
    "baseline_free_capacity": "{a} adds capacity typed at no cost (overnight 0); the baseline "
                              "removes the addition, so the case gets its value for free. "
                              "Type its cost.",
    "baseline_island_rows_relaxed": "The site as it stands cannot meet the island requirements "
                                    "without the new builds, so it is compared without them: "
                                    "the island capability is part of what the investment buys.",
    "counterfactual_baseline_unserved": "The site as it stands today cannot serve {a} "
                                        "without the new builds, and no reference purchase "
                                        "prices it: the comparison is not established.",
    "counterfactual_baseline_shed_unknown": "Whether the site as it stands today serves {a} is "
                                            "not known (no record of its shed), so the "
                                            "comparison is not established.",
    "connection_envelope_network_only": "Valued under the network's non-firm envelope in {a}, "
                                        "while the connection agreement is firm (or not "
                                        "stated): the connection lines price no curtailment.",
    "counterfactual_product_loads": "{a} is a product the site makes with its own process: "
                                    "there is nothing to buy in, so the comparison needs the "
                                    "site as it stands today (a baseline re-solve).",
    "co2_price_not_applied": "The CO2 price cannot be applied to this comparison, so the "
                             "avoided CO2 cost is not established.",
}

#: ``growth_placeholder:<kind>_<year>`` (``routers.results._ic_growth_flags``):
#: the growth input in words.
_GROWTH_LABELS = {"it_mw": "The IT load", "energized_mw": "The energized import",
                  "h2_offtake_mw": "The H2 offtake", "load_scale": "The load growth",
                  "nh3_delivery_tpd": "The NH3 delivery"}
#: ``baseline_targets_left_out:<ids>`` (E1-16; ``baseline.climate_targets``).
_TARGETS = {"co2_limit": "CO2 limit", "renewable_share": "minimum renewable share",
            "clean_energy_share": "minimum clean energy share"}
_TARGETS_TEXT = ("The {targets} of the project {do} not apply to the site as it stands today. The comparison assumes that the "
                 "site may go on as it is.")
#: ``baseline_shed:<cause>:<MWh a year>:<EUR a year>``: what today's site cannot serve and why.
_SHED_CAUSE = {"connection": "its grid connection is full in those hours",
               "supply": "its existing plant and grid supply are too small in those hours"}
_SHED_TEXT = ("The site as it stands today can't serve up to {mwh} MWh a year that the project serves, because {cause}. The "
              "case counts this in favour of the project: {eur} a year at the project's value of lost load, {voll}/MWh.")
#: ``project_sheds_more:<MWh a year>:<EUR a year>``: load the plan leaves unserved and today's site serves.
_PROJECT_SHED_TEXT = ("The project leaves up to {mwh} MWh a year unserved that the site as it stands today serves. The "
                      "case counts this against the project: {eur} a year at the project's value of lost load, {voll}/MWh.")
#: Case flags whose sentence is information, not a caution (UX): shown muted.
PLAIN_NOTES = ("baseline_targets_left_out", "project_sheds_more")


def _shed_figures(mwh: str, eur: str, currency: str) -> dict[str, str]:
    from services.reports.chapters import MONEY_SYMBOL, fmt_money_short

    voll = float(eur) / float(mwh)
    return {"mwh": f"{float(mwh):,.0f}", "eur": fmt_money_short(float(eur), currency),
            "voll": f"{MONEY_SYMBOL.get(currency, currency)}\u00a0{voll:,.0f}"}


#: ``start_size_not_charged:<asset>:<size>`` (E1-14).
_START_TEXT = ("{size} of “{a}” is already on the site, so the case charges only the size that is added. Its upkeep "
               "counts on both sides. Its replacement at the end of its life counts on neither.")
#: ``start_size_bought:<asset>:<size>`` (E1-14).
_START_BOUGHT = "The project buys the {size} that “{a}” starts with, so the case charges the full size."
#: ``start_size_unanswered:<asset>:<size>:<EUR>`` (E1-14).
_START_ASK = ("“{a}” starts at {size}, worth {eur}. Is that size already on the site, or does the project buy it? The "
              "NPV, the IRR and the LCOE need the answer.")
_GROWTH_TEXT = ("{label} in {year} is a placeholder (the example's value for the same stage, "
                "not set for this year): the plan and this case rest on it.")


#: A no-load plant's flag -> the `no_load_basis` the report serves (template-e2e 64):
#: the one list of them (finance_case adds them, report.py words them).
NO_LOAD_BASIS = {"counterfactual_no_plant": "no_plant",
                 "counterfactual_existing_only": "existing_only"}
#: Flags the counterfactual's basis sentence states (report.BASIS_TEXT), so they
#: have no note of their own.
STATED_BY_BASIS = frozenset(NO_LOAD_BASIS)


#: A start size flag's stored answer and its sentence.
_START_TOLD = {"start_size_not_charged": ("there", _START_TEXT), "start_size_bought": ("bought", _START_BOUGHT)}


def flag_text(flag: str, currency: str = "EUR") -> str | None:
    """A baseline or growth-placeholder flag in plain words for the IC view;
    None for any other flag."""
    code, _sep, asset = flag.partition(":")
    if code in STATED_BY_BASIS:
        return None
    if code == "growth_placeholder":
        kind, _sep, year = asset.rpartition("_")
        return _GROWTH_TEXT.format(label=_GROWTH_LABELS.get(kind, kind), year=year)
    if code == "baseline_targets_left_out":
        ids = asset.split(",")
        return _TARGETS_TEXT.format(targets=" and the ".join(_TARGETS.get(t, t) for t in ids),
                                    do="do" if len(ids) > 1 else "does")
    if code == "baseline_shed":
        cause, mwh, eur = asset.split(":")
        return _SHED_TEXT.format(cause=_SHED_CAUSE.get(cause, cause), **_shed_figures(mwh, eur, currency))
    if code == "project_sheds_more":
        return _PROJECT_SHED_TEXT.format(**_shed_figures(*asset.split(":"), currency))
    if code in _START_TOLD:
        name, _sep, size = asset.rpartition(":")
        return _START_TOLD[code][1].format(a=name, size=size)
    if code == "start_size_unanswered":
        from services.reports.chapters import fmt_money_short

        name, size, eur = asset.rsplit(":", 2)
        return _START_ASK.format(a=name, size=size, eur=fmt_money_short(float(eur), currency))
    tpl = _PLAIN.get(code)
    return tpl.format(a=asset) if tpl else None


def start_size_rows(flags, currency: str = "EUR") -> list[dict]:
    """The case's start sizes for the reader's answer (E1-14): asset, size, cost and `answer`
    (`there`, `bought` or None), with the sentence `flag_text` writes for each."""
    rows = []
    for f in flags:
        code, _sep, rest = f.partition(":")
        if code == "start_size_unanswered":
            name, size, eur = rest.rsplit(":", 2)
            rows.append({"asset": name, "size": size, "cost": float(eur), "answer": None, "note": flag_text(f, currency)})
        elif code in _START_TOLD:
            name, _sep, size = rest.rpartition(":")
            rows.append({"asset": name, "size": size, "cost": None, "answer": _START_TOLD[code][0], "note": flag_text(f)})
    return rows
