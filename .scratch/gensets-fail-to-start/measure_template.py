# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
A template's reliability figures through the app's own path: project from the template, its settings, its study.

Run from pypsa-gui/backend: ``PYTHONPATH=../..:. python tests/measure_template.py eh_datacenter_staged 1``
(template, seed, 0 if left out; ``--goal 3`` sets a goal of 3 h a year for a template without one).
Prints hours, interruptions, ranges and draws; works on any branch with ``enough_draws.py``, without the count hours only.

Quote these figures, never ones from ``eh_stage_fixtures``: its price of unserved energy is far below a template's.
Beside a range that a missed goal ended early, the middle value is rough. pytest doesn't collect this file by itself.
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import sys
import time


def _numbers(certification: dict, hub) -> list[str]:
    """Hours a year: the study keeps a period's, and the horizon's, whole."""
    p = certification.get("payload") or {}
    verdict = (p.get("goal") or {}).get("verdict", "no goal")
    out = [
        f"study: {certification.get('status')}, {p.get('n_samples')} draws, {verdict}"
    ]
    if certification.get("note"):
        out.append(f"  note: {certification['note']}")
    years = {
        str(name): float(sum(hub.weights[s:e])) / 8760.0 for name, s, e in hub.periods
    }

    def line(name, hours, ci, y):
        low, high = (None if x is None else x / y for x in ci)
        top = "no upper end" if high is None else f"{high:.2f}"
        return f"  {name}, {y:.3g} years: {hours / y:.2f} h a year, range {low:.2f} to {top}"

    for name, v in (p.get("by_period") or {}).items():
        out.append(line(name, v["lole_hours"], v["lole_ci"], years[str(name)]))
    if p.get("lole_ci"):
        whole = sum(v["lole_hours"] for v in p["by_period"].values())
        out.append(line("together", whole, p["lole_ci"], sum(years.values())))
    return out


def _interruptions(net, cfg, rows, pockets, hub, areas, seed: int) -> list[str]:
    """Counted on what the study simulated, with its own looks, until the answer is clear."""
    from services.adequacy import critical_feeders as cf
    from services.adequacy import enough_draws as E
    from services.adequacy import feeder_interruptions as fi
    from services.adequacy import lole_verdict as lv
    from services.adequacy import mc, mc_zonal
    from services.adequacy import outage_frequency as of
    from services.adequacy.interruption_draws import InterruptionDraws

    names = of.critical_names(net)
    critical = of.critical_load(
        net, names, cfg=cfg,
        pocket_buses={cf.mc_pocket_name(p): p.pocket_buses for p in pockets if p.sampled},
        feeder_buses={cf.mc_pocket_name(p): p.pocket_buses for p in pockets if not p.sampled and p.unmet is None},
    )  # fmt: skip
    feeders, left = fi.closed_form(
        pockets, rows, critical.behind_feeders if critical else None
    )
    tally = of.Tally(
        hub, areas=areas, feeders=feeders, left_out=left, critical=critical
    )
    # What the count lacks would hold every answer at "not decided"; it is printed instead.
    lacks, tally.lacks = list(tally.lacks), []
    also = InterruptionDraws(tally, 1.0)

    class Looks:
        counts = lv.looks(500, E.MAX_LOOP_DRAWS)
        looked = 0

        def room(self, n):
            return next((c for c in self.counts if c > n), n) - n

        def drew(self, n):
            pass

        def __call__(self, hours):
            self.looked = len(hours[0])
            return also(self.looked, len(self.counts))

    until = Looks()
    kw = dict(draws=500, max_draws=until.counts[-1], seed=E.study_seed(seed), until=until, batch=E._batch(hub),
              count=tally.count)  # fmt: skip
    if areas:
        res = mc_zonal.zonal_mc_adequacy(
            mc_zonal.ZonalInputs(hub=hub, areas=tuple(areas)), **kw
        )
    else:
        res = mc.mc_adequacy(hub, **kw)
    found = also.result(res)
    goal = found["goal"]
    out = [f"interruptions of {', '.join(sorted(names)) or 'the whole load'}: {until.looked} draws, "
           f"at most 1 a year: {goal.get('state')}"]  # fmt: skip
    for period, sides in found["by_period"].items():
        for side, v in sides.items():
            if isinstance(v, dict) and "per_year" in v:
                ci = (goal.get("ranges") or {}).get(period, {}).get(side)
                out.append(
                    f"  {period}, {side}: {v['per_year']:.3f} a year, range {ci}"
                )
    return out + [f"  not counted: {x}" for x in [*lacks, *left]]


