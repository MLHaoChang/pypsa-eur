import shutil, json, pytest, time
from pathlib import Path
from services import campus_electrical_service as ce, project_registry, run_actions, equipment_schedule as es
from tests.test_campus_electrical_service import hub, user_and_db
from tests.test_campus_scan_and_grid_code_since_run import _publish
import project_templates.eh_templates as T
OUT=Path("/tmp/claude-0/s/557824004393/scratchpad/rev-b/out")
@pytest.mark.parametrize("tid",["eh_datacenter","eh_datacenter_staged"])
def test_x(hub,tid):
    t=time.time()
    n=T.BUILDERS[tid]()
    n.optimize(solver_name="highs", **({"multi_investment_periods":True} if len(n.investment_periods) else {}))
    d=project_registry.ensure_project_dir(hub)
    n.export_to_netcdf(str(d/"network.nc"))
    print("solved",time.time()-t)
    ce.draft(hub)
    st=ce.run(hub,{})
    print("ran",time.time()-t)
    o=OUT/tid
    shutil.rmtree(o,ignore_errors=True); shutil.copytree(d,o)
    (o/"state.json").write_text(json.dumps(st,default=str,indent=1))
    s=es.for_project(hub); (o/"sched.json").write_text(json.dumps(s,indent=1))
    from services.adequacy.grid_readiness import grid_readiness_for
    (o/"ready.json").write_text(json.dumps(grid_readiness_for(hub),default=str,indent=1))
    for b,f,z in(("psse",ce.psse_bundles,ce.psse_bundle_zip),("pf",ce.powerfactory_bundles,ce.powerfactory_bundle_zip)):
        l=f(hub); (o/f"{b}.json").write_text(json.dumps(l,default=str,indent=1))
