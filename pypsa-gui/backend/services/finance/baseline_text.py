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
#: ``start_size_not_charged:<asset>:<size>`` (E1-14).
_START_TEXT = ("{a}: {size} is already there, so the case does not charge it; only the size added is "
               "bought. Its upkeep is on both sides, and its renewal is left out on both. If the project buys "
               "it, say so under Start sizes in the finance inputs.")
#: ``start_size_unanswered:<asset>:<size>:<EUR>`` (E1-14).
_START_ASK = ("{a} starts at {size}, worth {eur} EUR. Is that size already there, or does the project buy it? Say so "
              "under Start sizes in the finance inputs: until then the NPV and the IRR are not established.")
_GROWTH_TEXT = ("{label} in {year} is a placeholder (the example's value for the same stage, "
                "not set for this year): the plan and this case rest on it.")


#: A no-load plant's flag -> the `no_load_basis` the report serves (template-e2e 64):
#: the one list of them (finance_case adds them, report.py words them).
NO_LOAD_BASIS = {"counterfactual_no_plant": "no_plant",
                 "counterfactual_existing_only": "existing_only"}
#: Flags the counterfactual's basis sentence states (report.BASIS_TEXT), so they
#: have no note of their own.
STATED_BY_BASIS = frozenset(NO_LOAD_BASIS)


def flag_text(flag: str) -> str | None:
    """A baseline or growth-placeholder flag in plain words for the IC view;
    None for any other flag."""
    code, _sep, asset = flag.partition(":")
    if code in STATED_BY_BASIS:
        return None
    if code == "growth_placeholder":
        kind, _sep, year = asset.rpartition("_")
        return _GROWTH_TEXT.format(label=_GROWTH_LABELS.get(kind, kind), year=year)
    if code == "start_size_not_charged":
        name, _sep, size = asset.rpartition(":")
        return _START_TEXT.format(a=name, size=size)
    if code == "start_size_unanswered":
        name, size, eur = asset.rsplit(":", 2)
        return _START_ASK.format(a=name, size=size, eur=f"{float(eur):,.0f}")
    tpl = _PLAIN.get(code)
    return tpl.format(a=asset) if tpl else None
