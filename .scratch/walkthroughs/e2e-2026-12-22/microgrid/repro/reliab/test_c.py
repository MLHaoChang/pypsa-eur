# ruff: noqa  (audit repro script, run by hand)
from h import *


def test_m(client):
    print(">>", {k: str(v)[:80] for k, v in make(client, "eh_microgrid").items()})
