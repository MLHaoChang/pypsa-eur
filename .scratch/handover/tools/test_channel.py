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
