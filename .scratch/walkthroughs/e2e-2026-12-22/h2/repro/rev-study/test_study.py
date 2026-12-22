import json,time,sys,os
import pytest
OUT='/tmp/claude-0/s/285990941961/scratchpad/rev-study/'
TID=os.environ.get('TID','eh_h2_hub')
def poll(c,u,ok=('running','queued')):
    for _ in range(4000):
        r=c.get(u)
        if r.status_code==200 and r.json().get('status') not in ok: return r.json()
        time.sleep(.1)
def test_it(client, tmp_projects_dir, session_state):
    from tests.test_solver_run_api import _run_and_join
    p=print
    r=client.post(f'/api/projects/from_template/{TID}',params={'name':'pp'}); assert r.status_code==200,r.text
    meta=client.get('/api/projects/pp/eh_template').json()
    t=time.time()
    r=client.post('/api/results/eh_study',json={'archetype':meta['recommended_archetype']}); p(r.status_code,r.text)
    st=poll(client,'/api/results/eh_study'); p('STUDY',st['status'],st.get('error'),time.time()-t)
    rep=client.get('/api/results/eh_reference_design').json()
    json.dump(rep,open(OUT+TID+'_rep.json','w'),indent=1)
    p({k:rep.get(k) for k in ['cost_at_target_eur','period_basis','ens_cap_permyriad','achieved_ens_permyriad','tea','inputs_freshness','stale','edited_since_study']})
    for k,s in rep['sections'].items(): p(k,s['status'],s['note'],json.dumps(s['payload'])[:700])
    rv=client.get('/api/results/eh_review').json(); json.dump(rv,open(OUT+TID+'_rev.json','w'),indent=1)
    p('REVIEW',rv.get('summary'),rv.get('stale')); [p('  F',f['id'],f['severity'],f['title']) for f in rv['findings']]
    p('KPI after study',client.get('/api/results/headline_kpis').status_code, client.get('/api/simulation/status').json())
    _run_and_join(client,session_state)
    p('STATUS',client.get('/api/simulation/status').json())
    k=client.get('/api/results/headline_kpis').json(); json.dump(k,open(OUT+TID+'_kpi.json','w'),indent=1); p(json.dumps(k)[:3000])
    p('LCOH',json.dumps(client.get('/api/results/lcoh').json())[-900:])
    p('COST',client.get('/api/results/cost_breakdown').text[:900])
    p('REVIEW2',client.get('/api/results/eh_review').json().get('stale'), client.get('/api/results/eh_study').json()['edited_since_study'])
