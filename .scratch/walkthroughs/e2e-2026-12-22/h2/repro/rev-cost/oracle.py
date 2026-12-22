from solve import *
import pandas as pd, numpy as np
from services.results.lcoh import compute_lcoh
from services.results.lcoa import compute_lcoa
def crf(r,L): return r/(1-(1+r)**-L)
def oracle(n):
    l=n.links; mp=n.buses_t.marginal_price
    multi=len(n.investment_periods)>0
    per=list(n.investment_periods) if multi else [None]
    ow=n.snapshot_weightings.objective; gw=n.snapshot_weightings.generators
    y=n.investment_period_weightings.years if multi else {None:1}
    def one(names,factor,extra=False):
        C=Q=0; det={}
        for p in per:
            m=(n.snapshots.get_level_values(0)==p) if multi else np.ones(len(n.snapshots),bool)
            c=q=fx=0
            for x in names:
                cap=l.at[x,'p_nom_opt']; by=l.at[x,'build_year']; L=l.at[x,'lifetime']
                act= (not multi) or (by<=p<by+L)
                oc=l.at[x,'overnight_cost']; oc=0 if pd.isna(oc) else oc
                if act: fx+=cap*((oc*crf(.07,L) if oc else 0)+l.at[x,'fom_cost'])
                d=n.links_t.p0[x][m].clip(lower=0)
                c+=(d*mp[l.at[x,'bus0']][m]*ow[m]).sum()
                if extra: c+=(d*-l.at[x,'efficiency2']*mp[l.at[x,'bus2']][m]*ow[m]).sum()
                q+=(d*l.at[x,'efficiency']*gw[m]).sum()
            det[p]=(fx,c,q*factor,(fx+c)/(q*factor) if q else None)
            C+=(fx+c)*y[p]; Q+=q*factor*y[p]
        return C/Q,det
    out={'lcoh':one([x for x in l.index if l.at[x,'carrier']=='electrolysis'],1/.03333)}
    if 'haber_bosch' in l.index: out['lcoa']=one(['haber_bosch'],1/5.166,True)
    return out
if __name__=='__main__':
    for t in ['eh_h2_hub','eh_h2_hub_staged','eh_ammonia_staged']:
        n,cfg=load(t)
        print('==',t); print(n.links[['p_nom_opt','build_year']].T.to_string())
        h=compute_lcoh(n,cfg,result_df=raw); tt=h['total']
        print('APP',tt['lcoh_eur_per_kg_h2'],{k:v for k,v in tt.items() if 'by_p' not in k}); [print('  ',b) for b in tt['by_period']]
        a=compute_lcoa(n,cfg,result_df=raw); print('APP lcoa',a)
        print('ORACLE',oracle(n))
        mp=n.buses_t.marginal_price; print(mp.groupby(level=0).mean() if len(n.investment_periods) else mp.mean())
        gp=n.generators_t.p; g=gp.mul(n.snapshot_weightings.generators,axis=0); print((g.groupby(level=0).sum() if len(n.investment_periods) else g.sum()).T.to_string())
