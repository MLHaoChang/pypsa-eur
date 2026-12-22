"""1) IC xlsx exported from a stale report says nothing.  2) business case after a study-only investment case."""
import io
from test_e2e import *
from test_e2e import _run_case,_solve,_create
for k in ('test_reports',): del globals()[k]
def test_stale_export(client,site,bound_ctx):
    name=make(client,"eh_datacenter","ps"); _solve(client); _run_case(client)
    b=client.get('/api/simulation/finance').json(); fin=b['finance']; fin['wacc_nominal']=0.12
    tag=b.get('digest') or b.get('finance_digest'); print({k:v for k,v in b.items() if k!='finance'})
    r=client.put('/api/simulation/finance',json={'finance':fin},headers={'If-Match':tag}); assert r.status_code==200,r.text
    st=client.get('/api/results/investment_case').json()['report']; print('\nscreen:',{k:st.get(k) for k in ('stale','changed','reason')})
    x=client.get('/api/results/investment_case/export.xlsx'); wb=load_workbook(io.BytesIO(x.content))
    cells=[str(c) for ws in wb for row in ws.iter_rows(values_only=True) for c in row if c is not None]
    print('export:',x.status_code,'| cells naming staleness:',[t for t in cells if any(s in t.lower() for s in ('stale','out of date','earlier run','changed since'))])
    s={r[0]:r[1] for r in wb['Summary'].iter_rows(values_only=True) if r[0]}; print('Summary NPV',s.get('npv_at_wacc'),'About generated',[r[1] for r in wb['About'].iter_rows(values_only=True) if r[0]=='Generated at'])
    w=client.get('/api/results/workbook.xlsx',params={'all':True,'stored':True}); wb=load_workbook(io.BytesIO(w.content))
    print('results workbook About (same report):',[r[1] for r in wb['About'].iter_rows(values_only=True) if r[0]=='Investment case'])
