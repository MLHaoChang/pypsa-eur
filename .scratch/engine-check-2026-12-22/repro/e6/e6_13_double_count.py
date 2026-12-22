# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: CC0-1.0
"""E6-13: a transformer entered as a Link with a cost, plus the campus study's transformer.
Copy to pypsa-gui/backend/tests/test_tmp_e6_13.py, run `pytest -s` on it from pypsa-gui/backend, delete it."""
import copy
from tests.test_finance_case_extra_assets import COD, _build, _ext, _fin


def _case(component, extras):
    from tests.test_finance_case_storage_and_meters import _commercial, _single_owner, _site
    from tests.test_value_flow_reconciliation import _solve
    n = _site(); n.add("Bus", "it", carrier="AC", v_nom=11.0); n.buses.loc["site", "v_nom"] = 33.0
    cost = dict(overnight_cost=100_000.0, lifetime=40.0, discount_rate=0.07)            # EUR/MW x 10 MW = 1.0 MEUR
    if component == "Link": n.add("Link", "site_transformer", bus0="site", bus1="it", p_nom=10.0, carrier="AC", **cost)
    else: n.add("Transformer", "site_transformer", bus0="site", bus1="it", s_nom=10.0, x=0.1, r=0.01, **cost)
    vf = copy.deepcopy(_single_owner(n))
    if not any(o["asset_id"] == "site_transformer" for o in vf["asset_owners"]):
        vf["asset_owners"].append({"asset_id": "site_transformer", "component": component, "owner": "site"})
    n, cfg = _solve(n, _commercial(vf))
    return _build(n, cfg, _fin(cod_by_asset={"pv": COD, "bess": COD, "site_transformer": COD}), extras=extras)


def test_flag(reset_backend):
    for comp in ("Transformer", "Link"):
        for extras in ((), (_ext(),)):
            c = _case(comp, extras)
            print("\n", comp, "study transformer added:", bool(extras), {a.name: [v for k, v in vars(a).items() if "overnight" in k or "upfront" in k] if hasattr(a, "__dict__") else a for a in c.assets},
                  "flags:", [f for f in c.flags if "double" in f])
