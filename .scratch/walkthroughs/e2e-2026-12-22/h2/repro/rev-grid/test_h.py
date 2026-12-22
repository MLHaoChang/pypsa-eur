from lib import *
from test_f import put
import json
def test_h(client):
    n=mk(client,'eh_h2_hub'); C=f'/api/campus-electrical/{n}'
    rr=lambda: [(r['verdict'],r['note']) for r in client.get(C+'/grid-readiness').json()['rows'] if r['id'].startswith('ride')]
    client.post(f'/api/projects/{n}'); client.post(C+'/island/study',json={}); print('BEFORE',rr())
    # case 1: still extendable, capped -> truly infeasible
    put(client,'storage_units','bess_new',p_nom_max=1.0); put(client,'storage_units','site_battery',p_nom=1.0); client.post(f'/api/projects/{n}')
    print('STALEPASS',rr(),client.get(C+'/grid-readiness').json()['count']['text'])
    r=client.post(C+'/island/study',json={}).json(); print('RERUN',{k:(v['status'],v.get('condition'),v.get('reason'),v.get('facts')) for k,v in r['variants'].items()},r['cost_of_island_capability']); print('AFTER',rr())
    # case 2: battery size fixed at 0 -> rows skipped
    put(client,'storage_units','bess_new',p_nom_extendable=False,p_nom=0.0); client.post(f'/api/projects/{n}')
    r=client.post(C+'/island/study',json={}).json(); print('SKIPPED',{k:(v['status'],v.get('facts')) for k,v in r['variants'].items()},r['cost_of_island_capability']); print('FALSEPASS',rr())
    print('REPORT',json.dumps([t for t in client.get(C+'/island/report').json()['tables'] if t['group']=='study'])[:2500])
