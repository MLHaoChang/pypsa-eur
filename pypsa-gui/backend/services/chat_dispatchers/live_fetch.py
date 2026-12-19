"""
Live fetch (SCU 05 L4 PR4c1): the dispatcher for live_fetch_tariff.

A thin wrapper over `services.library.live_fetch_tool.run`. Identity (user,
org, chat, turn, tool call) comes from the server, never from the model; the
card the user approved is re-checked by the loop before this runs. Schema:
`harness/catalogue_tools/live_fetch.py`.
"""

from __future__ import annotations


def live_fetch_tariff(**args) -> dict:
    """Fetch, parse in the sandbox, return fenced values; refusals are typed."""
    from services.library import live_fetch_tool

    return live_fetch_tool.run(**args)


DISPATCHERS = {
    "live_fetch_tariff": live_fetch_tariff,
}
