import io, json, pathlib, pytest
OUT=pathlib.Path(__file__).parent
from tests.test_ic_sensitivity_e2e import _run_case, _solve
from tests.test_project_flow import _create, site
from openpyxl import load_workbook
def make(client,tid,name):
    name=_create(client,tid,name)
    a=client.get(f"/api/projects/{name}/site-anchor").json()
    r=client.put(f"/api/projects/{name}/site-anchor",json={"anchor":{"lat":53.55,"lng":9.99,"source":"manual","confirmed":True},"expected_revision":a["revision"]}); assert r.status_code==200,r.text
    assert client.get(f"/api/projects/{name}").status_code==200
    return name
@pytest.mark.parametrize("tid",["eh_datacenter","eh_datacenter_staged"])
def test_reports(client,site,tid,bound_ctx):
    name=make(client,tid,"p_"+tid); _solve(client); 
    from services.reports import network_chapters as NC
    from routers import reports as RR, results as R
    ctx_dir=None
    with bound_ctx(client): src=NC.read_sources(None)
    pl=NC.payloads(src)
    print('\n####',tid); print(json.dumps(pl,default=str)[:3500])
    print('capacity tab has', len(client.get('/api/results/statistics').json()),'statistics rows; keys', list(client.get('/api/results/statistics').json()[0])[:8])
    rep=_run_case(client)
    (OUT/f'{tid}.case.json').write_text(json.dumps(rep))
    x=client.get('/api/results/investment_case/export.xlsx'); (OUT/f'{tid}.case.xlsx').write_bytes(x.content)
    w=client.get('/api/results/workbook.xlsx',params={'all':True}); print('wb',w.status_code); (OUT/f'{tid}.wb.xlsx').write_bytes(w.content)
    # stale
    f=client.get('/api/simulation/finance'); fin=f.json()['finance']; fin['wacc_nominal']=0.12
    r=client.put('/api/simulation/finance',json={'finance':fin},headers={'If-Match':f.headers.get('etag','') or f.json().get('etag','')}); print('put',r.status_code,r.text[:200])
    st=client.get('/api/results/investment_case').json()['report']; print('stale status',{k:st.get(k) for k in ('stale','changed','reason')})
    x=client.get('/api/results/investment_case/export.xlsx'); print('export',x.status_code,{k:v for k,v in x.headers.items() if 'disp' in k or k.startswith('x-')})
    wb=load_workbook(io.BytesIO(x.content)); txt=[str(c) for ws in wb for row in ws.iter_rows(values_only=True) for c in row if c is not None]
    print('about head',[r for r in wb['About'].iter_rows(values_only=True)][:12]); print('mentions of stale/out of date/earlier run:',[t for t in txt if any(s in t.lower() for s in ('stale','out of date','earlier run','changed since'))])
