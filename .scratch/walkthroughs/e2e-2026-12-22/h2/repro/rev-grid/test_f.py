import json,os
from lib import *
from test_e import mount
def put(client,cls,name,**kw):
    row=[r for r in client.get(f'/api/network/{cls}').json() if r['name']==name][0]
    row={**row,**kw}; r=client.put(f'/api/network/{cls}/{name}',json=row); print('PUT',cls,name,r.status_code,r.text[:160] if r.status_code!=200 else '')
def test_f(client):
    n=mk(client,'eh_h2_hub'); C=f'/api/campus-electrical/{n}'
    rr=lambda: [(r['id'],r['verdict'],r['project_value'],r['note']) for r in client.get(C+'/grid-readiness').json()['rows'] if r['id'].startswith('ride')]
    client.post(f'/api/projects/{n}')
    assert client.post(C+'/island/study',json={}).status_code==200
    print('BEFORE',rr())
    put(client,'storage_units','bess_new',p_nom_extendable=False,p_nom=0.0)
    put(client,'storage_units','site_battery',p_nom=1.0)
    print('SAVE',client.post(f'/api/projects/{n}').status_code)
    print('STALE',rr(), client.get(C+'/grid-readiness').json()['count']['text']['headline']); 
    print('CAMPUSSTALE',client.get(C).json()['stale'],client.get(C).json().get('results') is None, client.get(C+'/island').json()['study']['variants']['seamless']['status'])
    r=client.post(C+'/island/study',json={}); print('RERUN',r.status_code,r.text[:500]); print('AFTER',rr())
    from routers import results_displayed as rd
def test_g(client):
    import json
    n,d=mount(client,'eh_h2_hub'); C=f'/api/campus-electrical/{n}'
    print('SOLVED',[(r['id'],r['verdict'],r['project_value'],r['note'],r['source'][-420:]) for r in client.get(C+'/grid-readiness').json()['rows'] if r['id']=='reactive_range'])
