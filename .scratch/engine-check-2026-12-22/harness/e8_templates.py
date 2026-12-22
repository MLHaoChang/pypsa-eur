# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E8, asked by the coordinator: the least-cost run against the joint optimisation on the shipped templates.
Copy to pypsa-gui/backend/tests/test_zz_e8_templates.py and run pytest. E8_TID = template, E8_OUT = result file;
optional: E8_PF = power factor limit at the grid connection, E8_LOADPF = "IT,others" for the loads,
E8_NOJOINT = 1 skips the joint optimisation. The IT rule matches "IT" in a load's name, so it also hits "HOSPITAL"."""
import json, os, time, traceback
import pytest, yaml
from tests.test_energy_hub_templates_e2e import _project_from_template
from services import campus_electrical_service as ce
from gridspine.drivers import campus_study as cs
from gridspine.static import campus_invest as ci
from gridspine.static.campus_flow import SizingCriteria

OUT = os.environ["E8_OUT"]


def rows(o):
    inv = o["investment"]
    inv = inv[inv["action"] != "renew"] if "action" in inv else inv
    return inv[["need", "library_id", "units", "annualised_eur_per_a", "status", "reason"]].to_dict("records")


def test_it(client, tmp_path, monkeypatch, tmp_projects_dir, tmp_path_factory):
    tid = os.environ["E8_TID"]
    rec = {"tid": tid}
    def save():
        json.dump(rec, open(OUT, "w"), default=str, indent=1)
    t = time.time()
    try:
        name = _project_from_template(client, tmp_path, monkeypatch, tid)
        r = client.post("/api/simulation/run")
        assert r.status_code == 200, r.text
        while True:
            s = client.get("/api/simulation/status").json()
            if not s.get("running", s.get("status") == "running"):
                break
            time.sleep(.5)
        rec["solve"] = {k: s.get(k) for k in ("status", "condition", "termination_condition", "objective", "error")}
        rec["solve_s"] = time.time() - t; save()
        r = client.post(f"/api/projects/{name}"); assert r.status_code == 200, r.text
        from services import chat_tools, project_registry
        from db import session as dbs
        from db.models import Project
        with dbs.SessionLocal() as db:
            row = next(p for p in db.query(Project).all() if p.name == name)
            _ = row.id, row.storage_name if hasattr(row, "storage_name") else None
            text, skipped = ce.planned_draft(row)
            rec["skipped"] = skipped
            spec = yaml.safe_load(text)
            rec["trafos"] = {k: {a: (v.get(a) or {}).get("value") if isinstance(v.get(a), dict) else v.get(a) for a in ("sn_mva", "vk_percent", "hv_bus", "lv_bus", "existing")} for k, v in spec["campus"].get("transformers", {}).items()}
            rec["loads"] = {k: [v["p_mw"]["value"], v["pf"]["value"]] for k, v in spec["campus"]["units"].items() if v["kind"] == "load"}
            if os.environ.get("E8_LOADPF"):
                it, other = map(float, os.environ["E8_LOADPF"].split(","))
                for k, v in spec["campus"]["units"].items():
                    if v["kind"] == "load":
                        v["pf"] = {"value": it if "IT" in k.upper().replace("CRITICAL", "") else other, "source": "assumed"}
                rec["loads_set"] = {k: [v["p_mw"]["value"], v["pf"]["value"]] for k, v in spec["campus"]["units"].items() if v["kind"] == "load"}
            d = tmp_path / "run"; d.mkdir()
            cs.prepare_campus(d, spec, ce._network(row))
            cs.rank_campus(d, k=ce.DEFAULTS["k"])
            libtext, over, basis = ce._engine_library(row, ce.campus_dir(row))
            lib = tmp_path / "lib.yaml"; lib.write_bytes(libtext.encode())
            lib = lib if over else None
            kw = dict(criteria=SizingCriteria(margin=.2, n_minus_1=True), profile=ce.DEFAULTS["profile"], pf=float(os.environ["E8_PF"]) if os.environ.get("E8_PF") else None, pcc_switchgear=True, pcc_tap_control="campus")
            def go(tag, **k):
                t0 = time.time()
                try:
                    o = cs.invest_campus(d, lib, **kw, **k)
                    c = o["compliance"]
                    rec[tag] = dict(rows=rows(o), unresolved=o["unresolved"], history=o["history"].to_dict("records"),
                        checks=c[["check", "value", "value_with_measures", "limit", "status_with_measures", "detail_with_measures"]].to_dict("records"), summary=o.get("summary"),
                        fallback=o.get("fallback"), s=time.time() - t0)
                    if k.get("method") == "milp":
                        rec[tag]["milp_history"] = o["milp_history"][["iteration","cost","feasible","choice","note","slack_on"]].to_dict("records")
                except Exception as e:
                    rec[tag] = dict(error=repr(e), tb=traceback.format_exc()[-1500:])
                save()
            go("least")
            real = ci._reactive_candidates
            monkeypatch.setattr(ci, "_reactive_candidates", lambda l, kv, a, b, i: real(l, kv, a / 1.2, b / 1.2, i))
            go("least_no_q_margin")
            monkeypatch.setattr(ci, "_reactive_candidates", real)
            if not os.environ.get("E8_NOJOINT"): go("joint", method="milp")
    except Exception as e:
        rec["error"] = repr(e); rec["tb"] = traceback.format_exc()[-2500:]
    rec["total_s"] = time.time() - t; save()
