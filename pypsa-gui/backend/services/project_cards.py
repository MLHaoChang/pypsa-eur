# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT

"""Read project card facts from stored metadata, without opening the network.

The integrated design reader already knows when its own stored records are
stale. This list has no live input comparison, so an otherwise readable result
is described as a past calculation. An anchor records coordinates, not a
place name. Only a project's recorded template and own marker identify its kind.
"""

from collections.abc import Iterable
from dataclasses import dataclass, replace
from pathlib import Path
from time import monotonic

from services import project_meta, template_marker
from services.integrated_design import contracts as C
from services.integrated_design import store, words
from services.site_scene import anchor
from services.study_chain import record as R

_TEMPLATE_KINDS = {
    "3bus": "Grid model",
    "belgium": "Grid model",
    "ieee14": "Grid model",
    "ieee39": "Grid model",
    "eh_ammonia_staged": "Ammonia hub",
    "eh_concentrator_staged": "Mining concentrator",
    "eh_datacenter": "Data centre",
    "eh_datacenter_staged": "Data centre",
    "eh_h2_hub": "Hydrogen hub",
    "eh_h2_hub_staged": "Hydrogen hub",
    "eh_ipp_hybrid": "Wind and solar with battery",
    "eh_microgrid": "Island microgrid",
    "eh_microgrid_staged": "Island microgrid",
    "eh_site": "Site",
}
_SITE_KINDS = {
    "industrial": "Industrial plant",
    "commercial": "Commercial site",
    "hospital": "Hospital",
    "campus": "Campus",
}
_RESULT_STATES = {
    store.NONE: "none",
    store.CURRENT: "current",
    store.OUT_OF_DATE: "out_of_date",
    store.UNKNOWN: "not_compared",
    store.UNREADABLE: "unreadable",
}
_RESULT_CHIPS = {
    "out_of_date": ("attention", "Out of date"),
    "unreadable": ("attention", "Result could not be read"),
    "not_read": ("neutral", "Result not read"),
}
_GOAL_CHIPS = {
    C.REACHED: ("reached", "Goal reached"),
    C.NOT_REACHED: ("missed", "Goal not reached"),
    C.NOT_DECIDED: ("attention", "Goal not decided"),
    C.NO_GOAL: ("neutral", "No goal set"),
}
_METADATA_PROBLEM = "Project metadata could not be read"
_COORDINATE_PROBLEM = "Site coordinates could not be read"
_TEMPLATE_PROBLEM = "The template marker could not be read"


@dataclass(frozen=True)
class Card:
    template_id: str | None = None
    kind: str | None = None
    place: str | None = None
    lat: float | None = None
    lon: float | None = None
    place_confirmed: bool = False
    result: str = "none"
    goal: str | None = None
    checks_failed: tuple[str, ...] = ()
    validated: bool = False
    calculated_at: str | None = None
    problem: str | None = None
    attempt: str | None = None
    answer_fits: bool | None = None


def _template(directory: Path) -> tuple[str | None, str | None, str | None]:
    from services.template_display_names import recorded_template_id

    meta = project_meta.meta_path(directory)
    tid = recorded_template_id(directory) if meta.is_file() else None
    marker_path = template_marker.own_path(directory)
    marker = None
    problem = None
    if marker_path.exists():
        marker = (
            template_marker.read_marker(directory) if marker_path.is_file() else None
        )
        if marker is None:
            problem = _TEMPLATE_PROBLEM
    native_id = marker.get("id") if marker else None
    if tid is None and isinstance(native_id, str):
        tid = native_id
    kind = _TEMPLATE_KINDS.get(tid)
    if tid == "eh_site" and native_id == tid:
        site_type = marker.get("site_type")
        if isinstance(site_type, str):
            kind = _SITE_KINDS.get(site_type, kind)
    clean_id = words._clean(tid, 80) if tid is not None else ""
    return clean_id or None, kind, problem


def _coordinates(directory: Path) -> tuple[float | None, float | None, bool]:
    raw = anchor.read_anchor(directory).get("anchor")
    if raw is None:
        return None, None, False
    fixed = anchor.validate_anchor(raw)
    return fixed["lat"], fixed["lng"], fixed["confirmed"]


