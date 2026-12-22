import json,time,os,shutil,sys
from lib import *
import pytest
O='/tmp/claude-0/s/285990941961/scratchpad/rev-grid/'
TID=os.environ.get('TID','eh_h2_hub').split(',')
@pytest.mark.parametrize('tid',TID)
def test_b(client,tid):
    from services import project_registry
    n=mk(client,tid)
    C=f'/api/campus-electrical/{n}'
    assert show(client.post('/api/simulation/run'),300).status_code==200
    q(client,lambda: client.get('/api/simulation/status').json().get('status') not in('running','queued','starting'),'s',900)
    show(client.get('/api/simulation/status'),600)
    show(client.post(f'/api/projects/{n}'),300)
    from db.session import SessionLocal
    from db.models import Project
    from services import campus_electrical_service as ce
    with SessionLocal() as db:
        p=db.query(Project).filter_by(name=n).one(); d=project_registry.project_dir(p)
    print('DIR',d)
    show(client.post(C+'/draft',json={}),300)
    st=client.get(C).json(); print(st.get('campus_yaml','')and st['campus_yaml'][:200],'SKIPPED',st['skipped'])
    assert show(client.post(C+'/run',json={}),300).status_code==202
    def done():
        j=client.get(C).json().get('run_job') or {}
        return j if j.get('status') not in('queued','running') else None
    t=time.time(); j=q(client,done,'c',1500); print('CAMPUS',time.time()-t,json.dumps(j)[:3000])
    for p in ['','/grid-readiness','/island','/island/report','/island/cuts','/island/gfm-settings','/island/control-strategy','/island/control-strategy/card','/control-settings','/psse','/powerfactory','/judgment','/equipment-schedule','/owner-assets']:
        r=show(client.get(C+p),600)
        open(O+f'out_{tid}_solved{p.replace("/","_")}.json','w').write(r.text)
    shutil.rmtree(O+'proj_'+tid,ignore_errors=True); shutil.copytree(d,O+'proj_'+tid)
