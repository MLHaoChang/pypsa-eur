"""
A party's NPV across scenarios (site-commercial-ux 15b): the dispatcher for get_party_scenarios.

Schema and route: `harness/catalogue_tools/party_scenarios.py`. A thin wrapper over
`GET /api/results/party-scenarios`; its states, sentences and 409 results_workbook_stale are the route's own.
"""

from __future__ import annotations


def get_party_scenarios(party: str) -> dict:
    """The party's NPV change per scenario, each row in the route's state and sentence."""
    from routers.party_scenarios import get_party_scenarios as _h
    from services.chat_tools import _route

    return _route(_h, party=party)


DISPATCHERS = {
    "get_party_scenarios": get_party_scenarios,
}
