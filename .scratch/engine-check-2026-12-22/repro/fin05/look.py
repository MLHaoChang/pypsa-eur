import pickle,sys
d=pickle.load(open(sys.argv[1],"rb"))
c=d["case"]; print(d["obj"],d["m"]["project_pre_tax_npv"],d["m"]["project_post_tax_npv"]); print(d["wear"]); print(d["su"])
for t in c.templates:
  print(t.first_year,t.money_year,t.energy_mwh)
  for l in t.lines: print(l.key,round(l.amount),l.esc_class,l.indexation,l.tenor_years,l.degrades_with,l.price,l.price_qty_mwh and round(l.price_qty_mwh),l.money_year)
print("CF",[(l.key,l.amount) for t in c.counterfactual for l in t.lines])
for a in c.assets: print(a)
print(c.lp_basis,c.base_year,c.cod); print(c.inputs)
for r in c.degradation: print(r.asset,r.cycling_life_years,r.first_replacement_year)
print(c.flags)
