"""Dispatch-solve control: why it_energy is missing, then a plain-line business case that must run; same lines after study only."""
import time,pytest
from tests.test_dc_one_run_feeds_checks import _new,_study,_dispatch_solve,_run_case
from tests.test_business_case_dc_preset_cells import _put,BC_URL,OPTIONS_URL,PRESET_URL
def run_bc(client):
    r=client.post(BC_URL); 
    for _ in range(300):
        o=client.get(BC_URL).json()
        if o.get('status')!='running': return o
        time.sleep(.2)
@pytest.mark.parametrize("mode",["dispatch","study"])
def test_bc(client,session_ctx,mode):
    name=f"bc2 {mode}"; _new(client,"eh_datacenter",name)
    _study(client) if mode=="study" else _dispatch_solve(client,name)
    _run_case(client)
    from services.business_case import linked_outputs as L
    from services.business_case.runner import config_or_422
    cfg=client.get(PRESET_URL,params={'variant':'gpu_cloud'}).json()['business_case']
    for l in cfg['inputs']['lines']:
        if l['name']=='GPU-hours': l['price']=3.0
    ctx=session_ctx(client)
    try:
        s=L.bind(ctx); print('\n@@',mode,'fresh',s.fresh,'dc',s.dc is not None)
        c=config_or_422(cfg)
        for ln in c.inputs.lines:
            if (ln.quantity_source or '').startswith('linked:'):
                o=L.resolve(ln,ctx.network,s,kw_per_gpu=c.kw_per_gpu,lhv_kwh_per_kg=c.lhv_kwh_per_kg); print('@@',ln.name,getattr(o,'status',None),str(o)[:400])
    except Exception as e: print('@@ resolve raised',repr(e)[:300])
    # plain stated lines: no link to the solve at all
    for l in cfg['inputs']['lines']:
        q=str(l.get('quantity_source') or '')
        if q.startswith('linked:'):
            l['quantity_source']='typed'; l['quantity']={'GPU-hours':1.0e7}.get(l['name'],1.0)
    p=_put(client,cfg); print('@@ put',p.status_code,p.text[:400] if p.status_code!=200 else '')
    print('@@ options refusals',client.get(OPTIONS_URL).json().get('refusals'))
    o=run_bc(client); print('@@ RESULT',mode,o.get('status'),o.get('error'),(((o.get('report') or {}).get('kpis') or {}).get('project_npv')))
