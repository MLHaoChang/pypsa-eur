# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
import json, os, dataclasses, time, copy
import numpy as np, pandas as pd, pypsa, pytest, threading
OUT=os.environ['E8_OUT']
def log(**k):
    with open(OUT,'a') as f: f.write(json.dumps(k,default=str)+'\n')
def net(npk=4, unit=15., scale=1., firm=60., peakload=130., cc=7.3e6):
    n=pypsa.Network(); n.set_snapshots(pd.date_range('2030-01-01',periods=24,freq='h')); n.snapshot_weightings.loc[:,:]=1.
    n.add('Carrier','gas'); n.add('Bus','b',carrier='AC',country='AA')
    l=np.full(24,100.); l[18]=peakload
    n.add('Load','l',bus='b',p_set=pd.Series(l*scale,n.snapshots))
    n.add('Generator','firm',bus='b',carrier='gas',p_nom=firm*scale,marginal_cost=10.,outage_rate_value=.001,outage_rate_basis='EFORd',mttr_hours=4.)
    for i in range(npk):
        n.add('Generator',f'pk{i}',bus='b',carrier='gas',p_nom=0.,p_nom_extendable=True,p_nom_max=unit*scale,capital_cost=cc*(1+i*.005),marginal_cost=250.,outage_rate_value=.05,outage_rate_basis='EFORd',mttr_hours=4.)
    return n
def setup(client,install_network,n,**cfg):
    install_network(n); r=client.put('/api/simulation/solver_config',json={'solver_name':'highs','voll':3000.,**cfg}); assert r.status_code==200,r.text
def poll(client,url):
    t=time.time()
    while time.time()-t<240:
        b=client.get(url).json()
        if b.get('status')!='running': return b
        time.sleep(.05)
def brute(client,session_ctx,n0,field,vals,draws=2000,seed=5):
    """own sweep: solve each value, sample the solved plan, no loop code"""
    from services.solver_service import run_simulation
    from services.adequacy.link_supply import sampled_fleet
    from services.adequacy.mc import mc_adequacy
    from services.pypsa_service import PyPSAService
    import queue
    from services.adequacy.sweep import _solve_once
    cfg=session_ctx(client).solver_state['solver_config']; out=[]
    for v in vals:
        n=n0.copy(); sink={}
        with PyPSAService.solving_context(__import__('services.project_context',fromlist=['x']).ProjectContext(network=n,storage_dir=None)):
            _solve_once(dataclasses.replace(cfg,**{field:v}),n,threading.RLock(),None,sink)
            if sink.get('_status') not in('ok','optimal'): out.append((v,sink.get('_status'),sink.get('_condition'))); continue
            inp=sampled_fleet(n,keep_zero_capacity=True,cfg=cfg)
        m=mc_adequacy(inp,draws=draws,seed=seed,max_draws=draws,stop_event=None)
        out.append((v,round(m['lole_hours'],4),round(sink['adequacy_report']['cost']['total_system_cost_eur']) if sink.get('adequacy_report') else round(n.objective),round(float(n.generators.p_nom_opt.sum()),4)))
    return out
C=os.environ.get('E8_CASE')
@pytest.mark.skipif(C!='c1',reason='')
def test_c1(client,install_network,session_ctx):
    n=net(); setup(client,install_network,n)
    r=client.post('/api/results/coupling_loop',json={'target_lole_h':2.0,'draws':2000,'seed':5}); assert r.status_code==200,r.text
    b=poll(client,'/api/results/coupling_loop')
    log(case='c1',status=b['status'],verdict=b['verdict'][:300],rows=[(x['eps_permyriad'],x['solve_status'],x['condition'],x['cap_mwh'],(x['mc'] or {}).get('lole_hours')) for x in b['iterations']])
    log(case='c1',brute=brute(client,session_ctx,n,'ens_cap_permyriad',[100.,80.,60.,50.,45.,42.,30.,25.]))
