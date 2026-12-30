"""E5-21: why the effect of solar and wind ageing is not known, in one sentence.

The frontend says the same from `investment/ageingReasons.json`; a test holds
the two together.
"""

from __future__ import annotations

import re

SENTENCE = "Not established: the effect of solar and wind ageing is not known, because {reason}."

#: reason -> (because, next step; "" where there is none to give)
REASONS: dict[str, tuple[str, str]] = {
    "no_solve_left_in_run_budget": (
        "this run had no optimisation left for it",
        "Run the investment case again from Results.",
    ),
    "aged_solve_failed_infeasible": (
        "with less output from solar and wind, this design can't serve the load "
        "or keep its yearly targets{targets}",
        "Add capacity or lower a target, then run again.",
    ),
    "aged_solve_failed": (
        "the optimisation with aged output ended without an answer",
        "",
    ),
    "island_rule_dropped": (
        "the optimisation with aged output left out the reserves for running without the grid",
        "",
    ),
    "other": ("the case could not be built with aged output", ""),
}

#: The yearly targets by the names their pages give them. A constraint of the
#: network itself is named as it is.
TARGETS: dict[str, str] = {
    "min_renewable_fraction": "Minimum renewable fraction",
    "min_cfe_share": "Carbon-free energy target",
    "co2_limit_t_per_yr": "CO₂ limit",
    "import_energy_cap_mwh_per_year": "Yearly import cap",
    "ens_cap_permyriad": "ENS target",
}

#: An ageing code, with any section it is prefixed by. Items of a list are
#: apart by ", " or "; "; the targets inside one by "," alone.
_CODE = re.compile(r"(?:[A-Za-z_]+:)*ageing_not_established:(.*?)(?=; |, |$)")


def ageing_words(reason: str) -> str:
    """The sentence for `reason`, the part after `ageing_not_established:`."""
    code, _, rest = reason.partition(":")
    targets = ""
    if code == "aged_solve_failed":
        condition, _, named = rest.partition(":")
        if condition.startswith("infeasible"):
            code = "aged_solve_failed_infeasible"
            names = [
                f"“{TARGETS.get(t, t)}”"
                for t in named.removeprefix("targets=").split(",")
                if t
            ]
            targets = f" ({', '.join(names)})" if names else ""
    because, step = REASONS.get(code, REASONS["other"])
    said = SENTENCE.format(reason=because.format(targets=targets))
    return f"{said} {step}" if step else said


def ageing_note(text: str) -> str:
    """`text` with every ageing code in it said as its sentence, each once."""
    if "ageing_not_established:" not in text:
        return text
    said = _CODE.sub(lambda m: ageing_words(m.group(1)), text)
    return "; ".join(dict.fromkeys(said.split("; ")))
