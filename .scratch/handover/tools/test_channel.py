import channel as c


def ev(event, aid, sender="Codex", at="2", to="Claude"):
    return c.parse({"created_at": at, "body": f"Event: {event}\nSender: {sender}\nRecipient: {to}\nAssignment ID: {aid}\nNext action: go\non"})


def test_an_ack_counts_only_for_the_revision_it_names():
    e = [ev("OFFER", "CX-001-r1", "Claude"), ev("OFFER", "CX-001-r2", "Claude"), ev("ACK", "CX-001-r1")]
    assert c.standings(e) == {"CX-001-r1": "void (newer revision)", "CX-001-r2": "offered, not acknowledged"}
    assert e[2]["problems"]


def test_the_normal_way_and_a_text_over_two_lines():
    e = [ev("OFFER", "CX-001-r1", "Claude"), ev("ACK", "CX-001-r1"), ev("STATUS", "CX-001-r1"), ev("HANDOFF", "CX-001-r1")]
    assert c.standings(e) == {"CX-001-r1": "handed over for review"}
    assert e[0]["next action"] == "go\non"


def test_codex_cannot_offer_and_an_unknown_assignment_is_named():
    e = [ev("OFFER", "CX-009-r1"), ev("ACK", "CX-008-r1")]
    assert c.standings(e) == {} and e[0]["problems"] and e[1]["problems"]


def test_new_for_one_side_leaves_out_its_own_and_older_ones():
    e = [ev("ACK", "CX-001-r1", at="1"), ev("STATUS", "CX-001-r1", at="3"), ev("OFFER", "CX-002-r1", "Claude", "4", "Codex")]
    assert [x["at"] for x in c.new_for(e, "Claude", "2")] == ["3"]
    assert [x["at"] for x in c.new_for(e, "Codex", "2")] == ["4"]


def ack(session):
    return c.parse({"created_at": "2", "body": f"Event: ACK\nSender: Codex\nSession: {session}\nAssignment ID: CX-001-r1"})


def test_the_first_ack_holds_and_a_second_session_is_refused():
    e, held = [ev("OFFER", "CX-001-r1", "Claude"), ack("a"), ack("a"), ack("b")], {}
    c.standings(e, held)
    assert held == {"CX-001-r1": "a"}
    assert not e[2]["problems"] and e[3]["problems"] == ["already held by session a"]


def test_a_handoff_without_an_ack_is_refused():
    e = [ev("OFFER", "CX-001-r1", "Claude"), ev("HANDOFF", "CX-001-r1")]
    assert c.standings(e)["CX-001-r1"].startswith("offered") and e[1]["problems"]


NEW = "2026-12-31T10:00:00Z"


def msg(event, sender, to, aid="CX-040-r1", session=""):
    return c.parse({"created_at": NEW, "body": f"Event: {event}\nSender: {sender}\nSession: {session}\nRecipient: {to}\nAssignment ID: {aid}"})


def test_only_the_team_it_was_offered_to_can_take_a_package():
    e, teams = [msg("OFFER", "Claude", "CODEX-B"), msg("ACK", "CODEX-C", "Claude"), msg("ACK", "CODEX-B", "Claude")], {}
    assert c.standings(e[:2], teams=teams)["CX-040-r1"] == "offered, not acknowledged" and teams == {"CX-040-r1": "CODEX-B"}
    assert e[1]["problems"] == ["it belongs to CODEX-B, not to CODEX-C"]
    assert c.standings([e[0], e[2]])["CX-040-r1"] == "acknowledged, in work"


def test_another_team_cannot_hand_over_block_or_give_back():
    for kind in ("HANDOFF", "BLOCKED", "RELEASE"):
        e = [msg("OFFER", "Claude", "CODEX-B"), msg("ACK", "CODEX-B", "Claude"), msg(kind, "CODEX-A", "Claude")]
        assert c.standings(e)["CX-040-r1"] == "acknowledged, in work" and e[2]["problems"]


def test_a_message_without_a_team_is_named_and_an_old_one_is_team_a():
    assert msg("OFFER", "Claude", "Codex")["problems"] == ["names no Codex team as Recipient"]
    assert msg("ACK", "Codex", "Claude")["problems"] == ["names no Codex team as Sender"]
    assert msg("ACK", "CODEX-X", "Claude")["problems"] == ["unknown team CODEX-X"]
    assert msg("OFFER", "Claude", "CODEX-A, CODEX-B")["problems"] == ["an OFFER goes to one team"]
    assert msg("ACK", "CODEX-B", "Claude", session="gridspine-codex-c")["problems"] == ["names two Codex teams as Sender"]
    assert msg("ACK", "Codex", "Claude", session="gridspine-codex-c")["from"] == {"CODEX-C"}
    assert ev("ACK", "CX-001-r1")["from"] == {"CODEX-A"}