@pytest.mark.skipif(C!='c2',reason='')
@pytest.mark.parametrize('scale',[1.,.001])
def test_c2(client,install_network,session_ctx,scale):
    n=net(npk=6,scale=scale); setup(client,install_network,n)
    r=client.post('/api/results/coupling_loop',json={'target_lole_h':2.0,'draws':2000,'seed':5}); assert r.status_code==200,r.text
    b=poll(client,'/api/results/coupling_loop')
    log(case='c2',scale=scale,status=b['status'],eps=b.get('eps_star'),verdict=b['verdict'][:300],rows=[(x['eps_permyriad'],x['solve_status'],x['cap_mwh'],(x['mc'] or {}).get('lole_hours'),x['cost_eur']) for x in b['iterations']])
    log(case='c2',scale=scale,brute=brute(client,session_ctx,n,'ens_cap_permyriad',[100.,70.,50.,40.,25.]))
@pytest.mark.skipif(C!='m1',reason='')
@pytest.mark.parametrize('target',[10.,0.5])
def test_m1(client,install_network,session_ctx,target):
    n=net(npk=6,firm=60.)
    for k in ('firm2','firm3'):
        n.add('Generator',k,bus='b',carrier='gas',p_nom=60.,marginal_cost=12.,outage_rate_value=.05,outage_rate_basis='EFORd',mttr_hours=4.)
    setup(client,install_network,n)
    r=client.post('/api/results/margin_loop',json={'target_lole_h':target,'draws':2000,'seed':5}); assert r.status_code==200,r.text
    b=poll(client,'/api/results/margin_loop')
    log(case='m1',target=target,status=b['status'],m0=b.get('margin0'),tight=b.get('margin_tight'),lever=b.get('lever_star'),verdict=b['verdict'],final=b['final'] and b['final']['cost_eur'],rows=[(x['lever_value'],x['solve_status'],(x['mc'] or {}).get('lole_hours'),x['cost_eur'],((x['mc'] or {}).get('goal') or {}).get('verdict')) for x in b['iterations']])
    log(case='m1',target=target,brute=brute(client,session_ctx,n,'reserve_margin',[0.,.2,.35,.4,.45,.5,.55,.6,.65,.7,.8]))
@pytest.mark.skipif(C!='m2',reason='')
@pytest.mark.parametrize('target,ms,seed',[(0.05,8,5),(0.05,8,6),(0.05,3,5),(0.0008,8,5)])
def test_m2(client,install_network,session_ctx,target,ms,seed):
    n=net(npk=6,firm=60.)
    for k in ('firm2','firm3'):
        n.add('Generator',k,bus='b',carrier='gas',p_nom=60.,marginal_cost=12.,outage_rate_value=.05,outage_rate_basis='EFORd',mttr_hours=4.)
    setup(client,install_network,n)
    r=client.post('/api/results/margin_loop',json={'target_lole_h':target,'draws':2000,'seed':seed,'max_solves':ms}); log(case='m2',code=r.status_code,t=r.text[:200])
    b=poll(client,'/api/results/margin_loop')
    log(case='m2',target=target,ms=ms,seed=seed,status=b['status'],ceiling=b.get('margin_ceiling'),lever=b.get('lever_star'),verdict=b['verdict'][:200],rows=[(round(x['lever_value'],4),x['solve_status'],(x['mc'] or {}).get('lole_hours'),x['cost_eur'],((x['mc'] or {}).get('goal') or {}).get('verdict')) for x in b['iterations']])
def bignet(uc=False):
    n=net(npk=6)
    if uc:
        for g in n.generators.index:
            if not n.generators.at[g,'p_nom_extendable']: n.generators.at[g,'committable']=True
    return n
