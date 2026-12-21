"""An open research gate for tests that are not about LG-21's switches.

`OPEN_HOSTS` admits every readable host (the tests' fixture pages use
example hosts); `OpenGate` passes every switch and keeps its audit rows in
memory. The real gate and host filter are tested in test_research_egress.py.
"""

from __future__ import annotations

import pytest

from harness.providers import research_egress
from harness.providers import research as capability


class _AllHosts(research_egress.Hosts):
    def allows(self, host):
        return host is not None


OPEN_HOSTS = _AllHosts("test", frozenset({"b.example"}))


class RecordingAudit:
    def __init__(self):
        self.rows = []

    def attempt(self):
        self.rows.append(("attempt", {}))

    def outcome(self, decision, **fields):
        self.rows.append((decision, fields))

    def refused(self, switch_key):
        self.rows.append(("refused", {"switch_key": switch_key}))


class OpenGate:
    def __init__(self):
        self.audit = RecordingAudit()

    def check(self):
        return None


def open_provider(inner, spec):
    return capability.ResearchProvider(inner, spec, hosts=OPEN_HOSTS, gate=OpenGate())


@pytest.fixture
def open_research(monkeypatch):
    """research_turn builds an open gate instead of reading the database."""
    monkeypatch.setattr(
        research_egress, "gate_for", lambda task, **kw: (OpenGate(), OPEN_HOSTS)
    )
