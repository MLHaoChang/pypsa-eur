"""The stated output fade is not reset when the asset is replaced (LCOS and generation)."""

import sys

sys.path.insert(0, ".")
from services.finance.case import AssetFinance, TemplateLine
from services.finance.engine import run_case
from tests.test_finance_basis_and_lcos import LAYER, _case, _fin

for life in (15.0, 5.0):
    fin = _fin(
        replacement_rule="part_lifetimes",
        degradation_by_asset={"pv": 0.03, "bess": 0.03},
        cod_by_asset={},
    )
    a = (
        AssetFinance("pv", "Generator", 100_000.0, life, carrier="solar"),
        AssetFinance("bess", "StorageUnit", 500_000.0, life, carrier="battery"),
    )
    lines = (
        TemplateLine("exp", "energy_export", 150_000.0, "export", degrades_with="pv"),
        TemplateLine("storage:bess:fom", "fom", -2000.0, "opex", source="asset"),
    )
    c = _case(fin, assets=a)
    r = run_case(c, layers=LAYER)
    print(
        "life",
        life,
        "replaced",
        [x.year for x, _ in r.op.replacement_items if x.asset == "bess"],
        "pv energy by year",
        [round(v) for v in r.op.energy_mwh["pv"]],
        "bess PV discharge",
        round(r.lcos["assets"]["bess"]["pv_discharge_mwh"], 1),
        "LCOS",
        round(r.metrics["lcos_nominal_per_mwh"], 2),
    )
d = 0.03
r = 0.07
print(
    "PV discharge if reset at y6:",
    round(sum(900 * (1 - d) ** ((k - 1) % 5) / (1 + r) ** k for k in range(1, 11)), 1),
)
