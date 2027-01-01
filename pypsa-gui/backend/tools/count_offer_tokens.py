"""
What one chat request carries, part by part, and what a conversation pays for
it in cached and uncached input (assistant live tests, ALT-08, slice 1).

It measures; it changes nothing. Run from `pypsa-gui/backend`:

    python tools/count_offer_tokens.py            # characters
    python tools/count_offer_tokens.py --tokens   # the free token count

`--tokens` needs ANTHROPIC_API_KEY and asks the provider's token-count
endpoint, which is not billed. Without it the table is in characters and
nothing is estimated.

`conversation` is a model of the provider's prompt cache, not a measurement:
a request's cached prefix runs over tools, then the system text, then the
messages, and it is read from cache up to the first part that differs from
the request before. So a tool list that changes between two requests makes
the system text and the whole history uncached once.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any

TURNS = 10
# One user message and one answer of a short turn, for the model only.
TURN_UNITS = 400


def offer() -> list[dict[str, Any]]:
    """The declarations of a request with no project bound, as the loop builds them."""
    from harness.providers import wiring

    return wiring._tools_payload()


def system_text() -> str:
    from harness import compose
    from harness.session import ChatSession

    return compose._build_system_prompt(ChatSession())


def tool_chars(tools: list[dict[str, Any]]) -> dict[str, int]:
    """Characters of each declaration as it is sent."""
    return {t["name"]: len(json.dumps(t, separators=(",", ":"))) for t in tools}


def families(sizes: dict[str, int]) -> list[tuple[str, int, int]]:
    """(group, tools, size) for the app's own groups, largest first."""
    from harness.toolsets import CONTROL_TOOLS

    groups: dict[str, list[int]] = {}
    for name, size in sizes.items():
        group = "control" if name in CONTROL_TOOLS else name.split("_")[0]
        groups.setdefault(group, []).append(size)
    rows = [(group, len(v), sum(v)) for group, v in groups.items()]
    return sorted(rows, key=lambda row: -row[2])


def conversation(
    offers: list[list[str]], sizes: dict[str, int], system: int, turn: int = TURN_UNITS
) -> list[dict[str, int]]:
    """Per request: what is read from cache, what is written again, the total.

    `offers[i]` is the ordered tool list of request i. Sizes, `system` and
    `turn` are in one unit (characters or tokens)."""
    rows: list[dict[str, int]] = []
    before: list[str] | None = None
    for index, names in enumerate(offers):
        history = index * turn
        tools = sum(sizes[n] for n in names)
        total = tools + system + history + turn
        if before is None:
            read = 0
        elif names == before:
            read = tools + system + history
        else:
            same = 0
            for a, b in zip(names, before):
                if a != b:
                    break
                same += sizes[a]
            read = same
        rows.append(
            {
                "request": index + 1,
                "read": read,
                "written": total - read,
                "total": total,
            }
        )
        before = names
    return rows


def count_tokens(
    tools: list[dict[str, Any]], system: str, model: str
) -> dict[str, int]:
    """The provider's free count of each part. One message is the least a request holds."""
    from harness.providers.anthropic import build_client

    client, error_kind = build_client()
    if client is None:
        raise RuntimeError(f"Could not initialize the token counter ({error_kind}).")
    ask = [{"role": "user", "content": "x"}]

    def count(**parts: Any) -> int:
        return client.messages.count_tokens(
            model=model, messages=ask, **parts
        ).input_tokens

    floor = count()
    whole = count(tools=tools, system=system)
    return {
        "tools": count(tools=tools) - floor,
        "system": count(system=system) - floor,
        "request": whole,
    }


def report(tokens: bool, model: str) -> str:
    tools, system = offer(), system_text()
    sizes = tool_chars(tools)
    lines = [
        f"{len(tools)} tool declarations, {sum(sizes.values()):,} characters; system text {len(system):,} characters."
    ]
    unit, scale = "characters", 1.0
    if tokens:
        counted = count_tokens(tools, system, model)
        lines.append(
            f"Counted by the provider ({model}): tools {counted['tools']:,}, system text "
            f"{counted['system']:,}, a first request {counted['request']:,} input tokens."
        )
        unit, scale = "tokens", counted["tools"] / sum(sizes.values())
    lines.append("")
    lines.append(f"Largest groups ({unit}):")
    for group, count, size in families(sizes)[:12]:
        lines.append(f"  {group:<16}{count:>4} tools {round(size * scale):>9,}")
    scaled = {name: round(size * scale) for name, size in sizes.items()}
    system_units = counted["system"] if tokens else len(system)
    rows = conversation([list(sizes)] * TURNS, scaled, system_units)
    lines.append("")
    lines.append(
        f"A conversation of {TURNS} requests with today's list, by the cache model ({unit}):"
    )
    lines.append("  request      read   written     total")
    for row in rows:
        lines.append(
            f"  {row['request']:>7}{row['read']:>10,}{row['written']:>10,}{row['total']:>10,}"
        )
    lines.append(
        f"  sum    {sum(r['read'] for r in rows):>10,}{sum(r['written'] for r in rows):>10,}"
        f"{sum(r['total'] for r in rows):>10,}"
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--tokens", action="store_true", help="ask the provider's free token count"
    )
    parser.add_argument("--model", default="claude-sonnet-5")
    args = parser.parse_args(argv)
    if args.tokens and not os.environ.get("ANTHROPIC_API_KEY"):
        print(
            "--tokens needs ANTHROPIC_API_KEY; run without it for characters.",
            file=sys.stderr,
        )
        return 2
    print(report(args.tokens, args.model))
    return 0


if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    raise SystemExit(main())
