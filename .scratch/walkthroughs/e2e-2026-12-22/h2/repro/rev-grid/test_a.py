import sys,json,time,os,shutil
sys.path[:0]=['/home/user/pypsa-eur/pypsa-gui/backend','/tmp/claude-0/s/285990941961/scratchpad/rev-grid']
from lib import *
import pytest
@pytest.mark.parametrize('tid',['eh_h2_hub','eh_h2_hub_staged','eh_ammonia_staged'])
def test_a(client,tid):
    n=mk(client,tid)
    C=f'/api/campus-electrical/{n}'
    def gets(tag):
        print('#####',tag)
        for p in ['','/grid-readiness','/grid-code-setting','/grid-codes','/island','/island/report','/island/cuts','/island/gfm-settings','/island/control-strategy','/island/control-strategy/card','/island/gfm-settings/card','/control-settings','/psse','/powerfactory','/judgment','/dc-load','/dc-cooling-plant','/contingency-list','/background-harmonics','/equipment-schedule','/owner-assets']:
            r=show(client.get(C+p),1200)
            open(f'/tmp/claude-0/s/285990941961/scratchpad/rev-grid/out_{tid}_{tag}{p.replace("/","_")}.json','w').write(r.text)
        show(client.get(f'/api/grid-compliance/{n}'),1200)
        for p in ['config','status','snapshots','ledger','capacity','connection','readback','bundles/0']:
            show(client.get(f'/api/gridspine/{n}/{p}'),400)
        for p in ['grid_risk','island','grid_forming']:
            show(client.get(f'/api/results/{p}'),700)
    gets('new')
    show(client.post(C+'/draft',json={}))
    show(client.post(C+'/island/study',json={}))
    show(client.post(C+'/island/preset',json={'preset':'gfm_droop'}))
