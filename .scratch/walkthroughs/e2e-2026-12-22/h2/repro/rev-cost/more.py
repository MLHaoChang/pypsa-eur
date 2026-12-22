from solve import *
from services.results.asset_economics import compute_asset_economics
from services.results.cost_breakdown import compute_cost_breakdown
from services.results.lcoh import compute_lcoh
from services.results.lcoa import compute_lcoa
for t in ['eh_h2_hub','eh_h2_hub_staged','eh_ammonia_staged']:
    n,cfg=load(t); a=compute_asset_economics(n,cfg,result_df=raw); cb=compute_cost_breakdown(n,cfg)
    E=F=V=C=R=0
    for r in a['generators']: E+=r['energy_mwh'];F+=r['fixed_cost_eur'];V+=r['vom_cost_eur'];R+=r['revenue_eur']
    for r in a['storage_units']+a['stores']: E+=r['discharge_mwh'];F+=r['fixed_cost_eur'];V+=r['vom_cost_eur'];C+=r['charge_cost_eur'];R+=r['discharge_revenue_eur']
    for r in a['links']: E+=r['energy_mwh'];F+=r['fixed_cost_eur'];V+=r['vom_cost_eur'];C+=r['input_cost_eur'];R+=r['gross_revenue_eur']
    Lk=a['links']; cE=sum(r['energy_mwh'] for r in Lk); cN=sum(r['fixed_cost_eur']+r['vom_cost_eur']+r['input_cost_eur'] for r in Lk)
    print(t,'sysLcoe',(F+V+C)/E,'E',E,'F',F,'V',V,'charge',C,'net',R-C-V-F,'CBtotal',cb['total'],'commercial',[b for b in (cb.get('by_component') or []) if 'omm' in str(b)], 'converters LCOE',cN/cE,'E',cE)
    sw=n.snapshot_weightings.generators
    y=n.snapshots.get_level_values(0).map(n.investment_period_weightings.years) if len(n.investment_periods) else 1
    print('  load MWh',(n.loads_t.p.mul(sw*y,axis=0)).sum().to_dict())
    if 'haber_bosch' in n.links.index:
        out=(-n.links_t.p1['haber_bosch']*sw*y).sum(); h=(n.links_t.p2['haber_bosch']*sw*y).sum(); print('  HB NH3 out MWh',out,'H2 in',h, 'net',out-h); r=[x for x in Lk if x['name']=='haber_bosch'][0]; print(r['by_period'])
def mut(n):
    n.add('Link','electrolyser_old',bus0='hub',bus1='h2',carrier='electrolysis',p_nom=20,efficiency=.02,fom_cost=75440.,overnight_cost=0.,capital_cost=0.,discount_rate=.07)
n,cfg,st,r=solve('eh_h2_hub',mut); print(r,n.links_t.p0[['electrolyser','electrolyser_old']].sum())
h=compute_lcoh(n,cfg,result_df=raw); print('IDLE',h['total'],[(x['name'],x['fom_eur_per_year'],x['h2_produced_mwh']) for x in h['rows']])
