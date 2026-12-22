import json,time,os,copy
TID=os.environ.get('TID','eh_h2_hub')
from pathlib import Path
import sys; sys.path.insert(0,'/tmp/claude-0/s/285990941961/scratchpad/rev-study')
from test_study import poll
STAGES=['apply_pack','ens_solve','assemble']
def snap(c,label):
    st=c.get('/api/results/eh_study').json(); r=c.get('/api/results/eh_reference_design'); rep=r.json() if r.status_code==200 else {}
    rv=c.get('/api/results/eh_review'); s=c.get('/api/simulation/status').json()
    k=c.get('/api/results/headline_kpis'); l=c.get('/api/results/lcoh'); 
    f=c.get('/api/projects/pp/flow').json(); fr=next((x for x in f.get('sections',[]) if x['section']=='results'),{})
    print(f"@@ {label:34s} study={st.get('status')} edited={st.get('edited_since_study')} rep.stale={rep.get('stale')} fresh={rep.get('inputs_freshness')} review.stale={rv.json().get('stale') if rv.status_code==200 else rv.status_code} dispatch={s['dispatch']} kpi={k.status_code}/{k.headers.get('x-results-state')} lcoh={l.status_code}/{l.headers.get('x-results-state')} flow={fr.get('freshness_by_kind')} ft={f.get('deferred')}")
def test_it(client, tmp_projects_dir, session_state):
    c=client
    assert c.post(f'/api/projects/from_template/{TID}',params={'name':'pp'}).status_code==200
    meta=c.get('/api/projects/pp/eh_template').json()
    def study():
        r=c.post('/api/results/eh_study',json={'archetype':meta['recommended_archetype'],'stages':STAGES}); assert r.status_code==200,r.text
        st=poll(c,'/api/results/eh_study'); return st
    study(); snap(c,'after study')
    def undo():
        r=c.post('/api/network/undo'); print('undo',r.status_code)
    lk=[x for x in c.get('/api/network/links').json() if x['name']=='electrolyser'][0]
    r=c.put('/api/network/links/electrolyser',json={**lk,'p_nom':lk['p_nom']-10}); print(r.status_code,r.text[:200]); snap(c,'electrolyser p_nom'); 
    study(); snap(c,'re-study')
    name='nh3_delivery' if 'ammonia' in TID else 'h2_offtake'
    ld=[x for x in c.get('/api/network/loads').json() if x['name']==name][0]
    r=c.put(f'/api/network/loads/{name}',json={**ld,'p_set':5.0}); print(r.status_code,r.text[:200]); snap(c,'load static p_set')
    study()
    ts=c.get('/api/network/timeseries/loads/p_set').json(); print('TS',str(ts)[:300])
    study_cfg=c.get('/api/simulation/solver_config').json()
    com=copy.deepcopy(study_cfg['commercial']); 
    com['co2_price'] = None
    cfg={**study_cfg,'commercial':com}
    r=c.put('/api/simulation/solver_config',json=cfg); print('cfg co2',r.status_code,r.text[:200]); snap(c,'commercial co2_price removed')
    study()
    com2=copy.deepcopy(com); com2['import_tariff']['items'][0]['periods'][0]['rate']=0.2
    r=c.put('/api/simulation/solver_config',json={**study_cfg,'commercial':com2}); print('cfg tariff',r.status_code,r.text[:300]); snap(c,'commercial tariff x8')
    study()
    com3=copy.deepcopy(com2); com3['reference_purchases'][0]['price_eur_per_kg' if 'price_eur_per_kg' in com3['reference_purchases'][0] else 'price']=9.9
    r=c.put('/api/simulation/solver_config',json={**study_cfg,'commercial':com3}); print('cfg refp',r.status_code,r.text[:300]); snap(c,'reference purchase')
    study()
    r=c.put('/api/simulation/solver_config',json={**study_cfg,'commercial':com3,'voll':9000}); print('voll',r.status_code); snap(c,'voll')
    study()
    if 'staged' in TID:
        r=c.patch('/api/network/investment_period_weightings',json={'updates':{'2035':{'years':20,'objective':20}}}); print('ipw',r.status_code,r.text[:200]); snap(c,'period weights')
        study(); 
        r=c.put('/api/simulation/solver_config',json={**study_cfg,'commercial':com3,'voll':9000,'discount_rate':0.12}); print('disc',r.status_code); snap(c,'discount rate'); study()
    fin=c.get('/api/simulation/finance'); print('FIN',fin.text[:400])
    b=fin.json().get('finance') or {}
    if b:
        b=copy.deepcopy(b); b['inflation']=0.07
        r=c.put('/api/simulation/finance',json=b,headers={'If-Match':fin.json().get('digest') or fin.headers.get('etag','')}); print('fin',r.status_code,r.text[:300]); snap(c,'finance inflation')
