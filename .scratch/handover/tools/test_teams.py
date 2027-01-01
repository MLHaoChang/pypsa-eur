"""The team list is the only place that says who fills a place: a swap is one row."""

import json

import channel


def test_every_team_has_what_the_tools_read():
    for team, row in channel.TEAM_LIST.items():
        assert {"who", "lead", "earlier_leads", "area"} <= set(row), team
        assert set(row) <= {"who", "lead", "earlier_leads", "area", "lead_since", "pilot"}, team
        assert row["who"] and row["lead"] and row["area"]


def test_after_a_swap_old_and_new_lead_both_mean_the_place(monkeypatch):
    rows = json.loads(json.dumps(channel.TEAM_LIST))
    rows["CODEX-B"] |= {"who": "Example Studio", "lead": "Example-Lead", "earlier_leads": ["gridspine-codex-b"]}
    monkeypatch.setattr(channel, "TEAM_LIST", rows)
    assert channel.teams_in("Session: example-lead") == {"CODEX-B"}
    assert channel.teams_in("Session: gridspine-codex-b") == {"CODEX-B"}


def test_registered_team_with_multiletter_id_routes_without_prefix_collision(monkeypatch):
    row = {"who": "Example Studio", "lead": "example-lead", "earlier_leads": [], "area": "Tests"}
    monkeypatch.setitem(channel.TEAM_LIST, "CODEX-AA", row)
    monkeypatch.setitem(channel.TEAMS, "CODEX-AA", row["lead"])
    assert channel.teams_in("Team: CODEX-AA") == {"CODEX-AA"}
    assert channel.teams_in("Session: example-lead-2") == set()


def test_swap_keeps_history_and_rejects_retired_session_claim(monkeypatch):
    from test_channel import msg

    row = channel.TEAM_LIST["CODEX-B"] | {
        "lead": "new-lead",
        "earlier_leads": ["gridspine-codex-b"],
        "lead_since": "2026-12-31T09:45:00Z",
    }
    monkeypatch.setitem(channel.TEAM_LIST, "CODEX-B", row)
    monkeypatch.setitem(channel.TEAMS, "CODEX-B", "new-lead")
    offer = msg("OFFER", "Claude", "CODEX-B")
    retired = msg("ACK", "CODEX-B", "Claude", session="gridspine-codex-b")
    active = msg("ACK", "CODEX-B", "Claude", session="new-lead")
    holders = {}
    channel.standings([offer, retired, active], holders)
    assert retired["problems"]
    assert holders == {"CX-040-r1": "new-lead"}

    historical_offer = dict(offer, at="2026-12-31T09:25:00Z")
    historical_ack = channel.parse({
        "created_at": "2026-12-31T09:30:00Z",
        "body": "Event: ACK\nSender: CODEX-B\nSession: gridspine-codex-b\nAssignment ID: CX-040-r1",
    })
    holders = {}
    channel.standings([historical_offer, historical_ack], holders)
    assert not historical_ack["problems"]
    assert holders == {"CX-040-r1": "gridspine-codex-b"}


def test_roster_swap_invalidates_quick_resume(monkeypatch):
    import resume

    before = resume.register_revision()
    monkeypatch.setitem(channel.TEAM_LIST, "CODEX-B", channel.TEAM_LIST["CODEX-B"] | {"lead": "new-lead"})
    assert resume.register_revision() != before


def test_heartbeat_skips_exact_team_id_and_preserves_single_letter_option(monkeypatch):
    from datetime import datetime
    import heartbeat

    monkeypatch.setitem(channel.TEAMS, "CODEX-AA", "new-lead")
    monkeypatch.setattr(heartbeat, "api", lambda path: [] if "/issues/" in path else None)
    now = datetime.fromisoformat("2027-01-01T01:30:00+00:00")
    active = [line.split(":")[0] for line in heartbeat.silent(now, 30, "A,CODEX-AA")]
    assert active == ["CODEX-B", "CODEX-C", "CODEX-D"]
