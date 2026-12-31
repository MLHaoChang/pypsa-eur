"""E5-21: why the effect of solar and wind ageing is not known, in one sentence.

The frontend says the same from `investment/ageingReasons.json`; a test holds
the two together.
"""

from __future__ import annotations

import re

SENTENCE = "Not established: the effect of solar and wind ageing is not known, because {reason}."

_TIME_LIMIT = (
    "Raise the time limit in Solver settings (Expert), on the Solver tab or under "
    "“Unit Commitment (MIP)” on the Dispatch tab"
)

#: reason -> (because, next step; "" where there is none to give)
REASONS: dict[str, tuple[str, str]] = {
    "no_solve_left_in_run_budget": (
        "this run had no optimisation left for it",
        "Run the investment case again from Results.",
    ),
    "aged_solve_failed_infeasible": (
        "with less output from solar and wind, this design can't serve the load "
        "or keep its yearly targets{targets}",
        "Add capacity or relax a target, then run again.",
    ),
    "aged_solve_failed": (
        "the optimisation with aged output ended without an answer",
        "Run the investment case again; if it ends the same way, use the NPV without "
        "ageing as a guide.",
    ),
    "aged_solve_stopped_time_limit": (
        "the optimisation with aged output reached its time limit",
        f"{_TIME_LIMIT}, then run again.",
    ),
    "aged_solve_stopped": (
        "the optimisation with aged output stopped before it found the cheapest run",
        "",
    ),
    "plan_solve_stopped_time_limit": (
        "the optimisation of this design reached its time limit",
        f"{_TIME_LIMIT}, then run the optimisation and the investment case again.",
    ),
    "plan_solve_stopped": (
        "the optimisation of this design stopped before it found the cheapest run",
        "",
    ),
    "today_solve_stopped_time_limit": (
        "the optimisation of the site as it stands today reached its time limit",
        f"{_TIME_LIMIT}, then run again.",
    ),
    "today_solve_stopped": (
        "the optimisation of the site as it stands today stopped before it found "
        "the cheapest run",
        "",
    ),
    "island_settings_unreadable": (
        "the project's settings for running without the grid could not be read",
        "Check those settings, then run again.",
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
#: A match starts only at the front of a run of prefixes, so a long text is read once.
_CODE = re.compile(
    r"(?<![A-Za-z_])(?<![A-Za-z_]:)(?:[A-Za-z_]+:)*ageing_not_established:(.*?)(?=; |, |$)"
)


#: The most yearly targets a sentence names.
_MOST = 5


def _named(targets: str) -> str:
    """`targets` (comma-apart) by name in brackets, at most `_MOST` of them."""
    names = [f"“{TARGETS.get(t, t)}”" for t in targets.split(",") if t]
    if len(names) > _MOST:
        names[_MOST:] = [f"and {len(names) - _MOST} more"]
        return f" ({', '.join(names[:_MOST])} {names[_MOST]})"
    return f" ({', '.join(names)})" if names else ""


def ageing_words(reason: str) -> str:
    """The sentence for `reason`, the part after `ageing_not_established:`."""
    code, _, rest = reason.partition(":")
    targets = ""
    if code.endswith("_solve_stopped") and rest.startswith("time_limit"):
        code += "_time_limit"
    if code == "aged_solve_failed":
        condition, _, named = rest.partition(":")
        if condition.startswith("infeasible"):
            code = "aged_solve_failed_infeasible"
            targets = _named(named.removeprefix("targets="))
    because, step = REASONS.get(code, REASONS["other"])
    said = SENTENCE.format(reason=because.format(targets=targets))
    return f"{said} {step}" if step else said


def ageing_note(text: str) -> str:
    """`text` with every ageing code in it said as its sentence, each once."""
    if "ageing_not_established:" not in text:
        return text
    said = _CODE.sub(lambda m: ageing_words(m.group(1)), text)
    return "; ".join(dict.fromkeys(said.split("; ")))
