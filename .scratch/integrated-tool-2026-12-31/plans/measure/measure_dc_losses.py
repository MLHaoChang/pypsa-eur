"""Measurement only: the staged data centre as shipped and with the import and site-transformer losses of the
one-stage template. Run from pypsa-gui/backend with -p no:cacheprovider --rootdir=. ; writes JSON to MEASURE_OUT."""
import json, os, pathlib, queue, threading, time

import pytest

LINKS = ["grid_import", "site_transformer"]


def _one_stage_losses(monkeypatch, tmp_path):
    from tests.test_eh_staged_hubs import _open

    (tmp_path / "one").mkdir()
    n, _ = _open("eh_datacenter", monkeypatch, tmp_path / "one")
    return n.links.loc[LINKS, "efficiency"].astype(float).to_dict()


@pytest.mark.parametrize("variant", ["as_shipped", "losses"])
def test_measure(variant, monkeypatch, tmp_path):
    import routers.results as R
    from models import energy_hub as M
    from project_templates import eh_templates as T
    from services.adequacy import eh_study
    from services.pypsa_service import PyPSAService
    from tests.test_eh_staged_hubs import _open

    losses = _one_stage_losses(monkeypatch, tmp_path) if variant == "losses" else None
    tid = "eh_datacenter_staged"
    (tmp_path / "staged").mkdir()
    n, cfg = _open(tid, monkeypatch, tmp_path / "staged")
    before = n.links.loc[LINKS, "efficiency"].astype(float).to_dict()
    if losses:
        for k, v in losses.items():
            n.links.at[k, "efficiency"] = v
    start = time.time()
    pack = getattr(M, f"default_{T.TEMPLATE_META[tid]['recommended_archetype']}_pack")()
    report = eh_study.run_eh_study(
        n, pack.model_copy(update={"mc_draws": 500, "mc_seed": 0}), cfg,
        lock=PyPSAService.get_lock(), stop_event=threading.Event(), log_queue=queue.SimpleQueue(),
        stages=("apply_pack", "ens_solve", "mc_certify", "assemble"))
    n = PyPSAService.get_network()
    built = {}
    for c, a in (("generators", "p_nom"), ("links", "p_nom"), ("storage_units", "p_nom"), ("stores", "e_nom")):
        df = getattr(n, c)
        if len(df) and f"{a}_opt" in df:
            new = df.loc[df[f"{a}_extendable"].astype(bool), f"{a}_opt"].astype(float).round(3)
            built[c] = new[new > 1e-3].to_dict()
    def read(a):
        return json.loads(a.body) if getattr(a, "body", None) else a
    try:
        cost = read(R.get_cost_breakdown()).get("total")
    except Exception as exc:  # noqa: BLE001
        cost = f"error: {exc}"
    out = {"variant": variant, "efficiency_before": before, "efficiency_used": n.links.loc[LINKS, "efficiency"].astype(float).to_dict(),
           "cost_total": cost, "grid_import_p_nom_opt": float(n.links.at["grid_import", "p_nom_opt"]) if "p_nom_opt" in n.links else None,
           "grid_import_p_nom": float(n.links.at["grid_import", "p_nom"]),
           "built": built, "report": report.model_dump(mode="json"), "seconds": round(time.time() - start)}
    pathlib.Path(os.environ["MEASURE_OUT"], f"{variant}.json").write_text(json.dumps(out, indent=1, default=str))
