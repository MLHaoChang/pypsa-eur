from lib import *
from test_e import mount
import json,time
def test_i(client):
    from services import chat_tools as ct
    from harness import edit_card
    for tid in ('eh_h2_hub','eh_ammonia_staged'):
        n,d=mount(client,tid); C=f'/api/campus-electrical/{n}'
        def T(name,**a):
            try: r=ct.DISPATCHERS[name](**a); print('TOOL',tid,name,'->',json.dumps(r,default=str)[:1000]); return r
            except Exception as e: print('TOOL',tid,name,'EXC',type(e).__name__,getattr(e,'status_code',None),str(getattr(e,'detail',e))[:700])
        print('UI',client.post(C+'/island/gfm-settings',json={}).text[:300])
        q(client,lambda: (client.get(C).json().get('run_job') or {}).get('status') not in ('queued','running'),'x',600)
        print('JOB',json.dumps(client.get(C).json().get('run_job'))[:900])
        print('GFM',client.get(C+'/island/gfm-settings').text[:1500])
        print('CARD',client.get(C+'/island/gfm-settings/card').text[:900])
        T('campus_apply_gfm_settings',project_id=n); T('campus_apply_island_cuts',project_id=n)
        T('get_grid_risk_production'); T('get_study_chain'); T('campus_equipment_schedule',project_id=n)
        T('export_results_workbook');T('export_eh_report_docx');T('get_eh_readiness');T('get_process_view');T('get_eh_template');T('suggest_eh_setup');T('explain_verdict');T('get_results')
        # island rows on
        r=client.put('/api/simulation/solver_config',json={'island_constraints':True}); print('CFG',r.status_code,r.text[:200])
        r=client.post('/api/simulation/run'); print('RUN',r.status_code,r.text[:500])
        q(client,lambda: not client.get('/api/simulation/status').json().get('running'),'s',900)
        print('STATUS',client.get('/api/simulation/status').text[:900])
        client.put('/api/simulation/solver_config',json={'island_constraints':False})
