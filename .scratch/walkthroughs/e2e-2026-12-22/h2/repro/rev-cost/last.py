from solve import *
from services.results.lcoh import compute_lcoh
from services.results.cost_breakdown import compute_cost_breakdown
def crf(r,L): return r/(1-(1+r)**-L)
for t in ['eh_h2_hub_staged','eh_ammonia_staged']:
    n,cfg=load(t); cb=compute_cost_breakdown(n,cfg); s={}
    for c,a in (('generators','p'),('links','p'),('stores','e'),('storage_units','p')):
        d=getattr(n,c)
        for x in d.index:
            if d.at[x,a+'_nom_extendable']:
                oc=d.at[x,'overnight_cost']; r=(oc*crf(.07,d.at[x,'lifetime']) if oc==oc else d.at[x,'capital_cost'])+d.at[x,'fom_cost']
                s[int(d.at[x,'build_year'])]=s.get(int(d.at[x,'build_year']),0)+r*d.at[x,a+'_nom_opt']
    print(t,'tile "per year"',cb['capex_expansion'],'true EUR/yr by build year',s,'fleet in 2035',sum(s.values()))
def mut(n):
    n.add('Link','electrolyser_idle',bus0='hub',bus1='h2',carrier='electrolysis',p_nom=20,efficiency=.68,p_max_pu=0.,fom_cost=75440.,overnight_cost=0.,capital_cost=0.,discount_rate=.07)
n,cfg,st,r=solve('eh_h2_hub',mut); h=compute_lcoh(n,cfg,result_df=raw); t=h['total']; print('IDLE',t,[(x['name'],x['fom_eur_per_year'],x['h2_produced_mwh']) for x in h['rows']],'correct',(t['electricity_cost_eur']+1508800)/t['h2_produced_mwh']*.03333)
