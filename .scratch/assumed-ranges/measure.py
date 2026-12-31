# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
Each template's study over the app's own path, with a fixed number of draws (0: the app's own).

Copy to pypsa-gui/backend/tests/test_zz_measure.py, run it there with pytest and remove it again.
M_TIDS=eh_microgrid,...  M_DRAWS=20000  M_SEED=20261  M_OUT=/somewhere/{tid}.json
"""

import json
import os
import pathlib
import time

import pytest
from tests.test_energy_hub_templates_e2e import T, _poll


@pytest.mark.parametrize("tid", os.environ["M_TIDS"].split(","))
def test_measure(tid, client, tmp_path, monkeypatch, tmp_projects_dir):
    import services.adequacy.mc as M
    from routers import projects as P

    NN, SEED = int(os.environ["M_DRAWS"]), int(os.environ["M_SEED"])
    f = M.mc_adequacy
    runs = []
    seen = {}
    import copy
    import hashlib
    import pickle

    def g(inputs, **k):
        if NN:
            k.update(draws=NN, max_draws=NN, cov_target=0.0, seed=SEED)
        # the same inputs again give the same figures: worked out once
        try:
            key = (
                hashlib.sha256(
                    pickle.dumps(
                        (
                            inputs,
                            sorted(
                                (a, b)
                                for a, b in k.items()
                                if not callable(b) and a != "stop_event"
                            ),
                        )
                    )
                ).hexdigest()
                if NN
                else None
            )
        except Exception:
            key = None
        if key in seen:
            return copy.deepcopy(seen[key])
        r = f(inputs, **k)
        if key:
            seen[key] = copy.deepcopy(r)
        runs.append([r["n_samples"], r["lole_hours"], r["lole_ci"]])
        return r

    monkeypatch.setattr(M, "mc_adequacy", g)
    src = tmp_path / tid
    src.mkdir()
    T.BUILDERS[tid]().export_to_netcdf(str(src / "network.nc"))
    T.write_sidecars(src, tid)
    monkeypatch.setattr(P, "_PROJECT_TEMPLATES_DIR", tmp_path)
    r = client.post(f"/api/projects/from_template/{tid}", params={"name": f"m_{tid}"})
    assert r.status_code == 200, r.text
    name = r.json().get("name", f"m_{tid}")
    meta = client.get(f"/api/projects/{name}/eh_template").json()
    body = {
        "archetype": meta["recommended_archetype"],
        "stages": ["apply_pack", "ens_solve", "mc_certify", "assemble"],
        "budget_solves": 6,
    }
    for k in ("pack_overrides", "dtc_attribution"):
        if meta.get(k):
            body[k] = meta[k]
    t = time.time()
    r = client.post("/api/results/eh_study", json=body)
    assert r.status_code == 200, r.text
    st = _poll(client, "/api/results/eh_study", timeout=6000)
    rep = client.get("/api/results/eh_reference_design").json()
    pathlib.Path(os.environ["M_OUT"].format(tid=tid)).write_text(
        json.dumps(
            {
                "runs": runs,
                "status": st["status"],
                "error": st.get("error"),
                "report": rep,
                "s": time.time() - t,
            },
            default=str,
        )
    )
