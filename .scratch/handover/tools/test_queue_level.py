import queue_level as q
from test_channel import msg


def test_only_offers_nobody_took_are_waiting():
    e = [msg("OFFER", "Claude", "CODEX-B", f"CX-04{i}-r1") for i in range(3)] + [msg("ACK", "CODEX-B", "Claude", "CX-040-r1")]
    got = q.levels(e)
    assert got["CODEX-B"]["waiting"] == 2 and got["CODEX-B"]["work"] == 1 and got["CODEX-A"]["waiting"] == 0
