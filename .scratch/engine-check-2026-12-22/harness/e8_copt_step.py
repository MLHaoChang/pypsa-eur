# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E8: the outage table's fixed 1 MW step against exact enumeration, by site size and on the shipped templates.

Copy to pypsa-gui/backend/tests/test_zz_copt.py and run pytest -s.
"""
import itertools, os, time
import numpy as np
import pandas as pd
import pytest
from services.adequacy import copt as C
from tests.test_energy_hub_templates_e2e import _project_from_template


def _exact(units, load):
    h = e = 0.
    for st in itertools.product((0, 1), repeat=len(units)):
        p, cap = 1., 0.
        for (c, q), up in zip(units, st):
            p *= (1 - q) if up else q; cap += c * up
        d = np.maximum(load - cap, 0); h += p * np.count_nonzero(d > 1e-9 * max(load)); e += p * d.sum()
    return h, e


def _app(units, load, step=1.0):
    s = pd.Series(load, index=pd.date_range("2030-01-01", periods=len(load), freq="h"))
    u = [C.CoptUnit(name=f"u{i}", capacity_mw=c, q=q, basis="FOR", mttr_hours=6.) for i, (c, q) in enumerate(units)]
    m = C.screening_analysis(u, s, weights=pd.Series(1., index=s.index), voll=0., delta_mw=step)["metrics"]
    return m["lole_hours"], m["eue_mwh"]


def test_scale():
    for s in (10., 1., .5, .2, .1, .05, .01, .001):
        units = [(60.3 * s, .001), (60.3 * s, .05), (60.3 * s, .05)]
        load = s * (100 + 25 * np.sin(np.arange(24) * 2 * np.pi / 24))
        (h, e), (ah, ae), (fh, _) = _exact(units, load), _app(units, load), _app(units, load, .001 * s)
        print(f"RESULT load up to {125*s:8.3f} MW: exact {h:.4f} h {e/s:.3f} | app {ah:.4f} h {ae/s:.3f} | step a thousandth {fh:.4f} h")


def test_too_good():
    """Capacity just below the load: truly short in every hour."""
    for units, load in (([(3.3, 0.)] * 3, 10.), ([(.45, 0.)] * 2, .95), ([(.09, 0.)], .1)):
        h, _ = _exact(units, np.full(24, load)); ah, _ = _app(units, np.full(24, load))
        print(f"RESULT {len(units)} units of {units[0][0]} MW that never fail, load {load} MW: exact {h:.2f} of 24 h short, app {ah:.2f}")


@pytest.mark.skipif("E8_TID" not in os.environ, reason="")
def test_template(client, tmp_path, monkeypatch, tmp_projects_dir):
    tid = os.environ["E8_TID"]
    _project_from_template(client, tmp_path, monkeypatch, tid)
    r = client.post("/api/simulation/run"); assert r.status_code == 200, r.text
    for _ in range(3000):
        st = client.get("/api/simulation/status").json()
        if st.get("status") not in ("running", "queued", "building", "solving"): break
        time.sleep(.2)
    print("RESULT", tid, "solve", st.get("status"))
    real, seen = C.screening_analysis, []
    for step in (1.0, .1, .01):
        monkeypatch.setattr(C, "screening_analysis", lambda u, r, **k: (seen.append((u, r, k["weights"])), real(u, r, **{**k, "delta_mw": step}))[1])
        r = client.get("/api/results/copt")
        if r.status_code != 200:
            print("RESULT", tid, step, r.status_code, r.text[:300]); return
        m = r.json()["metrics"]
        print(f"RESULT {tid} step {step}: {m['lole_hours']:.4f} h, {m['eue_mwh']:.4f} MWh, load up to {float(np.max(seen[-1][1])):.2f} MW, units "
              f"{[(round(u.capacity_mw, 3), u.q) for u in seen[-1][0]][:10]}")
