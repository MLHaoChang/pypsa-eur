import resume as r

A, B = "a" * 40, "b" * 40


def test_only_a_verdict_on_the_head_counts():
    now, old = r.verdicts([{"body": f"GK OK @{A}: fine"}, {"body": f"SECOND PASS OK @{B}"}, {"body": f"CODEX INTERNAL REVIEW @{B}"}], B)
    assert set(now) == {"SECOND PASS"} and set(old) == {"GK"}


def test_the_last_verdict_on_a_head_wins():
    now, _ = r.verdicts([{"body": f"GK NOT OK @{A}: x"}, {"body": f"GK OK @{A}: y"}], A)
    assert now["GK"][0] == "OK"


def test_next_steps():
    pr = {"state": "open"}
    ok, no = {"GK": ("OK", "")}, {"GK": ("NOT OK", "")}
    assert "ACK" in r.next_step("offered, not acknowledged", None, None, {}, "Codex")
    assert "start" in r.next_step("acknowledged, in work", None, None, {}, "Codex")
    assert "draft" in r.next_step("acknowledged, in work", A, None, {}, "Codex")
    assert "fix" in r.next_step("handed over for review", A, pr, no, "Codex")
    assert "wait for the reviews" in r.next_step("handed over for review", A, pr, ok, "Codex")
    assert "call" in r.next_step("handed over for review", A, pr, ok, "Claude")
