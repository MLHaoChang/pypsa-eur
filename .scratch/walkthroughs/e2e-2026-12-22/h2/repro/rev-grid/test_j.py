from lib import *
import json,time,pytest,os
def test_j(client,bound_ctx):
    from services import chat_tools as ct
    for tid in os.environ['TIDS'].split(','):
        n=mk(client,tid)
        def T(tool,k=900,**a):
            with bound_ctx(client):
                try: r=ct.DISPATCHERS[tool](**a); print('TOOL',tid,tool,a,'->',json.dumps(r,default=str)[:k]); return r
                except Exception as e: print('TOOL',tid,tool,a,'EXC',type(e).__name__,getattr(e,'status_code',None),str(getattr(e,'detail',e))[:700])
        T('get_eh_template',name=n,k=300); T('suggest_eh_setup'); T('get_study_chain'); T('get_process_view'); T('get_results',result_kind='lcoh'); T('get_grid_risk_production')
        T('run_simulation')
        q(client,lambda: not client.get('/api/simulation/status').json().get('running'),'s',900)
        s=client.get('/api/simulation/status').json(); print('STATUS',tid,s['status'],s['objective'],s['dispatch'])
        client.post(f'/api/projects/{n}')
        for k in ('lcoh','plausibility','unit_commitment'): T('get_results',result_kind=k)
        for u in ('/api/results/lcoh','/api/results/lcoa','/api/results/product_cost','/api/results/process_view'): 
            r=client.get(u); print('ROUTE',tid,u,r.status_code,r.text[:900])
        T('get_process_view',k=1500); T('get_grid_risk_production',k=2500); T('export_results_workbook'); T('list_result_views',k=1500)
        T('run_eh_study',archetype='strong_grid',stages=['apply_pack','ens_solve','assemble'],budget_solves=5)
        q(client,lambda: client.get('/api/results/eh_study').json().get('status')!='running','s',900)
        print('EH',tid,client.get('/api/results/eh_study').text[:700])
        T('export_eh_report_docx'); T('explain_verdict',project=n,study_id='x'); T('get_co2_limit')
