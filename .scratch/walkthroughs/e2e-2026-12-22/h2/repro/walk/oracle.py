import pypsa,sys,warnings,logging; warnings.filterwarnings('ignore'); logging.disable(50)
n=pypsa.Network(sys.argv[1]); w=n.snapshot_weightings
print('periods',list(n.investment_periods), 'obj',getattr(n,'objective',None), 'const',getattr(n,'objective_constant',None)); print(n.investment_period_weightings)
print(n.buses[['carrier']]); print(n.loads[['bus','p_set']])
mp=n.buses_t.marginal_price
for l in n.links.index:
    b0,b1=n.links.bus0[l],n.links.bus1[l]; p0=n.links_t.p0[l]; p1=-n.links_t.p1[l]
    def agg(s,wt): 
        s=s*wt; return s.groupby(level=0).sum().to_dict() if n.has_investment_periods else s.sum()
    print(l,b0,b1,'opt',round(n.links.p_nom_opt[l],2),'ext',n.links.p_nom_extendable[l],'capcost',n.links.capital_cost[l],'mc',n.links.marginal_cost[l],'eff',n.links.efficiency[l],'by',n.links.build_year[l],'lt',n.links.lifetime[l],'\n   E0',agg(p0,w.generators),'E1',agg(p1,w.generators),'elcost',agg(p0*mp[b0],w.objective))
for c in ['generators','storage_units','stores']:
    d=getattr(n,c); col='e_nom_opt' if c=='stores' else 'p_nom_opt'; print(d[['bus',col,'capital_cost','marginal_cost']+(['build_year','lifetime'])].round(2).to_string())
for g in n.generators.index:
    print(g, (n.generators_t.p[g]*w.generators).groupby(level=0).sum().round(0).to_dict() if n.has_investment_periods else round((n.generators_t.p[g]*w.generators).sum()))
