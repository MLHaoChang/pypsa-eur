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
    assert msg("ACK", "CODEX-D", "Claude")["problems"] == ["unknown team CODEX-D"]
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
