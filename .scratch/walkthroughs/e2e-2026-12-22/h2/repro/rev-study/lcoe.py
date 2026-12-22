import json
exec(open('probe.py').read().split('for t in')[0])
for t in ['eh_h2_hub','eh_h2_hub_staged','eh_ammonia_staged']:
    n=T.BUILDERS[t](); r=json.load(open(t+'_rep.json'))
    w=n.snapshot_weightings.generators
    L=n.get_switchable_as_dense('Load','p_set'); e=L.mul(w,axis=0)
    elec=n.loads.carrier.eq('AC')
    print(t,'used denom',r['cost_at_target_eur']/r['tea']['lcoe_eur_per_mwh'],'one-week-per-period all loads',e.sum().sum(),'elec only',e.loc[:,elec].sum().sum(), 'report LCOE',r['tea']['lcoe_eur_per_mwh'])
    if len(n.investment_periods):
        y=n.investment_period_weightings; ann=e.groupby(level=0).sum()
        d=ann.mul(y.objective if False else y.years,axis=0)
        import numpy as np
        disc={p:sum(1.07**-(p-2027+k) for k in range(int(y.years[p]))) for p in y.index}
        D=ann.mul(pd.Series(disc),axis=0) if 0 else ann.T.mul([disc[p] for p in ann.index]).T
        c=r['cost_at_target_eur']
        print('  horizon MWh all',d.sum().sum(),'-> undisc LCOE',c/d.sum().sum(),'disc LCOE all',c/D.sum().sum(),'elec disc',c/D.loc[:,elec].sum().sum())
    else: print('  LCOE all loads',r['cost_at_target_eur']/e.sum().sum())
