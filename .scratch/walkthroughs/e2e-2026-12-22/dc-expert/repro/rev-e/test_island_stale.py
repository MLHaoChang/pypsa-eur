from tests.test_campus_island_service import project, _config, user_and_db, _hub  # noqa
from services import campus_electrical_service as ce, project_registry
from services import campus_island_report as cir
import json
def test_x(project, monkeypatch):
    from services import chat_tools as T
    ce.save_island(project,_config())
    ce.run_island_study(project)
    d=project_registry.ensure_project_dir(project)
    def cost(): 
        t=[t for t in cir.island_report(project)["tables"] if t["id"]=="costs"][0]
        return t["rows"]
    print("\nBEFORE", cost(), "campus.stale", ce.get_state(project)["stale"])
    # the hub is edited and saved: load 10 -> 15 MW
    _hub(load=15.0, gensets=[("g",20.0)]).export_to_netcdf(str(d/"network.nc"))
    from routers import results_displayed as RD
    monkeypatch.setattr(RD,"_campus_project",lambda: project)
    print("AFTER EDIT shown", cost())
    print("campus.stale (Guided pill)", ce.get_state(project)["stale"], "| Expert island view freshness", RD._campus_freshness(project))
    monkeypatch.setattr(T,"_gridspine_project",lambda db,u,p: project)
    out=T.DISPATCHERS["campus_island_config"](project_id="Island Hub")
    print("chat keys", sorted(out), "| study keys", sorted(out["study"]))
    print("report extra keys", {k:v for k,v in cir.island_report(project).items() if k!="tables"})
    ce.run_island_study(project)
    print("RERUN", cost())
