import json,os,sys,shutil,pathlib
from lib import *
O='/tmp/claude-0/s/285990941961/scratchpad/rev-grid/'
def mount(client,tid,name=None):
    "a project whose dir is the solved+campus-run copy"
    from services import project_registry
    from db.session import SessionLocal
    from db.models import Project
    n=mk(client,tid)
    with SessionLocal() as db:
        d=project_registry.project_dir(db.query(Project).filter_by(name=n).one())
    for f in os.listdir(O+'proj_'+tid):
        s=O+'proj_'+tid+'/'+f; t=str(d)+'/'+f
        shutil.rmtree(t,ignore_errors=True) if os.path.isdir(s) else None
        shutil.copytree(s,t) if os.path.isdir(s) else shutil.copy2(s,t)
    r=client.post(f'/api/projects/{n}/activate'); print('activate',r.status_code)
    r=client.get(f'/api/projects/{n}'); print('load',r.status_code,r.text[:100])
    return n,pathlib.Path(d)
def test_e(client):
    from services import control_strategy as cst, chat_tools as ct
    import pandas as pd
    for tid in ['eh_h2_hub','eh_ammonia_staged']:
        n,d=mount(client,tid); C=f'/api/campus-electrical/{n}'
        p=client.get(C+'/island/control-strategy').json(); print('ASIS',tid,p['state'],p['reason'])
        f=d/'campus_electrical/run/campus_strength.csv'; t=pd.read_csv(f)
        t['sk_worst_mva']=t['sk_worst_mva'].fillna(t['sk_intact_mva']); t.to_csv(f,index=False)
        p=client.get(C+'/island/control-strategy').json(); print('INTACT',tid,p['state'],p['reason'],[(r['unit'],r['escr_worst'],r['band'],r['mode'],r['q_mode']) for r in p['rows']],p['ledger'])
        r=client.get(C+'/island/control-strategy/card'); print('CARD',r.status_code,r.text[:1500])
        if r.status_code==200:
            a=client.post(C+'/island/control-strategy/apply',json={'digest':r.json()['digest']}); print('APPLY',a.status_code,a.text[:1200])
            print('POST',client.get(C).json()['stale'],client.get(C+'/island/control-strategy').json()['state'])
            print('GR',[(x['id'],x['verdict'],x['note'][:200]) for x in client.get(C+'/grid-readiness').json()['rows'] if x['id'] in('reactive_range','frequency_support','scr','planning_criteria')])
