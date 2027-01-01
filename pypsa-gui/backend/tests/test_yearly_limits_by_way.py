# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The current yearly-rule preflight contract, before Task 95 changes it."""

from dataclasses import asdict

import pandas as pd
import pypsa
import pytest

from services.solver_service import SolverConfig
from services.validation_service import validate_for_run

YEARS = (2030, 2031)
WAYS = {
    "full": ("full", False),
    "stage": ("myopic", False),
    "ahead": ("myopic", True),
    "rolling": ("rolling", False),
}
RULES = {
    "ens": {"ens_cap_permyriad": 10.0},
    "import": {"import_energy_cap_mwh_per_year": 500.0},
    "renewable": {"min_renewable_fraction": 0.25},
    "firm": {"firm_power_k": 1},
    "cfe": {
        "min_cfe_share": 0.25,
        "commercial": {"poc_link": "import", "export_link": "export"},
    },
    "margin": {"reserve_margin": 0.1},
    "co2": {"co2_limit_t_per_yr": 1_000.0},
    "budget": {"capex_budget_per_period": {"2030": 100_000, "2031": 100_000}},
}
PREFIXES = (
    "ens_cap_",
    "import_energy_",
    "min_renewable_fraction_",
    "firm_power_",
    "min_cfe_share_",
    "reserve_margin_",
    "co2_cap_",
    "capex_budget_",
)

# One expected outcome per cell. "Accepted" means the rule adds no finding.
# The separate rolling/multi-period restriction always applies to rolling.
MATRIX = [
    ("ens", "full", None),
    ("ens", "stage", ("error", "ens_cap_unsupported_strategy")),
    ("ens", "ahead", ("error", "ens_cap_unsupported_strategy")),
    ("ens", "rolling", ("error", "ens_cap_unsupported_strategy")),
    ("import", "full", None),
    ("import", "stage", ("error", "import_energy_cap_unsupported_strategy")),
    ("import", "ahead", ("error", "import_energy_cap_unsupported_strategy")),
    ("import", "rolling", ("error", "import_energy_cap_unsupported_strategy")),
    ("renewable", "full", None),
    ("renewable", "stage", ("error", "min_renewable_fraction_unsupported_strategy")),
    ("renewable", "ahead", ("error", "min_renewable_fraction_unsupported_strategy")),
    ("renewable", "rolling", ("error", "min_renewable_fraction_unsupported_strategy")),
    ("firm", "full", None),
    ("firm", "stage", ("error", "firm_power_unsupported_strategy")),
    ("firm", "ahead", ("error", "firm_power_unsupported_strategy")),
    ("firm", "rolling", ("error", "firm_power_unsupported_strategy")),
    ("cfe", "full", None),
    ("cfe", "stage", ("error", "min_cfe_share_unsupported_strategy")),
    ("cfe", "ahead", ("error", "min_cfe_share_unsupported_strategy")),
    ("cfe", "rolling", ("error", "min_cfe_share_unsupported_strategy")),
    ("margin", "full", None),
    ("margin", "stage", ("warning", "reserve_margin_myopic_report_is_partial")),
    ("margin", "ahead", ("warning", "reserve_margin_myopic_report_is_partial")),
    ("margin", "rolling", ("error", "reserve_margin_unsupported_strategy")),
    ("co2", "full", None),
    ("co2", "stage", None),
    ("co2", "ahead", None),
    ("co2", "rolling", None),
    ("budget", "full", None),
    ("budget", "stage", None),
    ("budget", "ahead", None),
    ("budget", "rolling", None),
]


@pytest.fixture
def network():
    n = pypsa.Network()
    n.set_snapshots(
        pd.MultiIndex.from_tuples(
            [
                (year, hour)
                for year in YEARS
                for hour in pd.date_range(f"{year}-01-01", periods=24, freq="h")
            ],
            names=["period", "timestep"],
        )
    )
    n.investment_periods = list(YEARS)
    n.add("Carrier", "AC")
    n.add("Carrier", "gas", co2_emissions=0.5)
    n.add("Carrier", "solar")
    n.add("Bus", "site", carrier="AC")
    n.add("Bus", "grid", carrier="AC")
    n.add("Load", "demand", bus="site", p_set=10.0)
    n.add("Link", "import", bus0="grid", bus1="site", p_nom=20.0)
    n.add("Link", "export", bus0="site", bus1="grid", p_nom=20.0)
    n.add(
        "Generator",
        "gas",
        bus="site",
        carrier="gas",
        p_nom=20.0,
        marginal_cost=10.0,
        outage_rate_value=0.05,
        outage_rate_basis="EFORd",
        mttr_hours=12.0,
    )
    n.add(
        "Generator",
        "grid",
        bus="grid",
        carrier="gas",
        p_nom=20.0,
        marginal_cost=12.0,
        outage_rate_value=0.05,
        outage_rate_basis="EFORd",
        mttr_hours=12.0,
    )
    n.add(
        "Generator",
        "solar",
        bus="site",
        carrier="solar",
        p_nom_extendable=True,
        build_year=2030,
        lifetime=2.0,
        overnight_cost=1_000.0,
        p_nom_max=20.0,
        p_max_pu=pd.Series(0.5, index=n.snapshots),
    )
    return n


def config(way, **rule):
    strategy, look_ahead = WAYS[way]
    return SolverConfig(
        solve_strategy=strategy,
        lf_aggregate_future=look_ahead,
        multi_investment_periods=True,
        investment_periods=list(YEARS),
        import_energy_links=["import"],
        voll=5_000.0,
        rolling_horizon=24,
        rolling_overlap=0,
        **rule,
    )


def assert_findings(issues, way, expected):
    yearly = [(i.severity, i.code) for i in issues if i.code.startswith(PREFIXES)]
    assert yearly == ([] if expected is None else [expected])
    general_errors = [
        i.code
        for i in issues
        if i.severity == "error" and not i.code.startswith(PREFIXES)
    ]
    assert general_errors == (["rolling_with_multi_period"] if way == "rolling" else [])


@pytest.mark.parametrize(
    ("rule", "way", "expected"),
    MATRIX,
    ids=[f"{rule}-{way}" for rule, way, _ in MATRIX],
)
def test_yearly_rule_preflight(network, rule, way, expected):
    assert_findings(
        validate_for_run(network, config(way, **RULES[rule])), way, expected
    )


@pytest.mark.parametrize("way", list(WAYS))
def test_unset_yearly_rules_add_no_findings(network, way):
    unset = {next(iter(rule)): None for rule in RULES.values()}
    assert_findings(validate_for_run(network, config(way, **unset)), way, None)


def test_missing_strategy_means_full_for_yearly_limits(network):
    from types import SimpleNamespace

    fields = asdict(config("full", **RULES["ens"]))
    del fields["solve_strategy"]
    assert_findings(validate_for_run(network, SimpleNamespace(**fields)), "full", None)