def test_each_team_reads_its_own_messages_and_those_to_all():
    e = [msg("STATUS", "Claude", "CODEX-B"), msg("STATUS", "Claude", "all Codex teams"), msg("STATUS", "CODEX-B", "Claude")]
    assert [len(c.new_for(e, s, "")) for s in ("CODEX-A", "CODEX-B", "CODEX-C", "Claude")] == [1, 2, 1, 1]


def test_a_reassignment_is_a_new_revision_for_the_other_team():
    e = [msg("OFFER", "Claude", "CODEX-B"), msg("ACK", "CODEX-B", "Claude"), msg("OFFER", "Claude", "CODEX-C", "CX-040-r2"),
         msg("HANDOFF", "CODEX-B", "Claude"), msg("ACK", "CODEX-C", "Claude", "CX-040-r2")]
    assert c.standings(e) == {"CX-040-r1": "void (newer revision)", "CX-040-r2": "acknowledged, in work"}


def test_broadcast_reaches_every_team_even_when_some_are_named():
    e = msg("STATUS", "Claude", "all teams, especially CODEX-B")
    assert e["to"] == set(c.TEAMS)


def test_incremental_fetch_pages_and_checks_the_anchor(monkeypatch):
    rows = [
        {"id": i, "created_at": f"2026-12-31T17:00:{i:02d}Z",
         "updated_at": f"2026-12-31T17:00:{i:02d}Z", "body": str(i)}
        for i in range(1, 6)
    ]
    calls = []

    def api(_cmd, **_kwargs):
        calls.append(_cmd[-1])
        return c.json.dumps(rows[((len(calls)-1)%3)*2:((len(calls)-1)%3+1)*2])

    monkeypatch.setattr(c.subprocess, "check_output", api)
    anchor = c.comment_cursor(rows[0])
    assert c.fetch_since("owner/repo#1", anchor, page_size=2) == rows[1:]
    assert len(calls) == 6
    assert all("since=" in path for path in calls)


def test_edited_or_missing_anchor_or_older_edit_needs_full_read(monkeypatch):
    row = {"id": 4, "created_at": NEW, "updated_at": NEW, "body": "old"}
    anchor = c.comment_cursor(row)
    for rows in ([], [dict(row, body="edited")], [dict(row, id=3), row]):
        monkeypatch.setattr(c.subprocess, "check_output", lambda *_a, **_kw: c.json.dumps(rows))
        assert c.fetch_since("owner/repo#1", anchor) is None


def test_codex_broadcast_reaches_other_teams():
    e = msg("STATUS", "CODEX-A", "all teams")
    assert c.new_for([e], "CODEX-B", "") == [e]
    assert c.new_for([e], "CODEX-A", "") == []


def test_changed_offset_pages_need_a_full_read(monkeypatch):
    rows = [
        {"id": i, "created_at": NEW, "updated_at": NEW, "body": str(i)}
        for i in range(1, 5)
    ]
    pages = iter([rows[:2], rows[2:], [], rows[:2], rows[3:]])
    monkeypatch.setattr(c.subprocess, "check_output", lambda *_a, **_kw: c.json.dumps(next(pages)))
    assert c.fetch_since("owner/repo#1", c.comment_cursor(rows[0]), page_size=2) is None


def _from_helper(event, aid="", sender="Codex coordination (dashboard handover from CODEX-A)"):
    body = f"Event: {event}\nSender: {sender}\nSession: gridspine-codex-0\nRecipient: Claude coordinator\n"
    return c.parse({"created_at": "2027-01-01T05:10:00Z", "body": body + (f"Assignment ID: {aid}\n" if aid else "")})


def test_the_helper_coordinator_reaches_claude_and_is_reached():
    e = _from_helper("STATUS")
    assert (e["from"], e["to"], e["problems"]) == ({"CODEX-0"}, {"CLAUDE"}, [])
    assert c.new_for([e], "Claude", "") == [e]
    back = c.parse({"created_at": "2027-01-01T05:11:00Z",
                    "body": "Event: STATUS\nSender: Claude coordinator\nRecipient: CODEX-0\n"})
    assert back["to"] == {"CODEX-0"} and not back["problems"]
    assert c.new_for([back], "CODEX-0", "") == [back] and not c.new_for([back], "CODEX-A", "")


def test_the_helper_coordinator_changes_no_assignment():
    offer = c.parse({"created_at": "2027-01-01T05:00:00Z", "body":
                     "Event: OFFER\nSender: Claude coordinator\nRecipient: CODEX-B\nAssignment ID: CX-900-r1\n"})
    note, ack = _from_helper("STATUS", "CX-900-r1"), _from_helper("ACK", "CX-900-r1")
    assert c.standings([offer, note, ack])["CX-900-r1"].startswith("offered")
    assert not note["problems"] and ack["problems"]
