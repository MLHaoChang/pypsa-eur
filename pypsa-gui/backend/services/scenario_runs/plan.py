"""Plan scenario runs from a caller-supplied snapshot without queuing work."""

from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from graphlib import TopologicalSorter
from heapq import heapreplace
from statistics import median
from typing import Literal


@dataclass(frozen=True)
class Scenario:
    id: str
    name: str
    parent_id: str | None
    state: Literal["no_result", "out_of_date", "up_to_date", "calculating", "failed"]
    items: Sequence[dict]
    last_run_s: float | None


@dataclass(frozen=True)
class Group:
    code: str
    entity: str | None
    message: str
    blocking: bool
    scenario_ids: tuple[str, ...]
    hashes: tuple[str, ...]


@dataclass(frozen=True)
class Plan:
    scenario_count: int
    at_once: int
    start: tuple[str, ...]
    skipped_up_to_date: tuple[str, ...]
    already_running: tuple[str, ...]
    blocked: dict[str, tuple[dict, ...]]
    to_confirm: tuple[Group, ...]
    estimate_s: float | None


def _group(entries: Iterable[tuple[str, dict]]) -> list[Group]:
    by_finding = defaultdict(list)
    for scenario_id, item in entries:
        key = (item["code"], item["entity"], item["message"])
        by_finding[key].append((scenario_id, item))

    groups = [
        Group(
            code=code,
            entity=entity,
            message=message,
            blocking=any(item["blocking"] for _, item in members),
            scenario_ids=tuple(sorted({scenario_id for scenario_id, _ in members})),
            hashes=tuple(sorted({item["hash"] for _, item in members})),
        )
        for (code, entity, message), members in by_finding.items()
    ]
    return sorted(
        groups,
        key=lambda g: (
            not g.blocking,
            -len(g.scenario_ids),
            g.code,
            g.entity is not None,
            g.entity or "",
            g.message,
        ),
    )


def group_findings(scenarios: Iterable[Scenario]) -> list[Group]:
    """Combine identical findings, keeping each affected scenario and hash once."""
    return _group(
        (scenario.id, item) for scenario in scenarios for item in scenario.items
    )


def _estimate(runs: Sequence[Scenario], at_once: int) -> float | None:
    known = [run.last_run_s for run in runs if run.last_run_s is not None]
    if not known:
        return None
    typical = median(known)
    durations = sorted(
        (run.last_run_s if run.last_run_s is not None else typical for run in runs),
        reverse=True,
    )
    # As a min-heap of lane end times, lanes[0] is always the earliest free lane.
    lanes = [0.0] * min(at_once, len(runs))
    for duration in durations:
        heapreplace(lanes, lanes[0] + duration)
    return max(lanes)


def plan(
    scenarios: Iterable[Scenario],
    *,
    at_once: int,
    confirmed: frozenset[str] = frozenset(),
    unusual: Callable[[dict], bool],
) -> Plan:
    """Plan the next batch, retrying a failed run as a scenario without a result.

    Pass the lane count as at_once from the caller's slot decision (its
    starts, after applying the configured limit). A parent orders the
    selected children after it without making their eligibility depend on it.
    Up-to-date and calculating scenarios stay in their existing states.
    """
    if type(at_once) is not int or at_once < 1:
        raise ValueError("at_once must be a positive integer")
    by_id = {}
    for scenario in scenarios:
        if scenario.id in by_id:
            raise ValueError(f"Duplicate scenario ID: {scenario.id}")
        by_id[scenario.id] = scenario
    graph = {}
    for scenario_id in sorted(by_id):
        parent = by_id[scenario_id].parent_id
        graph[scenario_id] = (parent,) if parent in by_id else ()
    ordered = tuple(TopologicalSorter(graph).static_order())

    up_to_date = []
    calculating = []
    blocked = {}
    eligible = []
    for scenario_id in ordered:
        scenario = by_id[scenario_id]
        if scenario.state == "up_to_date":
            up_to_date.append(scenario.id)
        elif scenario.state == "calculating":
            calculating.append(scenario.id)
        elif scenario.state in ("no_result", "out_of_date", "failed"):
            if blockers := tuple(item for item in scenario.items if item["blocking"]):
                blocked[scenario.id] = blockers
            else:
                eligible.append(scenario)
        else:
            raise ValueError(f"Unknown scenario state: {scenario.state}")

    to_confirm = _group(
        (scenario.id, item)
        for scenario in by_id.values()
        for item in scenario.items
        if item["hash"] not in confirmed and unusual(item)
    )
    runs = [] if to_confirm else eligible
    return Plan(
        scenario_count=len(by_id),
        at_once=at_once,
        start=tuple(scenario.id for scenario in runs),
        skipped_up_to_date=tuple(up_to_date),
        already_running=tuple(calculating),
        blocked=blocked,
        to_confirm=tuple(to_confirm),
        estimate_s=_estimate(runs, at_once),
    )


def words(result: Plan) -> str:
    """Summarize the start plan, marking the estimate as approximate."""
    total = result.scenario_count
    count = len(result.start)
    parts = [
        f"{total} {'scenario' if total == 1 else 'scenarios'}: {count} "
        f"{'starts' if count == 1 else 'start'}"
    ]
    if count:
        parts[0] += f", {min(result.at_once, count)} at once"
        if result.estimate_s is not None:
            if result.estimate_s < 60:
                duration, unit = round(result.estimate_s), "second"
            else:
                duration, unit = round(result.estimate_s / 60), "minute"
            parts[0] += f", about {duration} {unit}{'' if duration == 1 else 's'}"
    if result.to_confirm:
        parts.append("waiting for confirmation")
    if skipped := len(result.skipped_up_to_date):
        parts.append(f"{skipped} {'is' if skipped == 1 else 'are'} up to date")
    if running := len(result.already_running):
        parts.append(f"{running} already running")
    if result.blocked:
        parts.append(f"{len(result.blocked)} can't start")
    return "; ".join(parts)


def outcome(end_states: dict[str, str]) -> dict[str, int]:
    """Count one terminal state per scenario in the group record."""
    return dict(sorted(Counter(end_states.values()).items()))
