"""
The years a campus's transformers and cables are in service.

A branch with a ``build_year`` in the campus file is in service in period ``p``
when ``build_year <= p < build_year + lifetime``, as PyPSA's
``get_active_assets`` counts it. ``at_period`` puts a campus into one period:
its net then has every other branch out of service, like one that stands open,
and no relay of such a branch.

``needs_period`` stops a calculation on a campus that has such years and is in
no period: it would count a branch that is not built yet.
"""

import copy
import dataclasses

from gridspine.schema.contracts import ContractError


def in_service(years, period) -> bool:
    """Whether a branch with ``years`` = ``(build year, years of life)`` stands in ``period``."""
    build, life = years
    return build <= period < build + life


def outside(campus, period) -> frozenset:
    """The names of the transformers and cables that are not in service in ``period``."""
    return frozenset(
        b for b, years in campus.branch_years.items() if not in_service(years, period)
    )


def not_there(campus) -> dict:
    """``{branch: years}`` of the branches the period of ``campus`` leaves out, for a text that names them."""
    if campus.period is None:
        return {}
    return {b: campus.branch_years[b] for b in sorted(outside(campus, campus.period))}


def named(names, most=5) -> str:
    """``“A”, “B” and “C”``; beyond ``most`` names, how many more there are."""
    shown = [f"“{n}”" for n in names[:most]]
    if len(names) > most:
        return f"{', '.join(shown)} and {len(names) - most} more"
    return " and ".join(filter(None, (", ".join(shown[:-1]), shown[-1])))


def years_text(years) -> str:
    """``from 2040``, ``until 2035`` or ``from 2030 until 2035``: the years a branch is in service, the end not included."""
    build, life = years
    end = "" if life == float("inf") else f"{build + life:g}"
    if not build:
        return f"until {end}" if end else "always"
    return f"from {build:g} until {end}" if end else f"from {build:g}"


def at_period(campus, period):
    """
    A copy of ``campus`` in ``period`` (module docstring); ``campus`` itself,
    which is not changed, where no branch has years or it is there already.
    """
    if not campus.branch_years or campus.period == period:
        return campus
    if campus.period is not None:
        raise ContractError(f"{campus.name} is in period {campus.period}, not {period}")
    out = outside(campus, period)
    new = dataclasses.replace(
        campus,
        net=copy.deepcopy(campus.net),
        period=int(period),
        relays=campus.relays[~campus.relays["branch"].astype(str).isin(out)],
    )
    for table in ("trafo", "line"):
        t = new.net[table]
        known = t["name"].astype(str).isin(campus.branch_years)
        t.loc[known, "in_service"] = ~t.loc[known, "name"].astype(str).isin(out)
    return new


def per_period(campus, periods) -> dict:
    """``{period: the campus in it}``."""
    return {p: at_period(campus, p) for p in periods}


def differs(campus, periods) -> bool:
    """Whether a period of ``periods`` leaves a branch out."""
    return any(outside(campus, p) for p in periods)


#: How the reason starts for a result that rests on a branch without a build year in the campus file.
NO_YEAR = "the campus file gives no build year for"
#: And for one that rests on a connection whose links do not all stand while it does.
SOME_LINKS = "the study counts links of"


def no_year(differences) -> str:
    """
    Why nothing that counts a branch, or more than a branch has, in a wrong period reads as passed; "" where
    there is none.
    """
    later, split = (
        list(differences.get(key) or {}) for key in ("later", "partly_there")
    )
    return ", and ".join(
        text
        for text in (
            f"{NO_YEAR} {named(later)}, which the project has in some periods only"
            if later
            else "",
            f"{SOME_LINKS} {named(split)} before or after their years in service"
            if split
            else "",
        )
        if text
    )


def is_no_year(text) -> bool:
    """Whether ``text`` is a reason of :func:`no_year`."""
    return any(start in str(text) for start in (NO_YEAR, SOME_LINKS))


def no_year_periods(differences) -> set:
    """The periods in which the study has a branch, or all links of a connection, and the project does not."""
    return {
        int(p)
        for key in ("later", "partly_there")
        for periods in (differences.get(key) or {}).values()
        for p in periods
    }


def what_helps(differences) -> str:
    """The way on from :func:`no_year`, a sentence for each case."""
    return " ".join(
        text
        for key, text in (
            ("later", "Enter the years there and run the study again."),
            ("partly_there", LINKS_WAY_ON),
        )
        if differences.get(key)
    )


#: What helps where the links of one connection have different years.
LINKS_WAY_ON = (
    "If the links are one transformer or cable, give them the same build year and lifetime. If they are several, give "
    "each its own text in “Physical connection”. Then select “Draft again” under Campus file and run the study again."
)


def withhold(
    table,
    differences,
    columns=("status_as_is", "status_with_measures"),
    word="unknown",
    passed="pass",
    reason_in="detail",
):
    """
    ``table`` with every ``passed`` in ``columns`` turned into ``word`` while
    the study has a branch in a period in which the project does not
    (``producers.campus.branch_year_differences``). A fail stays a fail. The
    reason goes to ``reason_in``.
    """
    if not no_year(differences):
        return table
    out = table.copy()
    note = f"Not judged: {no_year(differences)}."
    for col in columns:
        hit = out[col] == passed
        out.loc[hit, col] = word
        withheld = f"detail_{col.removeprefix('status_')}"
        detail = withheld if withheld in out else reason_in
        out.loc[hit, detail] = [
            d
            if note in str(d)
            else f"{d.rstrip('.')}. {note}"
            if isinstance(d, str) and d
            else note
            for d in out.loc[hit, detail]
        ]
    return out


def states(campus, periods) -> list:
    """
    ``[(text, campus)]``: one entry for each different set of branches that
    ``periods`` have in service, the campus in the first period with it. The
    text says from which period and which branches are out; it is "" where all
    periods have the same.
    """
    first = {}
    for p in sorted(periods):
        first.setdefault(outside(campus, p), p)
    if len(first) < 2:
        return [("", at_period(campus, next(iter(first.values()), None)))]
    return [
        (
            f"in {p}, "
            + (
                f"without {', '.join(sorted(out))}"
                if out
                else "all branches in service"
            ),
            at_period(campus, p),
        )
        for out, p in first.items()
    ]


#: What helps where a study needs one network.
ONE_PERIOD = (
    "To get it for one period, make a copy of the project with that period alone and "
    "run its campus study."
)


def one_state(campus, periods, what, differences=()):
    """
    The campus of ``periods`` for ``what`` (a sentence's start), which needs one network; refused where the
    periods differ, also when only the project says so (``differences``).
    """
    if why := no_year(dict(differences)):
        raise ContractError(
            f"{what} needs the same transformers and cables in every period, and {why}. "
            f"It isn't possible yet for all periods together. {ONE_PERIOD}"
        )
    found = states(campus, periods)
    if len(found) > 1:
        raise ContractError(
            f"{what} needs the same transformers and cables in every period, and here they change "
            f"({'; '.join(t for t, _ in found)}). It isn't possible yet for all periods together. {ONE_PERIOD}"
        )
    return found[0][1]


def needs_period(campus) -> None:
    """Refuse a campus whose branches have years and that is in no period."""
    if getattr(campus, "branch_years", None) and campus.period is None:
        raise ContractError(
            f"{campus.name}: transformers and cables have build years, so this "
            "calculation needs the period it is for"
        )
