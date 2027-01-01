"""The team list is the only place that says who fills a place: a swap is one row."""

import json

import channel


def test_every_team_has_what_the_tools_read():
    for team, row in channel.TEAM_LIST.items():
        assert set(row) == {"who", "lead", "earlier_leads", "area"}, team
        assert row["who"] and row["lead"] and row["area"]


def test_after_a_swap_old_and_new_lead_both_mean_the_place(monkeypatch):
    rows = json.loads(json.dumps(channel.TEAM_LIST))
    rows["CODEX-B"] |= {"who": "Example Studio", "lead": "Example-Lead", "earlier_leads": ["gridspine-codex-b"]}
    monkeypatch.setattr(channel, "TEAM_LIST", rows)
    assert channel.teams_in("Session: example-lead") == {"CODEX-B"}
    assert channel.teams_in("Session: gridspine-codex-b") == {"CODEX-B"}
