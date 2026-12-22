import json,shutil,pytest,pypsa,csv
from pathlib import Path
from db.models import Project
S=Path("/tmp/claude-0/s/557824004393/scratchpad/rev-b/out2/staged")
def test_stale(client):
    from services import campus_electrical_service as ce, project_registry, equipment_schedule as es
    from services.adequacy.grid_readiness import grid_readiness_for
    from db.session import get_db
    from main import app
    r=client.post("/api/projects/from_template/eh_datacenter_staged",params={"name":"R3"}); assert r.status_code<300
    db=next(app.dependency_overrides.get(get_db,get_db)()); row=db.query(Project).filter_by(name="R3").one()
    d=project_registry.project_dir(row)
    n=pypsa.Network(str(d/"network.nc")); n.optimize(solver_name="highs",multi_investment_periods=True); n.export_to_netcdf(str(d/"network.nc"))
    ce.draft(row); ce.run(row,{})
    def show(tag):
        g=grid_readiness_for(row); q={x["id"]:x for x in g["rows"]}
        print("##",tag,"| run stale",ce.get_state(row).get("stale"),"| schedule stale",es.for_project(row)["stale"],"| after_run",g["count"]["after_run"]["state"])
        for i in("voltage_stability_pv","campus_scr","planning_criteria"):
            x=q[i]; print("  ",i,{k:v for k,v in x.items() if k in("verdict","state","result","level","stale","basis","run_note")},"mentions stale:",[w for w in("stale","since","out of date","earlier","changed","run again") if w in x["note"]],x["note"][:90])
        r=client.get("/api/projects/R3/equipment-schedule.xlsx"); print("   xlsx",r.status_code,{k:v for k,v in r.headers.items() if "stale" in k.lower()})
    g=grid_readiness_for(row); print("KEYS",list(g["rows"][0]))
    show("fresh")
    n=pypsa.Network(str(d/"network.nc")); print("bus cols",[c for c in n.buses.columns if "sk" in c.lower()],n.buses.filter(like="sk").to_dict())
    c=[c for c in n.buses.columns if "sk_mva" in c]
    if c: n.buses.loc[n.buses[c[0]].fillna(0)>0,c[0]]=60.0
    n.loads_t.p_set*=1.6
    n.export_to_netcdf(str(d/"network.nc")); pass
    show("network edited: Sk 60 MVA, loads x1.6"); print("   before_run",grid_readiness_for(row)["count"])
    ce.run(row,{}); show("study run again on that network")
    import yaml
    f=next(p for p in (d/"campus_electrical").iterdir() if p.suffix in(".yaml",".yml")); y=yaml.safe_load(f.read_text())
    print("## campus file Sk with network eh_sk_mva=60:",y["campus"]["pcc"]["sk_max_mva"]["value"], "| scr row:",[x["project_value"] for x in grid_readiness_for(row)["rows"] if x["id"]=="scr"], "| state words:",[w for w in("60","differs","drift") if w in json.dumps(ce.get_state(row).get("warnings",""))])
    for k in("sk_max_mva","sk_min_mva"): y["campus"]["pcc"][k]["value"]=60.0
    f.write_text(yaml.safe_dump(y,sort_keys=False)); show("campus file Sk 250 -> 60, not rerun")
    ce.run(row,{}); show("rerun with Sk 60")

def test_code(client):
    from services import campus_electrical_service as ce, project_registry, equipment_schedule as es
    from db.session import get_db
    from main import app
    client.post("/api/projects/from_template/eh_datacenter",params={"name":"R4"},json={"dc_load":{"it_mw":36.0}})
    db=next(app.dependency_overrides.get(get_db,get_db)()); row=db.query(Project).filter_by(name="R4").one()
    d=project_registry.project_dir(row)
    n=pypsa.Network(str(d/"network.nc")); n.optimize(solver_name="highs"); n.export_to_netcdf(str(d/"network.nc"))
    ce.draft(row); ce.run(row,{})
    comp=lambda:[(x["item"] if "item" in x else x.get("element"),{k:v for k,v in x.items() if "comp" in str(x).lower() and k in("rating","basis","qty","kind","required")}) for x in es.for_project(row)["rows"]]
    ids=[p["id"] for p in client.get("/api/campus-electrical/R4/grid-codes").json().get("profiles",[])]; print("codes",ids)
    base=es.for_project(row); print("ROW0",json.dumps([x for x in base["rows"] if "eactive" in json.dumps(x) or "ompens" in json.dumps(x)])[:900])
    r=client.put("/api/campus-electrical/R4/grid-code-setting",json={"profile":"sagc_assumed"}); print("PUT",r.status_code,r.text[:200])
    st=ce.get_state(row); a=es.for_project(row)
    print("## code changed: state.stale",st.get("stale"),"grid_code keys",{k:v for k,v in st.items() if "grid_code" in k and not isinstance(v,(list,))}.__str__()[:300])
    print("## schedule stale",a["stale"],"same rows",a["rows"]==base["rows"],"mentions code change:", "sagc" in json.dumps(a).lower() or "grid code changed" in json.dumps(a).lower())
    ce.run(row,{"profile":"sagc_assumed"}); b=es.for_project(row); print("ROW1",json.dumps([x for x in b["rows"] if "eactive" in json.dumps(x) or "ompens" in json.dumps(x)])[:900]); print("## rows equal after rerun",b["rows"]==base["rows"])
