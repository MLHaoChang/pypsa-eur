from common import *
import pickle
for t in ('eh_datacenter','eh_datacenter_staged'):
    n,cfg=solve(t)
    n.export_to_netcdf(f'{t}.nc')
    print(n.generators.p_nom_opt.to_dict(), n.storage_units.p_nom_opt.to_dict())
    from services.results.cost_breakdown import compute_cost_breakdown as cb
    c=cb(n,cfg); 
    print({k:c[k] for k in ('capex','capex_expansion','capex_lifetime','capex_expansion_lifetime','opex','fom','total','storage_capex_expansion')})
    print([(p['period'],p['capex'],p['opex']) for p in c['by_period']])
    ac=S.asset_costs()
    tot=0
    for k,nom in (('generators','p_nom'),('storage_units','p_nom')):
        d=getattr(n,k)
        for a,e in ac[k].items():
            if d.at[a,nom+'_extendable']: 
                x=(e.get('fixed_cost') or 0)*max(0,d.at[a,nom+'_opt']-d.at[a,nom]); tot+=x; print(a,round(x), {q:e[q] for q in e})
    print('table sum per-year',tot)
    f=R._fmeca_payload(); print({k:v for k,v in f.items() if k not in('rows','rbd_rows')})
    for r in f['rows'][:8]: print(r['name'],r['spof'],r['occurrence_per_year'],r['criticality_eur_per_year'])
    co=R.get_copt(); print(co['metrics'],co['activity']); 
    for r in co['per_mode'][:4]: print(r)
