import sys, pathlib, time, json, tempfile, io, openpyxl, logging
if __name__=="__main__":
    B=pathlib.Path('/home/user/pypsa-eur/pypsa-gui/backend'); sys.path[:0]=[str(B),str(B/'project_templates')]
    from tests import qa_support as Q
    import eh_templates as T; logging.disable(logging.INFO)
    from routers import projects as P
    tid='eh_h2_hub'; td=pathlib.Path(tempfile.mkdtemp()); (td/tid).mkdir()
    T.BUILDERS[tid]().export_to_netcdf(str(td/tid/'network.nc')); T.write_sidecars(td/tid,tid); P._PROJECT_TEMPLATES_DIR=td
    c=Q.client(); c.post(f'/api/projects/from_template/{tid}',params={'name':'s'}); c.post('/api/simulation/run')
    def poll(u):
        while True:
            r=c.get(u)
            if r.status_code==200 and r.json()['status']!='running': return r.json()
            time.sleep(.3)
    print('SOLVE',poll('/api/simulation/status')['status']); Q.save_project('s')
    c.post('/api/results/investment_case',json={}); poll('/api/results/investment_case')
    def assetx(when):
        for nm,cls,cat in [('wind_farm','Generator','economics'),('wind_farm','Generator','capacity')]:
            j=c.get(f'/api/results/asset/{cls}/{nm}',params={'category':cat}); x=c.get(f'/api/results/asset/{cls}/{nm}/export.xlsx',params={'category':cat})
            print('##',when,nm,cat,'read',j.status_code,dict((k,v) for k,v in j.headers.items() if 'result' in k.lower()),'export',x.status_code,dict((k,v) for k,v in x.headers.items() if 'result' in k.lower()))
            print('  READ',{k:v for k,v in j.json().get('scalars',{}).items() if not isinstance(v,dict)})
            print('  HEAD',[(h['label'],h.get('value')) for h in j.json().get('headline',[])][:8])
            if x.status_code==200:
                wb=openpyxl.load_workbook(io.BytesIO(x.content)); print('  XLS',[(r[1],r[2]) for r in wb['Summary'].iter_rows(values_only=True)][1:]); print('  KEY',[(r[0],r[1],r[4]) for r in wb['Key results'].iter_rows(values_only=True)][1:9]); print('  ABOUT',[r for r in wb['About'].iter_rows(values_only=True)])
            else: print(x.text[:300])
    assetx('fresh')
    r=c.get('/api/network/generators'); g=[z for z in r.json() if z.get('name')=='wind_farm'][0]; print({k:g[k] for k in ('p_nom','marginal_cost','fom_cost') if k in g})
    for body in ({'marginal_cost':50.0},{'p_nom':300.0}):
        r=c.patch('/api/network/generators/wind_farm',json=body)
        if r.status_code in(404,405): r=c.put('/api/network/generators/wind_farm',json={**g,**body})
        print('EDIT',body,r.status_code,r.text[:200]); 
    print('STATUS',c.get('/api/simulation/status').json())
    assetx('stale')
    x=c.get('/api/results/investment_case/export.xlsx'); print('IC',x.status_code,dict((k,v) for k,v in x.headers.items() if 'result' in k.lower())); wb=openpyxl.load_workbook(io.BytesIO(x.content)); print([r for r in wb['About'].iter_rows(values_only=True)]); print('ic state',c.get('/api/results/investment_case').json().get('report'))
    txt=' '.join(str(v) for ws in wb for r in ws.iter_rows(values_only=True) for v in r if isinstance(v,str)); print('IC mentions stale:', [w for w in('stale','out of date','changed since') if w in txt.lower()])
    for u in ['/api/results/workbook.xlsx','/api/io/export/netcdf','/api/io/export/csv','/api/io/export/matpower','/api/io/export/excel']:
        x=c.get(u); print(u,x.status_code,{k:v for k,v in x.headers.items() if k not in('content-security-policy',)},x.text[:300] if x.status_code!=200 else '')
        if u.endswith('netcdf'):
            f=tempfile.mktemp('.nc'); open(f,'wb').write(x.content); import pypsa; n=pypsa.Network(f); print('nc p_nom wind_farm',n.generators.at['wind_farm','p_nom'],'dispatch max',n.generators_t.p.get('wind_farm') is not None and n.generators_t.p['wind_farm'].max(),'obj',n.objective, [k for k in n.meta if 'stale' in k.lower() or 'fingerprint' in k.lower()])
        if u.endswith('excel'): open('stale.xlsx','wb').write(x.content)
