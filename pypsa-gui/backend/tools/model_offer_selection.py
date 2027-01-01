"""Offline cache-cost model for stable assistant tool offers.

Run from ``pypsa-gui/backend`` with ``python tools/model_offer_selection.py``.
All sizes are measured declaration and prompt characters. Cache behaviour is a
model, not a provider measurement; this module never calls a model or network.
"""

from __future__ import annotations

from functools import lru_cache
import os
import sys
from dataclasses import dataclass
from collections.abc import Iterable

if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness.catalogue import TOOLS
from harness.toolsets import CONTROL_TOOLS
from tools import count_offer_tokens as counter


@dataclass(frozen=True)
class Policy:
    core: tuple[str, ...]
    ceiling: int = 40
    drop: int = 10


def _known_names() -> set[str]:
    return {tool["name"] for tool in TOOLS}


@lru_cache(maxsize=1)
def _measured() -> tuple[dict[str, int], int]:
    return counter.tool_chars(counter.offer()), len(counter.system_text())


def _unique(names: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(names))


def _validate(names: Iterable[str]) -> list[str]:
    result = _unique(names)
    known = _known_names()
    unknown = next((name for name in result if name not in known), None)
    if unknown is not None:
        raise ValueError(f"unknown tool name: {unknown}")
    return result


def step(
    policy: Policy,
    loaded: list[str],
    wanted: list[str],
    open_task: list[str],
) -> tuple[list[str], list[str]]:
    """Return the ordered offer and retained tail after one model turn."""
    core = _validate(policy.core)
    current = [name for name in _validate(loaded) if name not in core]
    wanted = [name for name in _validate(wanted) if name not in core]
    task = [name for name in _validate(open_task) if name not in core]
    protected = set(wanted) | set(task)

    if not wanted and not task:
        return core + current, current

    # Existing and newly wanted tools keep their prior order; only new names append.
    current.extend(name for name in wanted if name not in current)
    current.extend(name for name in task if name not in current)
    if policy.ceiling < 0 or policy.drop < 0:
        raise ValueError("ceiling and drop must be non-negative")
    if len(current) > policy.ceiling and policy.drop:
        remove = set()
        for name in current:
            if name not in protected and len(remove) < policy.drop:
                remove.add(name)
        current = [name for name in current if name not in remove]
    return core + current, current


def replay(
    policy: Policy,
    turns: list[dict[str, list[str]]],
    sizes: dict[str, int],
    system: int,
    turn: int = counter.TURN_UNITS,
    *,
    rank_each_message: bool = False,
) -> list[dict[str, int]]:
    """Build every request offer, then model their cache costs in sequence.

    A tool call starts with the current offer, including any open-task tools.
    Each unique wanted tool absent from that offer adds one retry request after
    it is loaded. All requests, including retries, pass through ``conversation``
    so shared tool prefixes and history invalidation are accounted for alike.
    """
    loaded: list[str] = []
    offers: list[list[str]] = []
    extras: list[int] = []
    for message in turns:
        wanted = _validate(message.get("wanted", []))
        task = _validate(message.get("open_task", []))
        if rank_each_message:
            wanted.sort(key=lambda name: (-sizes[name], name))
            base_offer, loaded = step(policy, [], wanted, task)
        else:
            already_available = [name for name in wanted if name in loaded]
            base_offer, loaded = step(policy, loaded, already_available, task)

        offers.append(base_offer)
        missing = [name for name in wanted if name not in base_offer]
        extras.append(len(missing))
        for name in missing:
            used_here = [tool for tool in wanted if tool in loaded or tool == name]
            retry_offer, loaded = step(policy, loaded, used_here, task)
            offers.append(retry_offer)
            extras.append(0)

    rows = counter.conversation(offers, sizes, system, turn)
    for row, extra in zip(rows, extras):
        row["extra_requests"] = extra
    return rows


def compare(
    turns: list[dict[str, list[str]]], policies: dict[str, Policy]
) -> dict[str, dict[str, int]]:
    """Summarise full, stable-growth and freshly ranked strategies."""
    sizes, system_size = _measured()
    result: dict[str, dict[str, int]] = {}
    for name, policy in policies.items():
        rows = replay(
            policy,
            turns,
            sizes,
            system_size,
            rank_each_message=name == "ranked_each_message",
        )
        result[name] = {
            key: sum(row[key] for row in rows)
            for key in ("read", "written", "total", "extra_requests")
        }
    return result


def example_policies() -> dict[str, Policy]:
    sizes, _ = _measured()
    names = list(sizes)
    core = tuple(name for name in names if name in CONTROL_TOOLS)
    return {
        "today_full": Policy(core=tuple(names), ceiling=0),
        "fixed_core_growth": Policy(core=core, ceiling=40, drop=10),
        "ranked_each_message": Policy(core=core, ceiling=40, drop=10),
    }


def example_conversations() -> dict[str, list[dict[str, list[str]]]]:
    """Three illustrative ten-turn conversations using catalogue names."""
    results = ["get_aggregate_load", "read_result", "get_load_shape", "ui_open_panel"]
    site = [
        "list_projects",
        "create_component",
        "run_simulation",
        "read_result",
        "ui_open_panel",
    ]
    subject = [
        "find_capabilities",
        "list_projects",
        "get_aggregate_load",
        "create_component",
    ]
    patterns = {
        "reading_results": [
            results[:2],
            results[:3],
            results[1:],
            results,
            results[:2],
            results[:3],
            results[1:],
            results,
            results[:2],
            results,
        ],
        "building_site": [
            site[:1],
            site[:2],
            site[:3],
            site[:4],
            site,
            site[1:],
            site[:3],
            site[2:],
            site,
            site[1:],
        ],
        "changing_subject": [
            subject[:1],
            subject[:2],
            subject[2:],
            subject[1:],
            subject[:3],
            subject[:1],
            subject[1:],
            subject[2:],
            subject,
            subject[:2],
        ],
    }
    return {
        name: [{"wanted": list(wanted)} for wanted in turns]
        for name, turns in patterns.items()
    }


def report() -> str:
    lines = [
        "Offline tool-offer cache model (characters; prompt-cache behavior is modeled, not measured)",
        "conversation | selection             | read       | written    | total      | extra requests",
        "-------------|-----------------------|------------|------------|------------|---------------",
    ]
    policies = example_policies()
    for scenario, turns in example_conversations().items():
        for name, row in compare(turns, policies).items():
            lines.append(
                f"{scenario:<13}| {name:<22}| {row['read']:>10,} | {row['written']:>10,} | "
                f"{row['total']:>10,} | {row['extra_requests']:>13,}"
            )
    return "\n".join(lines)


if __name__ == "__main__":
    print(report())
