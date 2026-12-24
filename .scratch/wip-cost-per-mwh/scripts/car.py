import re
from services.adequacy.site_peak import _non_electric
from services.solver.assumptions import _canonical_load_carrier_key as key
from services.commercial.participants import _ELECTRIC as P
from services.study_chain.mix import _ELECTRIC as M
from services.solver.renewable_fraction import _is_electrical
from services.results import lcoh
from services.profile_gen.series import _ELECTRIC as SE
from services.library.defaults_pack.pricing import ELECTRIC_CARRIERS as PR
names="|AC|DC|ac|electricity|el|electric|power|LV|MV|HV|low voltage|medium voltage|high voltage|H2|h2|hydrogen|Hydrogen|H2 pipeline|gas|Gas|natural gas|methane|LNG|NH3|nh3|ammonia|heat|Heat|urban central heat|steam|cooling|cooling heat|water|H2O|CO2|co2|oil|diesel|fuel|biomass|methanol|site|bus1".split("|")
print(f"{'carrier':20}peak load finc mix share lcoh serie price  (1=electric)")
for c in names:
    r=[not _non_electric(c), key(c)=="electrical", c.strip().casefold() in P, c in M, _is_electrical(c), bool(re.search(lcoh._ELECTRIC,c,re.I)), c.lower() in SE, c in PR]
    print(f"{c or '(empty)':20}"+"    ".join("1" if x else "." for x in r), "" if len(set(r))>1 else " =")