def test_measure(client, tmp_path, monkeypatch, tmp_projects_dir, capsys):
    from services import flow_service
    from services.adequacy import critical_feeders as cf
    from services.adequacy import eh_stages, mc, mc_zonal

    try:
        from services.adequacy import enough_draws as E
    except ImportError:
        E = None
    from services.pypsa_service import PyPSAService
    from tests.test_dc_load_profile import _stage

    tid, seed, target = json.loads(os.environ["MEASURE_TEMPLATE"])
    own = json.loads(os.environ.get("MEASURE_SETS", "{}"))
    from tests.test_dc_load_profile import T as _t

    if tid == "eh_site":
        from project_templates.eh_site import _T as _t
    try:
        from services.adequacy import start_failures as sf
    except ImportError:  # a branch without the failed starts
        sf = None
    if "p" in own:
        monkeypatch.setattr(sf, "START_FAILURE", own["p"])
        monkeypatch.setattr(sf, "START_FAILURE_HIGH", own["high"])
    plain, changed = _t._outage, []

    def outage(n, component, name, rate, mttr_h):
        if (
            "q" in own
            and component == "generators"
            and n.generators.at[name, "carrier"] in sf.CARRIERS
        ):
            changed.append((name, rate, mttr_h))
            rate, mttr_h = own["q"], own["mttr"]
        plain(n, component, name, rate, mttr_h)

    monkeypatch.setattr(_t, "_outage", outage)
    if tid != "eh_site":
        _stage(tmp_path, monkeypatch, tid)
    if tid == "eh_site":
        from project_templates import eh_site as _site

        shipped = _site.solver_config(_site.site_params(None))
    else:
        shipped = json.loads((tmp_path / tid / "solver_config.json").read_text())
    made = client.post(f"/api/projects/from_template/{tid}", params={"name": "measure"})
    assert made.status_code == 200, made.text
    meta = client.get(
        f"/api/projects/{made.json().get('name', 'measure')}/eh_template"
    ).json()
    cfg = client.get("/api/simulation/solver_config").json()
    assert cfg["voll"] == shipped["voll"], (
        "the project doesn't hold the template's own settings"
    )
    body = flow_service.site_card_study_body(
        meta, PyPSAService.get_solver_state().get("solver_config")
    )
    if target is not None:
        body.setdefault("pack_overrides", {}).update(
            target_lole_h=target, certification_metric="mc_lole"
        )

    if hasattr(E, "study_seed"):
        real_seed = E.study_seed
        monkeypatch.setattr(E, "study_seed", lambda _seed: real_seed(seed))
    more = json.loads(os.environ.get("MEASURE_MC", "{}"))
    if more:
        body["mc"] = {**(body.get("mc") or {}), **more}
    if os.environ.get("MEASURE_FIRST"):
        E.MAX_LOOP_DRAWS = max(E.MAX_LOOP_DRAWS, int(os.environ["MEASURE_FIRST"]))
        plan = E.draw_plan
        monkeypatch.setattr(
            E,
            "draw_plan",
            lambda *x, **k: plan(
                *x, **{**k, "first": int(os.environ["MEASURE_FIRST"])}
            ),
        )
    got, simulated = {"pockets": []}, []
    pockets, specs = eh_stages._critical_pockets, cf.mc_pocket_specs
    zonal, one = mc_zonal.simulate_zonal_blocks, mc._simulate_blocks

    def see_pockets(network, scope, inputs, *, cfg):
        got.update(cfg=cfg, net=network, rows=scope.critical_feeders)
        return pockets(network, scope, inputs, cfg=cfg)

    def see_specs(n, rows, found, inputs):
        got["pockets"] = found
        return specs(n, rows, found, inputs)

    def see_zonal(z, **kw):
        simulated.append((z.hub, z.areas))
        return zonal(z, **kw)

    see_zonal.counts_pockets = getattr(zonal, "counts_pockets", False)

    def see_hub(x, **kw):
        simulated.append((x, ()))
        return one(x, **kw)

    monkeypatch.setattr(eh_stages, "_critical_pockets", see_pockets)
    monkeypatch.setattr(cf, "mc_pocket_specs", see_specs)
    monkeypatch.setattr(mc_zonal, "simulate_zonal_blocks", see_zonal)
    monkeypatch.setattr(mc, "_simulate_blocks", see_hub)
    began = time.time()
    asked = client.post("/api/results/eh_study", json=body)
    assert asked.status_code == 200, asked.text
    while (state := client.get("/api/results/eh_study").json())["status"] == "running":
        time.sleep(1)
    monkeypatch.undo()
    lines = [f"== {tid}, seed {seed}, {cfg['voll']:g} EUR/MWh unserved, study {state['status']} "
             f"{state.get('error') or ''} in {time.time() - began:.0f} s"]  # fmt: skip
    report = state.get("report") or {}
    certification = (report.get("sections") or {}).get("certification") or {}
    if not simulated:
        lines.append(f"no simulation: {certification.get('note')}")
    else:
        lines += _numbers(certification, simulated[0][0])
    try:
        importlib.import_module("services.adequacy.interruption_draws")
    except ModuleNotFoundError:
        lines.append("interruptions: this branch doesn't count them")
    else:
        if simulated:
            hub, areas = simulated[0]
            lines += _interruptions(
                got["net"], got["cfg"], got["rows"], got["pockets"], hub, areas, seed
            )
    p = certification.get("payload") or {}
    if os.environ.get("MEASURE_JSON"):
        json.dump(
            p,
            open(os.environ["MEASURE_JSON"], "w"),
            default=str,
            indent=1,
            sort_keys=True,
        )
        json.dump(
            {
                "study": state,
                "review": client.get("/api/results/eh_review").json(),
                "template": meta,
            },
            open(os.environ["MEASURE_JSON"] + ".all", "w"),
            default=str,
        )
    lines.append(f"  changed: {changed}")
    lines.append(f"  worst: {str(p.get('worst_starts'))[:700]}")
    with capsys.disabled():
        print("\n" + "\n".join(lines))


if __name__ == "__main__":
    import pytest

    ask = argparse.ArgumentParser()
    ask.add_argument("template")
    ask.add_argument("seed", nargs="?", type=int, default=0)
    ask.add_argument("--goal", type=float)
    a = ask.parse_args()
    os.environ["MEASURE_TEMPLATE"] = json.dumps([a.template, a.seed, a.goal])
    sys.exit(
        pytest.main(["-q", "-s", "-W", "ignore", "-p", "no:cacheprovider", __file__])
    )
