import json,os,sys
from lib import *
def test_c(client):
    n=mk(client,'eh_h2_hub'); C=f'/api/campus-electrical/{n}'
    rr=lambda: [(r['id'],r['verdict'],r['project_value'],r['note']) for r in client.get(C+'/grid-readiness').json()['rows'] if r['id'].startswith(('ride','reactive','scr'))]
    client.post(f'/api/projects/{n}')
    assert client.post(C+'/island/study',json={}).status_code==200
    print('A',rr())
    print('HEAD',client.get(C+'/grid-readiness').json()['count']['text'])
    # remove ability to island: process load tripled to 130, saved
    show(client.get('/api/network/loads'),300)
    r=client.put('/api/network/storage_units/bess_new',json={'p_nom_extendable':False,'p_nom':0}); show(r,200)
    r=client.put('/api/network/storage_units/site_battery',json={'p_nom':1}); show(r,200)
    show(client.post(f'/api/projects/{n}'),200)
    print('STALE',rr()); 
    r=client.get('/api/results_displayed/island'); print(r.status_code,r.text[:200])
    import main
    print([x.path for x in main.app.routes if getattr(x,'path','').endswith('/island') or 'grid_forming' in getattr(x,'path','')])
    print('report',[ (t['id'],t['rows']) for t in client.get(C+'/island/report').json()['tables'] if t['id'] in('costs',)], [k for k in client.get(C+'/island/report').json()], client.get(C).json()['stale'])
    print('RERUN',client.post(C+'/island/study',json={}).text[:600]); print('AFTER',rr())
