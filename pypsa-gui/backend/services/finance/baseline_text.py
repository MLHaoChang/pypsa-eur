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
    "critical_loads_differ": "The electrical model and the reliability study don't mark the same "
                             "loads as critical: {a}. The value per MWh of critical load uses "
                             "the reliability study's marks. Mark the same loads in both.",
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
_GROWTH_TEXT = ("{label} in {year} is a placeholder (the example's value for the same stage, "
                "not set for this year): the plan and this case rest on it.")


#: A no-load plant's flag -> the `no_load_basis` the report serves (template-e2e 64):
#: the one list of them (finance_case adds them, report.py words them).
NO_LOAD_BASIS = {"counterfactual_no_plant": "no_plant",
                 "counterfactual_existing_only": "existing_only"}
#: Flags the counterfactual's basis sentence states (report.BASIS_TEXT), so they
#: have no note of their own.
STATED_BY_BASIS = frozenset(NO_LOAD_BASIS)


#: The site as it stands, planned without real starts and stops, then checked with them (`process_uc.binary_check`).
_SITE_CHECK = {
    "ok": "Checked with real starts and stops, the site as it stands costs at most 2 % more to run, with no extra "
          "shortfall.",
    "flagged": "Checked with real starts and stops, the site as it stands costs over 2 % more to run or misses more "
               "of its load. The savings of this case leave that out.",
    "unverified": "The check of the site as it stands with real starts and stops gave no answer for at least one "
                  "period.",
}


def _rough(x: float) -> float:
    """An estimate to two digits, so it reads as one."""
    return float(f"{x:.2g}")


def starts_notes(flags, npv: float | None, currency: str) -> list[str]:
    """What the two solves behind the comparison say about it (`services.results.starts_flags`): the precision of
    the plan and of the site as it stands, against the case's own NPV, and each plant that site cannot run."""
    out = []
    for flag in flags:
        code, _sep, rest = str(flag).partition(":")
        plant, _bar, period = rest.rpartition("|")
        when = "" if period == "0" else f" in {period}"
        if code == "plan_precision_eur":
            error = float(rest)
            text = (f"The plan and the site as it stands are each solved to a small remaining gap. Together the gaps "
                    f"can move the NPV by about {_rough(error):,.0f} {currency}, before tax.")
            if npv is not None and abs(npv) <= error:
                text += " That reaches past zero, so this case does not decide whether the project pays."
            out.append(text)
        elif code == "plan_precision_unknown":
            out.append("How far the plan or the site as it stands is from its best possible operation is not known, so "
                       "the precision of the NPV is not known either.")
        elif code == "plan_precision_shared":
            out.append("The site's cost is shared between several parties. How much of the solver's remaining gap "
                       "falls on this party is not known, so the precision of its NPV is not known either.")
        elif code == "plan_without_real_starts":
            out.append("The plan lets process units run below their minimum load, because no plan with real starts "
                       "and stops was found or asked for. The site as it stands is solved the same way. How far this "
                       "moves the NPV is not known.")
        elif code == "site_starts_check":
            out.append(_SITE_CHECK[rest])
        elif code == "site_plant_below_minimum":
            out.append(f"The site as it stands does not run “{plant}”{when}: on average the delivery is below what the "
                       "unit makes at its minimum load. The savings of this case include that.")
        elif code == "site_plant_not_run":
            out.append(f"The site as it stands does not run “{plant}”{when}: with what it has today, buying the product "
                       "costs less or the unit cannot keep running. The savings of this case include that.")
    return out


def flag_text(flag: str) -> str | None:
    """A baseline or growth-placeholder flag in plain words for the IC view;
    None for any other flag."""
    code, _sep, asset = flag.partition(":")
    if code in STATED_BY_BASIS:
        return None
    if code == "growth_placeholder":
        kind, _sep, year = asset.rpartition("_")
        return _GROWTH_TEXT.format(label=_GROWTH_LABELS.get(kind, kind), year=year)
    tpl = _PLAIN.get(code)
    return tpl.format(a=asset) if tpl else None
