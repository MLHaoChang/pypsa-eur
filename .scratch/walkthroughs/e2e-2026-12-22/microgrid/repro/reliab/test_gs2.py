# ruff: noqa  (audit repro script, run by hand)
from h import *


def test_m(client):
    try:
        import gridspine

        print(">> gridspine", gridspine.__file__)
    except Exception as e:
        print(">> gridspine", e)
    p = make(client, "eh_microgrid_staged")["name"]
    s = study(client)
    print(">>", s["report"]["cost_at_target_eur"])
