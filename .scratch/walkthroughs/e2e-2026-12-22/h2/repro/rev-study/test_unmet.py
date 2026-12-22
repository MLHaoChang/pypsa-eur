import json,os,sys; sys.path.insert(0,'/tmp/claude-0/s/285990941961/scratchpad/rev-study')
from test_study import poll
TID=os.environ.get('TID','eh_h2_hub')
def test_it(client, tmp_projects_dir, session_state):
    c=client
    assert c.post(f'/api/projects/from_template/{TID}',params={'name':'pp'}).status_code==200
    for l in c.get('/api/network/links').json():
        if 'ammonia' in TID and l['name']=='haber_bosch': b={**l,'p_nom':3.0}
        elif 'electrolyser' in l['name'] and 'ammonia' not in TID: b={**l,'p_nom':10.0 if l['name']== 'electrolyser' else 0.001,'p_nom_extendable':False}
        else: continue
        r=c.put('/api/network/links/'+l['name'],json=b); print('@@put',l['name'],r.status_code,r.text[:200])
    if 'ammonia' in TID:
        for g in c.get('/api/network/generators').json():
            if g['name']=='__buy_nh3': print('@@',c.put('/api/network/generators/__buy_nh3',json={**g,'p_nom':0.001}).status_code)
    from services.validation_service import validate_for_run as V
    from services.pypsa_service import PyPSAService as P
    try:
        for i in V(P.get_network(), P.get_solver_state()['solver_config']): print('@@VAL',i.severity,i.component_class,i.name,i.message[:200],i.code)
    except Exception as e: print('@@VALERR',repr(e))
    if 'ammonia' in TID:
        import numpy as np
        ts=c.get('/api/network/timeseries/loads/p_set',params={'columns':'nh3_delivery'}).json(); print('@@ts',{k:str(v)[:80] for k,v in ts.items()})
    r0=c.get('/api/results/eh_readiness',params={'archetype':'strong_grid'}).json(); print('@@READY',json.dumps(r0)[:900])
    r=c.post('/api/results/eh_study',json={'archetype':'strong_grid','stages':['apply_pack','ens_solve','assemble']}); assert r.status_code==200,r.text
    st=poll(c,'/api/results/eh_study'); rep=c.get('/api/results/eh_reference_design').json(); rv=c.get('/api/results/eh_review'); rv=rv.json() if rv.status_code==200 else {'summary':rv.status_code,'findings':[]}
    print('@@',st['status'],st['error'],{k:rep.get(k) for k in('cost_at_target_eur','achieved_ens_permyriad','achieved_shed_hours','tea')})
    for s in('target','multi_energy'): print('@@',s,rep['sections'][s])
    print('@@slacks',(rep['sections']['sizing']['payload'] or {}).get('product_slacks'),rep['notes'])
    print('@@REVIEW',rv['summary']); [print('@@F',f['id'],f['severity'],f['title'],f['recommendation']) for f in rv['findings']]
    print('@@status',c.get('/api/simulation/status').json())
    print('@@kpi',[(k['id'],k['value'],k['state']) for k in (c.get('/api/results/headline_kpis').json()['cards'] if st['status']=='done' else [])])
    print('@@LL',c.get('/api/results/lost_load').text[:600])
    f=c.get('/api/projects/pp/flow').json()
    for s in f['sections']: print('@@flow',s['section'],s.get('state'),[ (i.get('id') or i.get('code'),i.get('severity'),(i.get('message') or i.get('text') or '')[:150]) for i in (s.get('items') or s.get('issues') or [])][:6])
    if TID=='eh_h2_hub':
        json.dump({'study':c.get('/api/results/eh_study').json(),'review':rv,'report':rep,'status':c.get('/api/simulation/status').json(),'template':c.get('/api/projects/pp/eh_template').json(),'edited':True},open('/tmp/claude-0/s/285990941961/scratchpad/rev-study/unmet.json','w'))
