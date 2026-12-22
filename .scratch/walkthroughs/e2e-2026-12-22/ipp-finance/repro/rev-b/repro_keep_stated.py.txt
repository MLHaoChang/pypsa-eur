import sys

sys.path.insert(0, "/home/user/pypsa-eur/pypsa-gui/backend")
from services.business_case import presets as P

fresh = P.with_finance_indexation(
    P.preset("eh_ipp_hybrid", "ipp_hybrid", currency="EUR"), {"ppa": 0.02}
).model_dump(mode="json")
import copy

old = copy.deepcopy(fresh)
for l in old["lines"]:
    if l["name"].startswith("Capacity"):
        l.update(price=45.0, indexation=0.0, derating=0.35, linked_share=0.8)
    if l["name"] == "Plant capex":
        l.update(price=2e6, quantity=1.0, life_years=20.0)
        l["assumed"].pop("life_years", None)
    if l["name"] == "Land lease, wind farm":
        l.update(price=5000.0, start_year=2032)
out = P.keep_stated({"inputs": old}, {"inputs": fresh})
for o, n in zip(old["lines"], out["inputs"]["lines"]):
    d = {k: (o[k], n[k]) for k in o if o[k] != n[k]}
    if d:
        print(o["name"], "| user stated -> after re-apply:", d)
