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


def test_cursor_bound_to_team_channel_and_register(tmp_path, capsys):
    f = tmp_path / "cursor.json"
    row = {"id": 4, "created_at": "2026-12-31T18:00:00Z",
           "updated_at": "2026-12-31T18:00:00Z", "body": ""}
    r.save_cursor(f, "CODEX-A", "owner/repo#1", A, [row])
    assert r.load_cursor(f, "CODEX-A", "owner/repo#1", A) == r.channel.comment_cursor(row)
    assert r.load_cursor(f, "CODEX-B", "owner/repo#1", A) is None
    assert r.load_cursor(f, "CODEX-A", "owner/repo#2", A) is None
    assert r.load_cursor(f, "CODEX-A", "owner/repo#1", B) is None


def test_quick_output_carries_messages_to_team_but_no_ownership_claim(capsys):
    rows = [
        {"created_at": "2026-12-31T18:00:00Z", "html_url": "one",
         "body": "Event: ANSWER\nSender: Claude coordinator\nRecipient: all teams\nNext action: refresh the contract"},
        {"created_at": "2026-12-31T18:00:01Z", "html_url": "two",
         "body": "Event: OFFER\nSender: Claude coordinator\nRecipient: CODEX-B\nAssignment ID: CX-011-r1"},
    ]
    r.print_updates(rows, "CODEX-A")
    output = capsys.readouterr().out
    assert "refresh the contract" in output and "CX-011-r1" not in output
    assert "full resume" in output and "before ACK or push" in output


def test_quick_falls_back_when_anchor_lost_and_preserves_default(monkeypatch, tmp_path, capsys):
    cursor = tmp_path / "a.json"
    issue = "MLHaoChang/gridspine-private#1"
    row = {"id": 4, "created_at": "2026-12-31T18:00:00Z",
           "updated_at": "2026-12-31T18:00:00Z", "body": ""}
    r.save_cursor(cursor, "CODEX-A", issue, A, [row])
    calls = []
    monkeypatch.setattr(r, "register_revision", lambda: A)
    monkeypatch.setattr(r.channel, "fetch_since", lambda *_a: calls.append("quick"))
    monkeypatch.setattr(r.channel, "fetch", lambda *_a: calls.append("full") or [row])
    monkeypatch.setattr(r.json, "load", lambda _f: {"assignments": []})
    monkeypatch.setattr(r.sys, "argv", ["resume.py", "--for", "CODEX-A", "--quick", str(cursor)])
    r.main()
    assert calls == ["quick", "full", "full"]
    assert "full" in capsys.readouterr().out.lower()
    calls.clear()
    monkeypatch.setattr(r.sys, "argv", ["resume.py", "--for", "CODEX-A"])
    r.main()
    assert calls == ["full"]


def test_fallback_seeds_from_channel_not_pr_and_surfaces_broadcast(monkeypatch, tmp_path, capsys):
    cursor = tmp_path / "a.json"
    issue = "MLHaoChang/gridspine-private#1"
    at = "2026-12-31T18:00:00Z"
    rows = [
        {"id": 10, "created_at": at, "updated_at": at, "body":
         "Event: OFFER\nSender: Claude\nRecipient: CODEX-A\nAssignment ID: CX-001-r1\nBranch: codex/x"},
        {"id": 11, "created_at": at, "updated_at": at, "body":
         "Event: STATUS\nSender: Claude\nRecipient: all\nNext action: shared correction"},
    ]

    def github(path):
        if "matching-refs" in path:
            return [{"ref": "refs/heads/codex/x", "object": {"sha": A}}]
        if "/pulls?" in path:
            return [{"number": 1, "state": "open", "head": {"sha": A}, "html_url": "pr"}]
        return [{"id": 99, "created_at": at, "updated_at": at, "body": f"GK OK @{A}"}]

    monkeypatch.setattr(r, "gh", github)
    monkeypatch.setattr(r, "register_revision", lambda: A)
    monkeypatch.setattr(r.channel, "fetch", lambda *_a: rows)
    monkeypatch.setattr(r.json, "load", lambda _f: {"assignments": []})
    monkeypatch.setattr(r.sys, "argv", ["resume.py", "--for", "CODEX-A", "--quick", str(cursor)])
    r.main()
    assert r.load_cursor(cursor, "CODEX-A", issue, A)["id"] == 11
    assert "shared correction" in capsys.readouterr().out


def test_unstable_fallback_does_not_advance_cursor(monkeypatch, tmp_path, capsys):
    cursor = tmp_path / "a.json"
    issue = "MLHaoChang/gridspine-private#1"
    at = "2026-12-31T18:00:00Z"
    row = {"id": 4, "created_at": at, "updated_at": at, "body": ""}
    r.save_cursor(cursor, "CODEX-A", issue, A, [row])
    snapshots = iter([[dict(row, id=5)], [dict(row, id=6)]])
    monkeypatch.setattr(r, "register_revision", lambda: A)
    monkeypatch.setattr(r.channel, "fetch_since", lambda *_a: None)
    monkeypatch.setattr(r.channel, "fetch", lambda *_a: next(snapshots))
    monkeypatch.setattr(r.json, "load", lambda _f: {"assignments": []})
    monkeypatch.setattr(r.sys, "argv", ["resume.py", "--for", "CODEX-A", "--quick", str(cursor)])
    r.main()
    assert r.load_cursor(cursor, "CODEX-A", issue, A)["id"] == 4
    assert "cursor unchanged" in capsys.readouterr().out.lower()
