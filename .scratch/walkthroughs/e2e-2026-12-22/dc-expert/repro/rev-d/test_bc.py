"""Business case on the DC hub: study-only run vs the project's own dispatch solve."""
import json, time, pytest
from tests.test_dc_one_run_feeds_checks import _new,_study,_dispatch_solve,_run_case
@pytest.mark.parametrize("mode",["study","dispatch"])
@pytest.mark.parametrize("linked",[False,True])
def test_bc(client,session_ctx,mode,linked):
    name=f"bc {mode} {linked}"; _new(client,"eh_datacenter",name)
    _study(client) if mode=="study" else _dispatch_solve(client,name)
    _run_case(client)
    rep=client.get('/api/results/investment_case').json()['report']
    print(f"\n@@ {mode} linked={linked} IC stale={rep.get('stale')} npv={rep.get('npv_at_wacc')}")
    if mode=="study" and not linked:
        x=client.get('/api/results/workbook.xlsx'); print('@@ wb',x.status_code,x.headers.get('X-Results-Source'))
    r=client.get('/api/results/business_case/preset',params={'variant':'gpu_cloud'}); 
    if r.status_code!=200:
        from tests import test_business_case_dc_preset_cells as T; r=client.get(T.PRESET_URL,params={'variant':'gpu_cloud'})
    cfg=r.json()['business_case']
    if not linked: cfg['inputs']['lines']=[l for l in cfg['inputs']['lines'] if not str(l.get('quantity_source') or '').startswith('linked:')]
    for l in cfg['inputs']['lines']:
        if l['name']=='GPU-hours': l['price']=3.0
    from tests.test_business_case_dc_preset_cells import _put,BC_URL
    p=_put(client,cfg); print('@@ put',p.status_code,p.text[:300] if p.status_code!=200 else [ (l['name'],l.get('quantity_source')) for l in cfg['inputs']['lines']])
    r=client.post(BC_URL); print('@@ post',r.status_code,r.text[:300])
    for _ in range(200):
        o=client.get(BC_URL).json()
        if o.get('status')!='running': break
        time.sleep(.2)
    print('@@ result',{k:o.get(k) for k in ('status','error','error_code','refusal')}, ((o.get('report') or {}).get('kpis') or {}).get('project_npv'), {k:(v.get('status'),v.get('reason')) for k,v in ((o.get('report') or {}).get('outputs') or {}).items()})