@pytest.mark.skipif(C!='t1',reason='')
@pytest.mark.parametrize('uc',[False,True])
def test_t1(client,install_network,session_ctx,uc):
    from services.solver_service import run_simulation
    import queue
    n=bignet(uc); setup(client,install_network,n)
    from services.pypsa_service import PyPSAService
    ctx=session_ctx(client); cfg=ctx.solver_state['solver_config']; net_=ctx.network
    st=run_simulation(cfg,net_,threading.RLock(),threading.Event(),queue.SimpleQueue(),state_update=lambda **k:None)
    log(case='t1',uc=uc,base=st,cap=float(net_.generators.p_nom_opt.sum()))
    opts={'time_limit':1e-6,'presolve':'off'}
    ctx.solver_state['solver_config']=dataclasses.replace(cfg,solver_options=opts,**({'mip_time_limit_s':1e-6} if uc else {}))
    for study,url,body in (('coupling','/api/results/coupling_loop',{'target_lole_h':5.0,'draws':2000,'seed':5,'max_solves':3}),('margin','/api/results/margin_loop',{'target_lole_h':5.0,'draws':2000,'seed':5,'max_solves':3}),('frontier','/api/results/frontier',{'targets_permyriad':[100.,50.]})):
        r=client.post(url,json=body)
        if r.status_code!=200: log(case='t1',study=study,code=r.status_code,t=r.text[:300]); continue
        b=poll(client,url)
        log(case='t1',uc=uc,study=study,status=b['status'],verdict=(b.get('verdict') or '')[:160],rows=[{k:x.get(k) for k in('eps_permyriad','lever_value','solve_status','condition','cost_eur','status','target_permyriad')}|{'lole':(x.get('mc') or {}).get('lole_hours'),'pt':(x.get('point') or {}).get('total_system_cost_eur')} for x in b.get('iterations') or b.get('points') or []],err=b.get('error'))
@pytest.mark.skipif(C!='f1',reason='')
def test_f1(client,install_network,session_ctx):
    n=net(npk=6); n.carriers['co2_emissions']=0.0; n.add('Carrier','clean',co2_emissions=0.); n.carriers.at['gas','co2_emissions']=.2
    n.add('Generator','green',bus='b',carrier='clean',p_nom=0,p_nom_extendable=True,p_nom_max=80.,capital_cost=9e6,marginal_cost=5.,outage_rate_value=.1,outage_rate_basis='EFORd',mttr_hours=4.)
    setup(client,install_network,n)
    from services.adequacy.front import run_front_study
    ctx=session_ctx(client); cfg=ctx.solver_state['solver_config']
    out=run_front_study(ctx.network,threading.RLock(),cfg,levels=[.05,.2],lever='reserve_margin',co2_caps_t=[None,120000.,60000.],mc_draws=2000,seed=5)
    for p in out['points']: log(case='f1',lv=p['level'],cap=p['co2_cap_t_per_yr'],st=p['status'],tot=p['point'] and p['point']['total_eur_per_yr'],co2=p['point'] and p['point']['co2_t_per_yr'],mc=p['mc'] and (p['mc']['lole_hours'],p['mc']['eue_mwh']),front=p.get('on_front'),dom=p.get('dominated_by'),caps=p['point'] and {k:round(v,2) for k,v in p['point']['capacities'].items()})
    log(case='f1',ref=out['reference_co2_t_per_yr'],deg=out['degenerate']['text'],basis=out['reliability_basis'])
    # scratch: fixed fleet at each point, plain pypsa merit dispatch, own cost
    for p in out['points']:
        if not p['point']: continue
        caps={k.split(':')[1]:v for k,v in p['point']['capacities'].items()}; caps['firm']=60.
        mcst=n.generators.marginal_cost; ef={g:.2 if n.generators.carrier[g]=='gas' else 0. for g in caps}
        op=em=0
        for l in n.loads_t.p_set['l']:
            r=l
            for g in sorted(caps,key=lambda g:mcst[g]):
                x=min(r,caps[g]); r-=x; op+=x*mcst[g]; em+=x*ef[g]
        cx=sum(n.generators.capital_cost[g]*caps[g] for g in caps if g!='firm')
        log(case='f1hand',lv=p['level'],cap=p['co2_cap_t_per_yr'],tot=round(op*365+cx),co2=round(em*365,1))
@pytest.mark.skipif(C!='t2',reason='')
@pytest.mark.parametrize('lim',[None,1e-6])
def test_t2(client,install_network,session_ctx,lim):
    install_network(net(npk=6))
    r=client.put('/api/simulation/solver_config',json={'solver_name':'highs','voll':3000.,**({'solver_options':{'time_limit':lim}} if lim else {})})
    log(case='t2',put=r.status_code,opts=r.json().get('solver_options'))
    client.post('/api/results/frontier',json={'targets_permyriad':[100.,50.]}); b=poll(client,'/api/results/frontier')
    log(case='t2',lim=lim,status=b['status'],pts=b['points'],knee=b.get('knee'),warn=b.get('warning'),err=b.get('error'))
