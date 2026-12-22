"""usage: drive.py TID -> creates, solves, exports into out/TID"""
import logging
if __name__=="__main__":
    import sys, pathlib, time, json, traceback
    B=pathlib.Path('/home/user/pypsa-eur/pypsa-gui/backend'); sys.path.insert(0,str(B)); sys.path.insert(0,str(B/'project_templates'))
    from tests import qa_support as Q
    import eh_templates as T; logging.disable(logging.INFO)
    from routers import projects as P
    import tempfile, os
    tid=sys.argv[1]; HERE=pathlib.Path(__file__).parent; out=HERE/'out'/tid; out.mkdir(parents=True,exist_ok=True)
    td=pathlib.Path(tempfile.mkdtemp()); (td/tid).mkdir()
    T.BUILDERS[tid]().export_to_netcdf(str(td/tid/'network.nc')); T.write_sidecars(td/tid,tid)
    P._PROJECT_TEMPLATES_DIR=td
    c=Q.client(); name='p_'+tid
    def save(fn,r):
        print(fn, r.status_code, len(r.content), r.headers.get('content-type')); (out/fn).write_bytes(r.content if r.status_code==200 else r.content)
        return r
    def poll(url,t=3000):
        t0=time.time()
        while time.time()-t0<t:
            r=c.get(url)
            if r.status_code==200 and r.json().get('status') not in('running',): return r.json()
            if r.status_code not in (200,204): print(r.status_code,r.text[:300])
            time.sleep(.5)
    r=c.post(f'/api/projects/from_template/{tid}',params={'name':name}); print('create',r.status_code,r.text[:200])
    r=c.post('/api/simulation/run'); print('run',r.status_code,r.text[:300])
    t0=time.time(); s=poll('/api/simulation/status'); print('solve',round(time.time()-t0),json.dumps(s)[:600])
    Q.save_project(name)
    save('solved.nc',c.get('/api/io/export/netcdf')); save('csv.zip',c.get('/api/io/export/csv')); save('network.xlsx',c.get('/api/io/export/excel')); save('network.m',c.get('/api/io/export/matpower'))
    r=c.post('/api/results/investment_case',json={}); print('ic',r.status_code,r.text[:400])
    if r.status_code in(200,202):
        s=poll('/api/results/investment_case'); print('ic done',str(s)[:300]); save('ic.json',c.get('/api/results/investment_case/report',params={'detail':'full'})); save('ic.xlsx',c.get('/api/results/investment_case/export.xlsx'))
    save('workbook.xlsx',c.get('/api/results/workbook.xlsx',params={'all':True}))
    (out/'assets').mkdir(exist_ok=True)
    A=c.get('/api/results/asset/assets'); print(A.status_code,A.text[:200])
    json.dump(A.json(),open(out/'assets.json','w'))
    from services.asset_results.registry import CATEGORY_IDS
    import urllib.parse as U
    for a in A.json()['assets']:
        k=a.get('component_class') or a.get('class') or a.get('component'); nm=a['name']
        for cat in CATEGORY_IDS:
            u=f"/api/results/asset/{k}/{U.quote(nm,safe='')}"
            x=c.get(u+'/export.xlsx',params={'category':cat}); j=c.get(u,params={'category':cat})
            f=f'{k}__{nm}__{cat}'.replace('/','_').replace(' ','_')
            (out/'assets'/(f+'.xlsx')).write_bytes(x.content); (out/'assets'/(f+'.json')).write_bytes(j.content)
            if x.status_code!=200 or j.status_code!=200: print('ASSET',k,nm,cat,x.status_code,j.status_code,x.text[:200] if x.status_code!=200 else '')
    for p in ['summary','overview','statistics','kpis','capacity','energy_balance','costs','capacities']:
        r=c.get('/api/results/'+p); 
        if r.status_code==200: save(f'api_{p}.json',r)
    if '--study' in sys.argv:
        meta=c.get(f'/api/projects/{name}/eh_template').json()
        body={'archetype':meta['recommended_archetype'],'stages':["apply_pack","ens_solve","fmea_top","assemble"],'budget_solves':12}
        if meta.get('pack_overrides'): body['pack_overrides']=meta['pack_overrides']
        if meta.get('dtc_attribution'): body['dtc_attribution']=meta['dtc_attribution']
        r=c.post('/api/results/eh_study',json=body); print('study',r.status_code,r.text[:300]); s=poll('/api/results/eh_study'); print('study done',s and s.get('status'),s and s.get('error')); 
        save('eh_reference_design.json',c.get('/api/results/eh_reference_design')); Q.save_project(name)
        save('workbook_study.xlsx',c.get('/api/results/workbook.xlsx',params={'all':True}))
    r=c.get(f'/api/projects/{name}/report-variants'); print('variants',r.status_code,r.text[:1500])
    for v in [None]+[x if isinstance(x,str) else (x.get('id') or x.get('variant')) for x in (r.json() if isinstance(r.json(),list) else r.json().get('variants',[]))]:
        body={'template_kind':'evidence'} if False else {}
        if v: body['variant']=v
        q=c.post(f'/api/projects/{name}/reports',json=body); print('report',v,q.status_code,q.text[:300])
        if q.status_code in(200,201):
            d=q.json(); (out/f'report_{v}.json').write_text(json.dumps(d)); rid=d.get('report_id') or d.get('id') or d.get('report',{}).get('report_id')
            e=c.post(f'/api/projects/{name}/reports/{rid}/export',json={'format':'docx'}); print('export',e.status_code,e.text[:400])
            if e.status_code==200:
                fid=e.json().get('file_id') or e.json().get('upload_id'); save(f'report_{v}.docx',c.get(f'/api/projects/{name}/uploads/{fid}/blob'))
    r=c.get(f'/api/projects/{name}/studies/'); print('studies',r.status_code,r.text[:300])
    # stale: edit an input after the solve and export again
    x=c.get('/api/network/generators').json(); 
    json.dump(x,open(out/'gens.json','w'))
