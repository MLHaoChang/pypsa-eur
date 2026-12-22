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