def _stored_result(directory: Path) -> Card:
    meta = project_meta.meta_path(directory)
    if not meta.is_file():
        if meta.exists():
            return Card(result="unreadable", problem=_METADATA_PROBLEM)
        return Card(problem="Project metadata is missing")

    try:
        design = store.read(directory)
        state = _RESULT_STATES[design.state]
        # The job clears past attempts when a new calculation starts, and each
        # successfully recorded step removes its own attempt.
        statuses = {attempt["status"] for attempt in design.attempts.values()}
        attempt = next(
            (status for status in (R.FAILED, R.RUNNING) if status in statuses), None
        )
        if design.result is None:
            problem = words._clean(design.problem, 200) if design.problem else None
            return Card(result=state, problem=problem, attempt=attempt)

        view = words.view(design)
        answer = view["answer"]
        failed = tuple(
            words._clean(check.label, 80) or "Unnamed check"
            for check in design.result.compliance.checks
            if check.status == C.FAIL
        )
        return Card(
            result=state,
            goal=answer["marks"][0]["id"],
            checks_failed=failed,
            validated=bool(answer["validated"]),
            calculated_at=view["stored_at"],
            attempt=attempt,
            answer_fits=design.result.upgrade.answer.fits(),
        )
    except Exception:  # noqa: BLE001 - one damaged result must not break a page of cards.
        return Card(result="unreadable", problem="The stored result could not be read")


def card(project_dir: str | Path) -> Card:
    """Read one card, preserving independently readable facts from damaged projects."""
    try:
        directory = Path(project_dir)
        if not directory.is_dir():
            return Card(result="unreadable", problem="Project folder is missing")
        result = _stored_result(directory)
    except (OSError, TypeError, ValueError):
        return Card(result="unreadable", problem=_METADATA_PROBLEM)

    problems = [result.problem] if result.problem else []
    try:
        tid, kind, problem = _template(directory)
        if problem:
            problems.append(problem)
    except (OSError, ValueError, RecursionError):
        tid = kind = None
        problems.append(_TEMPLATE_PROBLEM)
    try:
        anchor_path = directory / anchor.ANCHOR_FILE
        if anchor_path.exists() and not anchor_path.is_file():
            raise ValueError(_COORDINATE_PROBLEM)
        lat, lon, confirmed = _coordinates(directory)
    except (anchor.SceneError, OSError, ValueError, OverflowError, RecursionError):
        lat = lon = None
        confirmed = False
        problems.append(_COORDINATE_PROBLEM)

    return replace(
        result,
        template_id=tid,
        kind=kind,
        lat=lat,
        lon=lon,
        place_confirmed=confirmed,
        problem=". ".join(problems) or None,
    )


def chip(card: Card) -> dict[str, str]:
    """Summarize the stored result and its freshness in one sentence."""
    when = " at the last calculation" if card.result == "not_compared" else ""
    if card.attempt in (R.FAILED, R.RUNNING):
        when = " at an earlier calculation"
    if card.result in _RESULT_CHIPS:
        kind, text = _RESULT_CHIPS[card.result]
    elif card.result not in ("none", "current", "not_compared"):
        kind, text = _RESULT_CHIPS["unreadable"]
    elif card.result != "none" and card.checks_failed:
        name, *other = card.checks_failed
        more = f" and {len(other)} more" if other else ""
        kind, text = "attention", f"Grid check failed{when}: {name}{more}"
    elif card.attempt == R.FAILED:
        kind, text = "attention", "Last calculation failed"
    elif card.result == "none":
        kind = "neutral"
        text = (
            "Calculation in progress" if card.attempt == R.RUNNING else "Not calculated"
        )
    elif card.goal == C.REACHED and card.answer_fits is not True:
        qualifier = (
            "a project rule is broken"
            if card.answer_fits is False
            else "it is not known whether the project rules hold"
        )
        kind, text = "attention", f"Goal reached{when}, but {qualifier}"
    else:
        kind, text = _GOAL_CHIPS.get(card.goal, ("neutral", "Calculated, open to see"))
        if card.goal in _GOAL_CHIPS:
            text += when
    return {"kind": kind, "text": text}


def cards[ProjectPath: (str, Path)](
    project_dirs: Iterable[ProjectPath], budget_s: float = 1.0
) -> dict[ProjectPath, Card]:
    """Read a page in input order, starting no new reads after the deadline."""
    deadline = monotonic() + budget_s
    skipped = Card(result="not_read", problem="The project list's reading time ran out")
    return {
        directory: card(directory) if monotonic() < deadline else skipped
        for directory in project_dirs
    }
