"""Native screening rules: independent small fixtures, not domain certification."""

import pandas as pd
import pypsa
import pytest


@pytest.fixture
def network():
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2026-01-01", periods=2, freq="h"))
    n.add("Bus", "B", carrier="AC")
    n.add("Generator", "Solar", bus="B", carrier="solar", p_nom=100)
    n.generators["p_nom_opt"] = 100.0
    n.generators_t.p = pd.DataFrame({"Solar": [100.0, 100.0]}, index=n.snapshots)
    return n


def evaluate(n, **kwargs):
    from services.results.plausibility import evaluate as native

    return native(n, **kwargs)


def flagged(result, rule):
    return [
        f
        for f in result["findings"]
        if f["rule_id"] == rule and f["verdict"] == "flagged"
    ]


def test_lost_load_without_an_admitted_cap_is_an_error(network):
    capture = {"lost_load_t": pd.DataFrame({"B": [0.0, 12.0]}, index=network.snapshots)}
    result = evaluate(network, capture=capture)
    (f,) = flagged(result, "lost_load")
    assert f["severity"] == "error"
    assert f["facts"][0]["value"] == 12
    assert f["facts"][0]["unit"] == "MWh"
    assert "screening" in f["explanation"]


def test_branch_screen_uses_dynamic_planning_limit_and_both_endpoints(network):
    network.add("Bus", "C")
    network.add("Line", "L", bus0="B", bus1="C", s_nom=100)
    network.lines_t.p0 = pd.DataFrame({"L": [10.0, 10.0]}, index=network.snapshots)
    network.lines_t.p1 = pd.DataFrame({"L": [-10.0, -80.0]}, index=network.snapshots)
    network.lines_t.s_max_pu = pd.DataFrame({"L": [1.0, 0.5]}, index=network.snapshots)
    (f,) = flagged(evaluate(network, capture=None), "branch_overload")
    assert f["severity"] == "error"
    assert [f["facts"][i]["value"] for i in range(3)] == [1.6, 100, 50]
    assert "active-power" in f["explanation"] and "LOPF" in f["explanation"]


def test_curtailment_is_a_per_period_weighted_screen_not_a_design_failure(network):
    network.generators_t.p["Solar"] = [40.0, 40.0]
    (f,) = flagged(evaluate(network, capture=None), "curtailment_share")
    assert f["severity"] == "warning"
    assert f["facts"][0]["value"] == 0.6
    assert "least-cost design" in f["explanation"]


def test_storage_screen_uses_both_directions_and_relative_capacity_tolerance(network):
    network.add(
        "StorageUnit",
        "Battery",
        bus="B",
        p_nom=1000,
        efficiency_store=0.9,
        efficiency_dispatch=0.9,
    )
    network.storage_units_t.p_store = pd.DataFrame(
        {"Battery": [0.0005, 2.0]}, index=network.snapshots
    )
    network.storage_units_t.p_dispatch = pd.DataFrame(
        {"Battery": [0.0005, 3.0]}, index=network.snapshots
    )
    (f,) = flagged(evaluate(network, capture=None), "storage_simultaneous")
    assert f["severity"] == "warning"
    assert [f["facts"][i]["value"] for i in range(3)] == [2.0, 3.0, 0.001]
    assert "StorageUnit" in f["explanation"] and "surplus" in f["explanation"]


@pytest.mark.parametrize(
    "bound,opt,word", [("p_nom_max", 100.0, "upper"), ("p_nom_min", 40.0, "forced")]
)
def test_build_at_a_finite_bound_is_a_design_warning(network, bound, opt, word):
    network.generators.loc["Solar", "p_nom_extendable"] = True
    network.generators.loc["Solar", bound] = opt
    network.generators.loc["Solar", "p_nom_opt"] = opt
    (f,) = flagged(evaluate(network, capture=None), "build_at_bound")
    assert f["severity"] == "warning"
    assert f["facts"][0]["value"] == opt
    assert word in f["explanation"]


def clean_lost_load_coverage(n):
    """The lost-load coverage of an all-zero capture: evaluated, only the price trigger unread."""
    zero = {"lost_load_t": pd.DataFrame({"B": [0.0, 0.0]}, index=n.snapshots)}
    return evaluate(n, capture=zero)["coverage"]["rules"]["lost_load"]


def link(n, p0, p1=None, **attrs):
    n.add("Bus", "B2", carrier="AC")
    n.add("Link", "DC", bus0="B", bus1="B2", **{"p_nom": 100.0, **attrs})
    n.links_t.p0 = pd.DataFrame({"DC": p0}, index=n.snapshots)
    n.links_t.p1 = pd.DataFrame(
        {"DC": p1 if p1 is not None else [-x for x in p0]}, index=n.snapshots
    )


def test_lines_and_links_within_limits_read_passed(network):
    """LC-20b: Links are screened, so the fail-closed "not covered" note is gone."""
    link(network, [100.0, -50.0], p_min_pu=-0.5)
    network.add("Line", "L", bus0="B", bus1="B2", s_nom=100.0, x=0.1)
    network.lines_t.p0 = pd.DataFrame({"L": [10.0, 10.0]}, index=network.snapshots)
    network.lines_t.p1 = pd.DataFrame({"L": [-10.0, -10.0]}, index=network.snapshots)
    capture = {"lost_load_t": pd.DataFrame({"B": [0.0, 0.0]}, index=network.snapshots)}
    rule = evaluate(network, capture=capture)["coverage"]["rules"]["branch_overload"]
    assert rule == {"verdict": "passed", "not_evaluated": []}


def test_a_link_above_its_dynamic_forward_limit_is_a_finding(network):
    link(network, [60.0, 60.0])
    network.links_t.p_max_pu = pd.DataFrame({"DC": [1.0, 0.5]}, index=network.snapshots)
    (f,) = flagged(evaluate(network, capture=None), "branch_overload")
    assert f["severity"] == "error"
    assert f["facts"][0] == {
        "source": "LOPF p0",
        "value": 60.0,
        "unit": "MW",
        "component": "DC",
        "snapshot": str(network.snapshots[1]),
        "period": None,
        "bus0_carrier": "AC",
    }
    assert [(x["source"], x["value"]) for x in f["facts"][1:4]] == [
        ("p_nom", 100.0),
        ("p_max_pu * rating", 50.0),
        ("p0 beyond the limit", 10.0),
    ]
    assert "p_max_pu" in f["explanation"] and "p1" in f["basis"]


def test_a_link_below_its_reverse_limit_is_a_finding(network):
    link(network, [-30.0, -80.0], p_min_pu=-0.5)
    network.links_t.p_min_pu = pd.DataFrame(
        {"DC": [-0.2, -0.5]}, index=network.snapshots
    )
    (f,) = flagged(evaluate(network, capture=None), "branch_overload")
    # -30 vs -20 is 10 % of the 100 MW range; -80 vs -50 is 30 %.
    assert f["facts"][0]["snapshot"] == str(network.snapshots[1])
    assert [(x["source"], x["value"]) for x in f["facts"][:4]] == [
        ("LOPF p0", -80.0),
        ("p_nom", 100.0),
        ("p_min_pu * rating", -50.0),
        ("p0 beyond the limit", 30.0),
    ]
    assert "p_min_pu" in f["explanation"]


def test_reverse_flow_on_a_forward_only_link_is_a_finding(network):
    link(network, [10.0, -5.0])
    (f,) = flagged(evaluate(network, capture=None), "branch_overload")
    assert [x["value"] for x in f["facts"][:4]] == [-5.0, 100.0, 0.0, 5.0]


def test_a_large_p1_with_an_in_limit_p0_is_not_a_finding(network):
    """The limit applies to p0; p1 carries efficiency (here a > 1 heat-pump COP)."""
    link(network, [100.0, 100.0], p1=[-350.0, -350.0], efficiency=3.5)
    got = evaluate(network, capture=None)
    assert not flagged(got, "branch_overload")
    assert got["coverage"]["rules"]["branch_overload"]["not_evaluated"] == []


def test_an_extendable_link_is_screened_against_its_optimised_rating(network):
    link(network, [150.0, 10.0], p_nom=50.0, p_nom_extendable=True)
    network.links.loc["DC", "p_nom_opt"] = 100.0
    (f,) = flagged(evaluate(network, capture=None), "branch_overload")
    assert [(x["source"], x["value"]) for x in f["facts"][:4]] == [
        ("LOPF p0", 150.0),
        ("p_nom_opt", 100.0),
        ("p_max_pu * rating", 100.0),
        ("p0 beyond the limit", 50.0),
    ]


@pytest.mark.parametrize("multiple,expected", [(0.5, 0), (1.0, 0), (2.0, 1)])
@pytest.mark.parametrize("direction", [1, -1])
def test_link_relative_tolerance_boundary(network, direction, multiple, expected):
    from services.results.plausibility import REL_TOL

    flow = direction * 100 * (1 + multiple * REL_TOL)
    link(network, [flow, flow], p_min_pu=-1.0)
    assert len(flagged(evaluate(network, capture=None), "branch_overload")) == expected


def test_lp_dust_against_a_zero_reverse_bound_is_not_a_finding(network):
    from services.results.plausibility import REL_TOL

    link(network, [-0.5 * REL_TOL * 100, -1e-10])
    assert not flagged(evaluate(network, capture=None), "branch_overload")


@pytest.mark.parametrize("flow,expected", [(0.5e-6, 0), (1e-6, 0), (2e-6, 1)])
def test_an_unbuilt_link_is_screened_with_the_absolute_tolerance(
    network, flow, expected
):
    """Unbuilt extendable links (p_nom_opt = 0) are common; p0 must then be zero."""
    link(network, [flow, -flow], p_nom_extendable=True, p_min_pu=-1.0)
    network.links.loc["DC", "p_nom_opt"] = 0.0
    got = evaluate(network, capture=None)
    assert len(flagged(got, "branch_overload")) == expected
    assert got["coverage"]["rules"]["branch_overload"]["not_evaluated"] == []


def test_a_tiny_build_uses_the_absolute_floor_not_a_relative_error(network):
    link(network, [1e-3 + 1e-8, 0.0], p_nom=1e-3)
    assert not flagged(evaluate(network, capture=None), "branch_overload")


def test_a_link_with_a_zero_limit_in_some_hours_is_screened(network):
    link(network, [0.0, 0.0])
    network.links_t.p_max_pu = pd.DataFrame({"DC": [0.0, 1.0]}, index=network.snapshots)
    got = evaluate(network, capture=None)
    assert got["coverage"]["rules"]["branch_overload"] == {
        "verdict": "passed",
        "not_evaluated": [],
    }
    network.links_t.p0.iloc[0, 0] = 1.0
    (f,) = flagged(evaluate(network, capture=None), "branch_overload")
    assert f["facts"][2]["value"] == 0.0


@pytest.mark.parametrize("committable,expected", [(True, 0), (False, 1)])
def test_a_committable_link_off_below_its_minimum_is_not_a_finding(
    network, committable, expected
):
    """Committable limits scale with status: off means p0 = 0 below p_min_pu > 0."""
    link(network, [0.0, 80.0], p_min_pu=0.3, committable=committable)
    assert len(flagged(evaluate(network, capture=None), "branch_overload")) == expected


def test_a_committable_link_above_its_maximum_is_still_a_finding(network):
    link(network, [120.0, 0.0], p_min_pu=0.3, committable=True)
    (f,) = flagged(evaluate(network, capture=None), "branch_overload")
    assert f["facts"][2]["value"] == 100.0


@pytest.mark.parametrize(
    "fault",
    ["negative_rating", "nan_rating", "nan_p0", "nan_max", "nan_min", "no_column"],
)
def test_link_rating_and_flow_faults_are_not_evaluated(network, fault):
    link(network, [150.0, 10.0])
    network.links_t.p_max_pu = loss(network, DC=[1.0, 1.0])
    network.links_t.p_min_pu = loss(network, DC=[0.0, 0.0])
    if fault in ("negative_rating", "nan_rating"):
        network.links.loc["DC", "p_nom"] = -1.0 if "negative" in fault else float("nan")
    if fault == "nan_p0":
        network.links_t.p0.iloc[1, 0] = float("nan")
    if fault == "nan_max":
        network.links_t.p_max_pu.iloc[1, 0] = float("nan")
    if fault == "nan_min":
        network.links_t.p_min_pu.iloc[1, 0] = float("nan")
    if fault == "no_column":
        network.links.loc["DC", "p_nom_extendable"] = True
        network.links.drop(columns="p_nom_opt", inplace=True)
    got = evaluate(network, capture=None)
    assert not flagged(got, "branch_overload")
    assert not_evaluated(got, "branch_overload") == [
        "DC, period None: missing finite p0, p_min_pu/p_max_pu or nonnegative planning rating."
    ]


def test_crossed_link_bounds_name_the_first_snapshot(network):
    """GK A L3: p_min_pu > p_max_pu is checked per snapshot."""
    link(network, [150.0, 10.0])
    network.links_t.p_min_pu = loss(network, DC=[0.0, 1.5])
    got = evaluate(network, capture=None)
    assert not flagged(got, "branch_overload")
    assert not_evaluated(got, "branch_overload") == [
        f"DC, period None: p_min_pu > p_max_pu at {network.snapshots[1]}."
    ]


def test_one_unevaluated_link_keeps_a_clean_set_from_passing(network):
    """GK A L2: never "passed" while any branch is not evaluated."""
    link(network, [10.0, 10.0])
    network.add("Link", "Bad", bus0="B", bus1="B2", p_nom=10.0)
    network.links.loc["Bad", "p_nom"] = float("nan")
    network.links_t.p0["Bad"] = 0.0
    network.add("Line", "L", bus0="B", bus1="B2", s_nom=100.0, x=0.1)
    network.lines_t.p0 = loss(network, L=[10.0, 10.0])
    network.lines_t.p1 = -network.lines_t.p0
    capture = {"lost_load_t": loss(network, B=[0.0, 0.0])}
    rule = evaluate(network, capture=capture)["coverage"]["rules"]["branch_overload"]
    assert rule == {
        "verdict": "not_evaluated",
        "not_evaluated": [
            "Bad, period None: missing finite p0, p_min_pu/p_max_pu or nonnegative planning rating."
        ],
    }


@pytest.mark.parametrize("flow,expected", [(5.0, 1), (0.5e-6, 0)])
def test_a_zero_limit_hour_is_screened_with_the_absolute_floor(network, flow, expected):
    """GK A L1, restated: an outage hour (p_max_pu = 0) still bounds p0."""
    link(network, [flow, 50.0])
    network.links_t.p_max_pu = loss(network, DC=[0.0, 1.0])
    found = flagged(evaluate(network, capture=None), "branch_overload")
    assert len(found) == expected
    if found:
        assert [(x["source"], x["value"]) for x in found[0]["facts"][2:]] == [
            ("p_max_pu * rating", 0.0),
            ("p0 beyond the limit", 5.0),
            ("tolerance (absolute)", 1e-6),
        ]


def test_the_relative_tolerance_is_named_when_it_governs(network):
    from services.results.plausibility import REL_TOL

    link(network, [150.0, 10.0])
    (f,) = flagged(evaluate(network, capture=None), "branch_overload")
    assert f["facts"][4]["source"] == "tolerance (relative)"
    assert f["facts"][4]["value"] == pytest.approx(REL_TOL * 100)


def test_a_non_electrical_link_names_its_bus0_carrier(network):
    """GK A L4: heat/H2/gas Links are screened the same way, in bus0's carrier."""
    network.add("Bus", "H2", carrier="H2")
    network.add("Bus", "Gas", carrier="gas")
    network.add("Link", "Pipe", bus0="H2", bus1="Gas", p_nom=10.0)
    network.links_t.p0 = loss(network, Pipe=[12.0, 0.0])
    network.links_t.p1 = -network.links_t.p0
    (f,) = flagged(evaluate(network, capture=None), "branch_overload")
    assert (f["facts"][0]["component"], f["facts"][0]["bus0_carrier"]) == ("Pipe", "H2")
    assert f["facts"][0]["unit"] == "MW"


def test_multi_period_links_follow_build_year_lifetime_and_extendability(network):
    network.set_snapshots(
        pd.MultiIndex.from_product(
            [[2030], pd.date_range("2026-01-01", periods=2, freq="h")]
        )
    )
    network.add("Bus", "C")
    network.add("Link", "New", bus0="B", bus1="C", p_nom=100, build_year=2030)
    network.add(
        "Link", "Old", bus0="B", bus1="C", p_nom=100, build_year=2010, lifetime=20
    )
    network.add("Link", "Ext", bus0="B", bus1="C", p_nom=100, p_nom_extendable=True)
    flows = pd.DataFrame(150.0, index=network.snapshots, columns=network.links.index)
    network.links_t.p0, network.links_t.p1 = flows, -flows
    got = evaluate(network, capture=None)
    (f,) = flagged(got, "branch_overload")
    assert (f["facts"][0]["component"], f["facts"][0]["period"]) == ("New", "2030")
    assert not_evaluated(got, "branch_overload") == [
        "Old, period 2030: outside build year/lifetime.",
        "Ext, period 2030: effective branch capacity is not covered.",
    ]


def schedule(n, mw, name="DC"):
    n.links_t["eh_energization_mw"] = pd.DataFrame({name: mw}, index=n.snapshots)


@pytest.mark.parametrize(
    "sized", [{}, {"p_nom": 0.0, "p_nom_extendable": True}], ids=["fixed", "sized"]
)
def test_a_link_above_its_connection_schedule_is_a_finding(network, sized):
    """E8-12: 40 MW on a 30 MW schedule and a 100 MW size."""
    link(network, [40.0, 20.0], **sized)
    network.links.loc["DC", "p_nom_opt"] = 100.0
    schedule(network, [30.0, 30.0])
    got = evaluate(network, capture=None, schedule_known=True)
    (f,) = flagged(got, "branch_overload")
    values = {x["source"]: x["value"] for x in f["facts"]}
    assert values["LOPF p0"] == 40.0 and values["connection schedule"] == 30.0
    assert values["p0 beyond the limit"] == pytest.approx(10.0)
    assert f["explanation"] == (
        "Native screening: “DC” imports more than its connection schedule allows; a numerical or solver sanity check, not grid-code compliance."
    )
    assert "schedule in MW" in f["basis"]
    assert f["facts"][0]["snapshot"] == str(network.snapshots[0])


@pytest.mark.parametrize("mw", [[40.0, 200.0], [40.0, float("nan")]])
def test_flow_within_its_schedule_or_in_an_hour_without_one_passes(network, mw):
    link(network, [40.0, 100.0])
    schedule(network, mw)
    got = evaluate(network, capture=None, schedule_known=True)
    assert not flagged(got, "branch_overload")
    assert got["coverage"]["rules"]["branch_overload"]["verdict"] == "passed"


def test_the_links_own_limit_is_named_where_it_is_below_the_schedule(network):
    link(network, [60.0, 0.0], p_max_pu=0.5)
    schedule(network, [55.0, 55.0])
    (f,) = flagged(
        evaluate(network, capture=None, schedule_known=True), "branch_overload"
    )
    assert f["facts"][2]["source"] == "p_max_pu * rating"
    assert f["facts"][2]["value"] == 50.0


def test_the_limit_named_is_the_one_of_the_worst_hour(network):
    """Hour 0 is 10 MW beyond the schedule, hour 1 is 20 MW beyond the link's own limit."""
    link(network, [40.0, 120.0])
    schedule(network, [30.0, 200.0])
    (f,) = flagged(
        evaluate(network, capture=None, schedule_known=True), "branch_overload"
    )
    assert f["facts"][0]["snapshot"] == str(network.snapshots[1])
    assert f["facts"][2]["source"] == "p_max_pu * rating"


def test_a_schedule_equal_to_the_links_own_limit_leaves_the_own_limit_named(network):
    link(network, [40.0, 0.0], p_max_pu=0.5, p_nom=60.0)
    schedule(network, [30.0, 30.0])
    (f,) = flagged(
        evaluate(network, capture=None, schedule_known=True), "branch_overload"
    )
    assert f["facts"][2]["source"] == "p_max_pu * rating"


def test_a_high_schedule_does_not_widen_the_tolerance(network):
    link(network, [101.0, 0.0])
    schedule(network, [1e9, 1e9])
    (f,) = flagged(
        evaluate(network, capture=None, schedule_known=True), "branch_overload"
    )
    assert f["facts"][4]["value"] == pytest.approx(1e-4)


def test_a_link_without_a_schedule_is_not_told_of_one(network):
    link(network, [120.0, 0.0])
    (f,) = flagged(
        evaluate(network, capture=None, schedule_known=True), "branch_overload"
    )
    assert "schedule" not in f["basis"]


def test_reverse_flow_is_not_limited_by_the_schedule(network):
    link(network, [-80.0, 0.0], p_min_pu=-1.0)
    schedule(network, [30.0, 30.0])
    assert not flagged(
        evaluate(network, capture=None, schedule_known=True), "branch_overload"
    )


def test_a_negative_schedule_value_allows_no_import(network):
    link(network, [0.0, 1.0])
    schedule(network, [-5.0, -5.0])
    (f,) = flagged(
        evaluate(network, capture=None, schedule_known=True), "branch_overload"
    )
    assert f["facts"][2]["value"] == 0.0


def test_a_schedule_that_may_have_changed_is_not_evaluated(network):
    """Its flow kept to the schedule of the solve, not to today's: no solver error."""
    link(network, [40.0, 20.0])
    schedule(network, [30.0, 30.0])
    got = evaluate(network, capture=None)
    assert not flagged(got, "branch_overload")
    assert got["coverage"]["rules"]["branch_overload"]["verdict"] == "not_evaluated"
    assert not_evaluated(got, "branch_overload") == [
        "DC, period None: it is not known whether its connection schedule changed since the solve, so the import was not checked against it."
    ]
    # The link's own limit is still screened.
    network.links_t.p0.iloc[0, 0] = 120.0
    (f,) = flagged(evaluate(network, capture=None), "branch_overload")
    assert f["facts"][2]["source"] == "p_max_pu * rating"


@pytest.mark.parametrize(("flow", "found"), [(30.0, False), (40.0, True)])
def test_a_staged_link_the_solve_sizes_is_held_to_its_schedule(network, flow, found):
    """The steps of a link are one link after the solve and its p0 is their sum. What was built by a period is not
    covered; the schedule of that period is."""
    network.set_snapshots(
        pd.MultiIndex.from_product(
            [[2030, 2040], pd.date_range("2026-01-01", periods=2, freq="h")]
        )
    )
    network.add("Bus", "C")
    network.add("Link", "Ext", bus0="B", bus1="C", p_nom_extendable=True)
    network.links.loc["Ext", "p_nom_opt"] = 100.0
    network.links_t.p0 = pd.DataFrame(
        {"Ext": [flow, 0.0, 80.0, 80.0]}, index=network.snapshots
    )
    schedule(network, [30.0, 30.0, 80.0, float("nan")], "Ext")
    got = evaluate(network, capture=None, schedule_known=True)
    assert "Ext, period 2030: effective branch capacity is not covered." in (
        not_evaluated(got, "branch_overload")
    )
    findings = flagged(got, "branch_overload")
    assert bool(findings) is found
    if found:
        (f,) = findings
        assert f["facts"][0]["period"] == "2030"
        assert [x["source"] for x in f["facts"]] == [
            "LOPF p0",
            "connection schedule",
            "p0 beyond the limit",
            "tolerance (relative)",
        ]


def test_a_staged_link_with_a_schedule_and_no_flow_is_not_evaluated(network):
    network.set_snapshots(
        pd.MultiIndex.from_product(
            [[2030], pd.date_range("2026-01-01", periods=2, freq="h")]
        )
    )
    network.add("Link", "Ext", bus0="B", bus1="B", p_nom_extendable=True)
    schedule(network, [30.0, 30.0], "Ext")
    got = evaluate(network, capture=None, schedule_known=True)
    assert (
        "Ext, period 2030: missing finite p0 for its connection schedule."
        in not_evaluated(got, "branch_overload")
    )


@pytest.mark.parametrize("dust", [-1e-10, 1e-9, 1e-3])
def test_lp_dust_at_or_below_the_shed_threshold_is_evaluated_without_a_finding(
    network, dust
):
    """GK A on #851: LP solutions carry ~1e-9 dust; shedding counts only above
    the repo's shed threshold (adequacy.metrics.DEFAULT_SHED_THRESHOLD_MW)."""
    capture = {
        "lost_load_t": pd.DataFrame({"B": [dust, dust]}, index=network.snapshots)
    }
    got = evaluate(network, capture=capture)
    assert got["coverage"]["rules"]["lost_load"] == clean_lost_load_coverage(network)
    assert not flagged(got, "lost_load")


def test_shed_just_above_the_threshold_is_a_finding_and_dust_beside_it_is_not_counted(
    network,
):
    from services.adequacy.metrics import DEFAULT_SHED_THRESHOLD_MW as tol

    capture = {
        "lost_load_t": pd.DataFrame({"B": [1e-9, 2 * tol]}, index=network.snapshots)
    }
    (f,) = flagged(evaluate(network, capture=capture), "lost_load")
    assert f["severity"] == "error"
    assert f["facts"][0]["value"] == pytest.approx(2 * tol, rel=0, abs=1e-15)
    assert f["threshold"]["shed_threshold_mw"] == tol


def test_a_genuinely_negative_capture_is_not_evaluated(network):
    capture = {
        "lost_load_t": pd.DataFrame({"B": [-1.0, 12.0]}, index=network.snapshots)
    }
    got = evaluate(network, capture=capture)
    assert got["coverage"]["rules"]["lost_load"]["verdict"] == "not_evaluated"
    assert not flagged(got, "lost_load")


def test_non_electrical_dust_does_not_block_an_admitted_ens_cap(network):
    network.add("Bus", "H", carrier="heat")
    capture = {
        "lost_load_t": pd.DataFrame(
            {"B": [0.0, 12.0], "H": [1e-9, -1e-10]}, index=network.snapshots
        )
    }
    (f,) = flagged(
        evaluate(
            network,
            capture=capture,
            ens_targets={None: {"cap_mwh": 20.0, "source": "native ENS report"}},
        ),
        "lost_load",
    )
    assert f["severity"] == "warning"
    assert f["facts"][0]["value"] == 12.0


def test_solve_time_energy_of_a_dust_only_load_is_not_counted(network):
    capture = {
        "lost_load_t": pd.DataFrame({"B": [1e-9, 1e-9]}, index=network.snapshots),
        "lost_load_load_period_mwh": pd.DataFrame({"B": [2e-9]}, index=["ALL"]),
    }
    got = evaluate(network, capture=capture)
    assert got["coverage"]["rules"]["lost_load"] == clean_lost_load_coverage(network)
    assert not flagged(got, "lost_load")


@pytest.mark.parametrize("cap,severity", [(20.0, "warning"), (2.0, "error")])
def test_admitted_solve_time_ens_cap_changes_severity_not_the_fact(
    network, cap, severity
):
    capture = {"lost_load_t": pd.DataFrame({"B": [0.0, 12.0]}, index=network.snapshots)}
    (f,) = flagged(
        evaluate(
            network,
            capture=capture,
            ens_targets={None: {"cap_mwh": cap, "source": "native ENS report"}},
        ),
        "lost_load",
    )
    assert f["severity"] == severity
    assert f["facts"][0]["value"] == 12.0
    assert f["basis"] == "native ENS report"


@pytest.mark.parametrize("cap", ["bad", True, float("nan"), -1.0])
def test_invalid_cap_cannot_hide_observed_loss_or_authorise_an_allowance(network, cap):
    capture = {"lost_load_t": pd.DataFrame({"B": [0.0, 12.0]}, index=network.snapshots)}
    (f,) = flagged(
        evaluate(
            network,
            capture=capture,
            ens_targets={None: {"cap_mwh": cap, "source": "malformed report"}},
        ),
        "lost_load",
    )
    assert f["severity"] == "error" and f["facts"][0]["value"] == 12.0
    assert f["threshold"]["cap_mwh"] is None


def test_raw_price_trigger_normalises_both_objective_weightings(network):
    network.set_snapshots(
        pd.MultiIndex.from_product(
            [[2030], pd.date_range("2026-01-01", periods=2, freq="h")]
        )
    )
    network.snapshot_weightings["objective"] = 2.0
    network.investment_period_weightings["years"] = 5.0
    capture = {
        "lost_load_t": pd.DataFrame({"B": [0.0, 0.0]}, index=network.snapshots),
        "voll_eur_per_mwh": 8000.0,
    }
    raw = pd.DataFrame({"B": [64000.0, 0.0]}, index=network.snapshots)
    (f,) = flagged(
        evaluate(
            network,
            capture=capture,
            raw_prices=raw,
            period_objective_weights={2030: 4.0},
        ),
        "lost_load",
    )
    assert f["severity"] == "warning" and f["facts"][0]["value"] == 8000.0
    assert "without shedding" in f["explanation"]
    missing = evaluate(network, capture=capture, raw_prices=raw)
    assert not flagged(missing, "lost_load")
    assert "investment objective" in str(missing["coverage"])


def test_curtailment_preserves_investment_periods(network):
    network.set_snapshots(
        pd.MultiIndex.from_product(
            [[2030, 2035], pd.date_range("2026-01-01", periods=2, freq="h")]
        )
    )
    network.generators_t.p = pd.DataFrame(
        {"Solar": [20.0, 20.0, 100.0, 100.0]}, index=network.snapshots
    )
    network.snapshot_weightings["generators"] = [2.0, 1.0, 4.0, 1.0]
    network.investment_period_weightings["years"] = [5.0, 10.0]
    (f,) = flagged(evaluate(network, capture=None), "curtailment_share")
    assert f["facts"][0]["period"] == "2030" and f["facts"][0]["value"] == 0.8
    assert f["facts"][1]["value"] == 1200.0


@pytest.mark.parametrize(
    "carrier,penalty,expected",
    [("hydrogen", 0.0, 0), ("unseen", 0.0, 0), ("unseen", 2.0, 1)],
)
def test_native_curtailment_helper_owns_carrier_admission(
    network, carrier, penalty, expected
):
    network.generators.loc["Solar", "carrier"] = carrier
    network.generators.loc["Solar", "curtailment_cost"] = penalty
    network.generators_t.p["Solar"] = 40.0
    assert (
        len(flagged(evaluate(network, capture=None), "curtailment_share")) == expected
    )


@pytest.mark.parametrize(
    "fault",
    [
        "capture_missing",
        "capture_nan",
        "dispatch_nan",
        "zero_available",
        "negative_weights",
        "missing_weights",
        "unknown_bus",
    ],
)
def test_missing_invalid_or_zero_basis_is_explicitly_not_evaluated(network, fault):
    capture = {"lost_load_t": pd.DataFrame({"B": [0.0, 12.0]}, index=network.snapshots)}
    rule = "lost_load"
    if fault == "capture_missing":
        capture = None
    if fault == "capture_nan":
        capture["lost_load_t"].iloc[0, 0] = float("nan")
    if fault == "dispatch_nan":
        network.generators_t.p.iloc[0, 0] = float("nan")
        rule = "curtailment_share"
    if fault == "zero_available":
        network.generators_t.p[:] = 0.0
        network.generators["p_nom_opt"] = 0.0
        rule = "curtailment_share"
    if fault == "negative_weights":
        network.snapshot_weightings["generators"] = -1.0
    if fault == "missing_weights":
        network.snapshot_weightings.drop(columns=["generators"], inplace=True)
    if fault == "unknown_bus":
        capture["lost_load_t"].columns = ["Unknown"]
    got = evaluate(network, capture=capture)
    assert got["coverage"]["rules"][rule]["verdict"] == "not_evaluated"
    assert not flagged(got, rule)
    import json

    json.dumps(got, allow_nan=False)


def test_clean_fixture_has_no_findings_and_pins_the_shared_contract(network):
    got = evaluate(
        network,
        capture={
            "lost_load_t": pd.DataFrame({"B": [0.0, 0.0]}, index=network.snapshots)
        },
    )
    assert not got["findings"]
    assert set(got["coverage"]["rules"]) == {
        "lost_load",
        "branch_overload",
        "curtailment_share",
        "storage_simultaneous",
        "build_at_bound",
    }
    assert got["coverage"]["rules"]["curtailment_share"]["verdict"] == "passed"
    assert got["coverage"]["rules"]["storage_simultaneous"]["not_evaluated"]


@pytest.mark.parametrize(
    "kind,nominal",
    [
        ("Line", "s_nom"),
        ("Transformer", "s_nom"),
        ("Link", "p_nom"),
        ("Store", "e_nom"),
    ],
)
def test_capacity_bound_screen_covers_additional_native_classes(network, kind, nominal):
    kwargs = {"bus": "B"} if kind == "Store" else {"bus0": "B", "bus1": "B"}
    network.add(
        kind,
        "Asset",
        **kwargs,
        **{nominal + "_extendable": True, nominal + "_max": 10.0},
    )
    network.components[kind].static.loc["Asset", nominal + "_opt"] = 10.0
    (f,) = flagged(evaluate(network, capture=None), "build_at_bound")
    assert f["facts"][0]["component_class"] == kind and f["facts"][0]["value"] == 10.0
    assert set(f) == {
        "rule_id",
        "severity",
        "verdict",
        "facts",
        "threshold",
        "basis",
        "explanation",
    }


@pytest.mark.parametrize("cap,severity", [(None, "error"), (20.0, "warning")])
def test_native_load_identity_is_distinct_from_its_bus(network, cap, severity):
    network.add("Load", "Demand", bus="B", p_set=20.0)
    capture = {
        "lost_load_t": pd.DataFrame({"Demand": [0.0, 12.0]}, index=network.snapshots)
    }
    targets = (
        None if cap is None else {None: {"cap_mwh": cap, "source": "native ENS report"}}
    )
    (f,) = flagged(evaluate(network, capture=capture, ens_targets=targets), "lost_load")
    assert f["severity"] == severity
    assert f["facts"][1]["bus"] == "B" and f["facts"][1]["load"] == "Demand"
    assert f["facts"][1]["value"] == 12.0


@pytest.mark.parametrize("fault", ["missing", "nan"])
def test_missing_investment_energy_basis_is_not_silently_one_year(network, fault):
    network.set_snapshots(
        pd.MultiIndex.from_product(
            [[2030], pd.date_range("2026-01-01", periods=2, freq="h")]
        )
    )
    network.generators_t.p = pd.DataFrame(
        {"Solar": [40.0, 40.0]}, index=network.snapshots
    )
    if fault == "missing":
        network.investment_period_weightings.drop(columns="years", inplace=True)
    else:
        network.investment_period_weightings.loc[2030, "years"] = float("nan")
    capture = {"lost_load_t": pd.DataFrame({"B": [0.0, 12.0]}, index=network.snapshots)}
    got = evaluate(network, capture=capture)
    assert not flagged(got, "lost_load") and not flagged(got, "curtailment_share")
    assert got["coverage"]["rules"]["lost_load"]["verdict"] == "not_evaluated"
    assert got["coverage"]["rules"]["curtailment_share"]["verdict"] == "not_evaluated"


@pytest.mark.parametrize("multiple,expected", [(0.5, 0), (1.0, 0), (2.0, 1)])
def test_branch_relative_tolerance_boundary(network, multiple, expected):
    from services.results.plausibility import REL_TOL

    network.add("Bus", "C")
    network.add("Line", "L", bus0="B", bus1="C", s_nom=100.0)
    flow = 100 * (1 + multiple * REL_TOL)
    network.lines_t.p0 = pd.DataFrame({"L": [flow, flow]}, index=network.snapshots)
    network.lines_t.p1 = -network.lines_t.p0
    assert len(flagged(evaluate(network, capture=None), "branch_overload")) == expected


@pytest.mark.parametrize("multiple,expected", [(0.5, 0), (1.0, 0), (2.0, 1)])
def test_storage_relative_tolerance_boundary(network, multiple, expected):
    from services.results.plausibility import REL_TOL, ABS_POWER_TOL_MW

    network.add("StorageUnit", "Battery", bus="B", p_nom=1000.0)
    flow = multiple * max(ABS_POWER_TOL_MW, 1000 * REL_TOL)
    network.storage_units_t.p_store = pd.DataFrame(
        {"Battery": [flow, flow]}, index=network.snapshots
    )
    network.storage_units_t.p_dispatch = network.storage_units_t.p_store.copy()
    assert (
        len(flagged(evaluate(network, capture=None), "storage_simultaneous"))
        == expected
    )


def test_actual_solver_capture_uses_load_ids_and_solve_time_energy(
    client, install_network, session_ctx, bound_ctx
):
    import queue
    import threading
    from services.pypsa_service import PyPSAService
    from services.solver_service import SolverConfig, run_simulation

    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2026-01-01", periods=2, freq="h"))
    n.add("Bus", "Bus A", carrier="AC")
    n.add("Load", "Demand", bus="Bus A", p_set=22.0)
    n.add("Generator", "Supply", bus="Bus A", p_nom=10.0, marginal_cost=10.0)
    install_network(n)
    assert client.post("/api/projects/native-loss").status_code == 200
    ctx, sink = session_ctx(client), {}
    with bound_ctx(client):
        status, condition = run_simulation(
            SolverConfig(voll=8000.0),
            ctx.network,
            PyPSAService.get_lock(),
            threading.Event(),
            queue.SimpleQueue(),
            state_update=lambda **kw: sink.update(kw),
        )
        assert condition == "optimal"
        capture = sink["last_lost_load"]
        assert list(capture["lost_load_t"].columns) == ["Demand"]
        (f,) = flagged(evaluate(ctx.network, capture=capture), "lost_load")
        assert f["facts"][0]["value"] == 24.0 and f["facts"][1]["bus"] == "Bus A"
        assert f["facts"][1]["load"] == "Demand"
        ctx.network.snapshot_weightings["generators"] = 99.0
        (f,) = flagged(evaluate(ctx.network, capture=capture), "lost_load")
        assert (
            f["facts"][0]["value"] == 24.0
        )  # Captured solve-time MWh, not restored/draft weights.


def not_evaluated(result, rule):
    return result["coverage"]["rules"][rule]["not_evaluated"]


def test_load_on_a_bus_missing_from_the_result_network_is_not_evaluated(network):
    network.add("Load", "Orphan", bus="B", p_set=1.0)
    network.loads.loc["Orphan", "bus"] = "Gone"
    capture = {
        "lost_load_t": pd.DataFrame({"Orphan": [0.0, 12.0]}, index=network.snapshots)
    }
    got = evaluate(network, capture=capture)
    assert not_evaluated(got, "lost_load") == [
        "Lost-load locations cannot be resolved to this result network."
    ]
    assert not flagged(got, "lost_load")


def test_solve_time_energy_for_other_columns_is_not_evaluated(network):
    capture = {
        "lost_load_t": pd.DataFrame({"B": [0.0, 12.0]}, index=network.snapshots),
        "lost_load_load_period_mwh": pd.DataFrame({"Other": [12.0]}, index=["ALL"]),
    }
    got = evaluate(network, capture=capture)
    assert not_evaluated(got, "lost_load") == [
        "Solve-time loss energy capture is incomplete or non-finite."
    ]


def test_negative_generator_weights_are_named_as_invalid(network):
    network.snapshot_weightings["generators"] = [2.0, -1.0]
    capture = {"lost_load_t": pd.DataFrame({"B": [0.0, 12.0]}, index=network.snapshots)}
    got = evaluate(network, capture=capture)
    assert not_evaluated(got, "lost_load") == [
        "Generator energy weightings are unavailable or invalid."
    ]


def test_a_reported_loss_skips_the_price_trigger_and_says_so(network):
    capture = {"lost_load_t": pd.DataFrame({"B": [0.0, 12.0]}, index=network.snapshots)}
    got = evaluate(network, capture=capture)
    assert not_evaluated(got, "lost_load") == [
        "Price trigger not evaluated separately: loss already reported."
    ]


def test_negative_generator_availability_is_not_evaluated(network):
    network.generators_t.p_max_pu = pd.DataFrame(
        {"Solar": [-0.5, 1.0]}, index=network.snapshots
    )
    got = evaluate(
        network,
        capture={
            "lost_load_t": pd.DataFrame({"B": [0.0, 0.0]}, index=network.snapshots)
        },
    )
    assert not_evaluated(got, "curtailment_share") == [
        "Generator availability is missing, negative or non-finite."
    ]


def test_a_network_without_curtailable_generators_is_not_evaluated(network):
    network.generators.loc["Solar", "carrier"] = "gas"
    got = evaluate(
        network,
        capture={
            "lost_load_t": pd.DataFrame({"B": [0.0, 0.0]}, index=network.snapshots)
        },
    )
    assert not_evaluated(got, "curtailment_share") == [
        "No native curtailable generators."
    ]


# Mutation-triage kills (GK A on #851): each test pins the exact coverage text
# or finding a guard produces, so a weakened guard changes observable output.

NO_PRICE_BASIS = "Price trigger not evaluated: no admitted raw nodal duals and objective-weight basis."
NO_PRICE_WEIGHTS = "Price trigger not evaluated: positive objective weights and explicit VoLL are required."
NO_CAPTURE = "No complete finite lost-load capture for this result."


def loss(n, **columns):
    return pd.DataFrame(columns, index=n.snapshots)


@pytest.mark.parametrize(
    "fault", ["none", "text", "no_columns", "other_snapshots", "duplicate", "unknown"]
)
def test_an_incomplete_lost_load_capture_is_named_not_malformed(network, fault):
    frame = loss(network, B=[0.0, 12.0])
    if fault == "text":
        frame["B"] = ["none", "12 MW"]
    if fault == "no_columns":
        frame = frame[[]]
    if fault == "other_snapshots":
        frame.index = pd.date_range("2027-01-01", periods=2, freq="h")
    if fault == "duplicate":
        frame = pd.concat([frame, frame], axis=1)
    if fault == "unknown":
        frame.columns = ["Unknown"]
    capture = None if fault == "none" else {"lost_load_t": frame}
    got = evaluate(network, capture=capture)
    assert not_evaluated(got, "lost_load") == [NO_CAPTURE]
    assert not flagged(got, "lost_load")


def test_dust_exactly_at_the_negative_shed_threshold_is_evaluated(network):
    from services.adequacy.metrics import DEFAULT_SHED_THRESHOLD_MW as tol

    capture = {"lost_load_t": loss(network, B=[-tol, 0.0])}
    got = evaluate(network, capture=capture)
    assert got["coverage"]["rules"]["lost_load"] == clean_lost_load_coverage(network)
    assert not_evaluated(got, "lost_load") == [NO_PRICE_BASIS]


@pytest.mark.parametrize(
    "energy,message",
    [
        (float("nan"), "Solve-time loss energy capture is incomplete or non-finite."),
        (-5.0, "Period None: loss energy is non-finite or negative."),
    ],
)
def test_non_finite_or_negative_solve_time_energy_is_not_evaluated(
    network, energy, message
):
    capture = {
        "lost_load_t": loss(network, B=[0.0, 12.0]),
        "lost_load_load_period_mwh": pd.DataFrame({"B": [energy]}, index=["ALL"]),
    }
    got = evaluate(network, capture=capture)
    assert not flagged(got, "lost_load")
    assert not_evaluated(got, "lost_load")[0] == message


@pytest.mark.parametrize("fault", ["missing", "text", "negative", "zero"])
def test_generator_weighting_faults_are_named_by_both_energy_rules(network, fault):
    sw = network.snapshot_weightings
    if fault == "missing":
        sw.drop(columns=["generators"], inplace=True)
    else:
        sw["generators"] = {"text": "one hour", "negative": -1.0, "zero": 0.0}[fault]
    got = evaluate(network, capture={"lost_load_t": loss(network, B=[0.0, 12.0])})
    assert not got["findings"]
    if fault == "zero":
        assert not_evaluated(got, "lost_load") == [
            "Period None: no positive energy weighting.",
            NO_PRICE_BASIS,
        ]
        assert not_evaluated(got, "curtailment_share") == [
            "solar, period None: no positive admitted available energy."
        ]
    else:
        assert not_evaluated(got, "lost_load") == [
            "Generator energy weightings are unavailable or invalid."
        ]
        assert not_evaluated(got, "curtailment_share") == [
            "Invalid generator energy weightings."
        ]


@pytest.mark.parametrize("fault", ["no_years", "other_period", "zero_years"])
def test_investment_period_year_faults_are_named_by_both_energy_rules(network, fault):
    network.set_snapshots(
        pd.MultiIndex.from_product(
            [[2030], pd.date_range("2026-01-01", periods=2, freq="h")]
        )
    )
    network.generators_t.p = pd.DataFrame(
        {"Solar": [40.0, 40.0]}, index=network.snapshots
    )
    ipw = network.investment_period_weightings
    if fault == "no_years":
        ipw.drop(columns="years", inplace=True)
    if fault == "other_period":
        ipw.drop(2030, inplace=True)
        ipw.loc[2040] = [1.0, 1.0]
    if fault == "zero_years":
        ipw.loc[2030, "years"] = 0.0
    got = evaluate(network, capture={"lost_load_t": loss(network, B=[0.0, 12.0])})
    assert not got["findings"]
    assert not_evaluated(got, "lost_load") == [
        "Generator energy weightings are unavailable or invalid."
    ]
    assert not_evaluated(got, "curtailment_share") == [
        "Invalid generator energy weightings."
    ]


@pytest.mark.filterwarnings("ignore:overflow:RuntimeWarning")
def test_energy_totals_that_overflow_are_not_evaluated(network):
    """Finite inputs can still overflow; the result must stay JSON-safe."""
    import json

    network.snapshot_weightings["generators"] = 1e308
    got = evaluate(network, capture={"lost_load_t": loss(network, B=[0.0, 12.0])})
    assert not got["findings"]
    assert not_evaluated(got, "lost_load") == [
        "Period None: loss energy is non-finite or negative.",
        NO_PRICE_BASIS,
    ]
    assert not_evaluated(got, "curtailment_share") == [
        "solar, period None: no positive admitted available energy."
    ]
    json.dumps(got, allow_nan=False)


@pytest.mark.parametrize(
    "column,target,severity,cap_mwh,basis",
    [
        ("B", {"cap_mwh": 0.0, "source": "ENS"}, "error", 0.0, "ENS"),
        ("B", {"cap_mwh": 12.0, "source": "ENS"}, "warning", 12.0, "ENS"),
        ("B", {"cap_mwh": 20.0}, "error", None, None),
        ("H", {"cap_mwh": 20.0, "source": "ENS"}, "error", None, None),
    ],
)
def test_an_ens_cap_is_admitted_only_with_a_source_for_electrical_loss(
    network, column, target, severity, cap_mwh, basis
):
    network.add("Bus", "H", carrier="heat")
    capture = {"lost_load_t": loss(network, **{column: [0.0, 12.0]})}
    (f,) = flagged(
        evaluate(network, capture=capture, ens_targets={None: target}), "lost_load"
    )
    assert f["severity"] == severity
    assert f["threshold"]["cap_mwh"] == cap_mwh
    assert f["basis"] == (basis or "No admitted ENS cap; observed unserved energy.")


def test_lost_load_facts_name_only_the_locations_that_shed(network):
    network.add("Bus", "C", carrier="AC")
    capture = {"lost_load_t": loss(network, B=[0.0, 12.0], C=[0.0, 0.0])}
    (f,) = flagged(evaluate(network, capture=capture), "lost_load")
    assert [fact.get("bus") for fact in f["facts"]] == [None, "B"]


@pytest.mark.parametrize("below_voll,expected", [(1e-6, 1), (0.5, 0)])
def test_price_trigger_fires_within_the_relative_voll_tolerance(
    network, below_voll, expected
):
    voll = 8000.0
    capture = {"lost_load_t": loss(network, B=[0.0, 0.0]), "voll_eur_per_mwh": voll}
    raw = loss(network, B=[voll * (1 - below_voll), 0.0])
    got = evaluate(network, capture=capture, raw_prices=raw)
    assert len(flagged(got, "lost_load")) == expected
    assert got["coverage"]["rules"]["lost_load"] == {
        "verdict": "flagged" if expected else "passed",
        "not_evaluated": [],
    }


@pytest.mark.parametrize(
    "fault,message",
    [
        ("no_prices", NO_PRICE_BASIS),
        ("other_snapshots", NO_PRICE_BASIS),
        ("no_voll", NO_PRICE_WEIGHTS),
        ("nan_voll", NO_PRICE_WEIGHTS),
        ("zero_voll", NO_PRICE_WEIGHTS),
        ("zero_objective", NO_PRICE_WEIGHTS),
        ("no_period_objective", NO_PRICE_WEIGHTS),
    ],
)
def test_price_trigger_basis_faults_are_named(network, fault, message):
    if fault == "no_period_objective":
        network.set_snapshots(
            pd.MultiIndex.from_product(
                [[2030], pd.date_range("2026-01-01", periods=2, freq="h")]
            )
        )
    capture = {
        "lost_load_t": loss(network, B=[0.0, 0.0]),
        "voll_eur_per_mwh": {"no_voll": None, "nan_voll": float("nan")}.get(
            fault, 0.0 if fault == "zero_voll" else 8000.0
        ),
    }
    raw = None if fault == "no_prices" else loss(network, B=[8000.0, 0.0])
    if fault == "other_snapshots":
        raw.index = pd.date_range("2027-01-01", periods=2, freq="h")
    if fault == "zero_objective":
        network.snapshot_weightings["objective"] = [0.0, 1.0]
    got = evaluate(
        network,
        capture=capture,
        raw_prices=raw,
        period_objective_weights={} if fault == "no_period_objective" else None,
    )
    assert not got["findings"]
    assert not_evaluated(got, "lost_load") == [message]


def test_rules_with_nothing_to_screen_say_so(network):
    got = evaluate(network, capture={"lost_load_t": loss(network, B=[0.0, 0.0])})
    assert not_evaluated(got, "branch_overload") == ["No branches."]
    assert not_evaluated(got, "storage_simultaneous") == [
        "No StorageUnits; Store/Link cycling is not covered."
    ]
    assert not_evaluated(got, "build_at_bound") == ["No extendable capacity bounds."]


@pytest.mark.parametrize(
    "fault",
    ["zero_rating", "nan_rating", "nan_p0", "nan_p1", "nan_limit", "zero_limit"],
)
def test_branch_rating_and_flow_faults_are_not_evaluated(network, fault):
    network.add("Bus", "C")
    network.add("Line", "L", bus0="B", bus1="C", s_nom=100.0)
    network.lines_t.p0 = loss(network, L=[150.0, 10.0])
    network.lines_t.p1 = loss(network, L=[-150.0, -10.0])
    network.lines_t.s_max_pu = loss(network, L=[1.0, 1.0])
    if fault in ("zero_rating", "nan_rating"):
        network.lines.loc["L", "s_nom"] = (
            0.0 if fault == "zero_rating" else float("nan")
        )
    if fault in ("nan_p0", "nan_p1"):
        getattr(network.lines_t, fault[-2:]).iloc[1, 0] = float("nan")
    if fault in ("nan_limit", "zero_limit"):
        network.lines_t.s_max_pu.iloc[1, 0] = float("nan") if "nan" in fault else 0.0
    got = evaluate(network, capture=None)
    assert not flagged(got, "branch_overload")
    assert not_evaluated(got, "branch_overload") == [
        "L, period None: missing finite endpoint flows or positive planning rating."
    ]


def test_an_extendable_branch_is_screened_against_its_optimised_rating(network):
    network.add("Bus", "C")
    network.add("Line", "L", bus0="B", bus1="C", s_nom=50.0, s_nom_extendable=True)
    network.lines.loc["L", "s_nom_opt"] = 100.0
    network.lines_t.p0 = loss(network, L=[150.0, 10.0])
    network.lines_t.p1 = -network.lines_t.p0
    got = evaluate(network, capture=None)
    (f,) = flagged(got, "branch_overload")
    assert f["facts"][0]["value"] == 1.5
    assert (f["facts"][1]["source"], f["facts"][1]["value"]) == ("s_nom_opt", 100.0)
    assert not_evaluated(got, "branch_overload") == []


def test_multi_period_branches_follow_build_year_lifetime_and_extendability(network):
    network.set_snapshots(
        pd.MultiIndex.from_product(
            [[2030], pd.date_range("2026-01-01", periods=2, freq="h")]
        )
    )
    network.add("Bus", "C")
    network.add("Line", "New", bus0="B", bus1="C", s_nom=100, build_year=2030)
    network.add(
        "Line", "Old", bus0="B", bus1="C", s_nom=100, build_year=2010, lifetime=20
    )
    network.add("Line", "Ext", bus0="B", bus1="C", s_nom=100, s_nom_extendable=True)
    flows = pd.DataFrame(150.0, index=network.snapshots, columns=network.lines.index)
    network.lines_t.p0, network.lines_t.p1 = flows, -flows
    got = evaluate(network, capture=None)
    (f,) = flagged(got, "branch_overload")
    assert (f["facts"][0]["component"], f["facts"][0]["period"]) == ("New", "2030")
    assert not_evaluated(got, "branch_overload") == [
        "Old, period 2030: outside build year/lifetime.",
        "Ext, period 2030: effective branch capacity is not covered.",
    ]


def test_tables_missing_an_optional_column_are_screened_not_malformed(network):
    """row.get() tolerates a native table without an optimised or bound column."""
    network.add("Bus", "C")
    network.add("Line", "L", bus0="B", bus1="C", s_nom=100.0, s_nom_extendable=True)
    network.lines_t.p0 = loss(network, L=[10.0, 10.0])
    network.lines_t.p1 = -network.lines_t.p0
    network.add("StorageUnit", "Battery", bus="B", p_nom_extendable=True)
    network.storage_units_t.p_store = loss(network, Battery=[0.0, 0.0])
    network.storage_units_t.p_dispatch = loss(network, Battery=[0.0, 0.0])
    network.lines.drop(columns="s_nom_opt", inplace=True)
    network.storage_units.drop(columns="p_nom_opt", inplace=True)
    network.generators.loc["Solar", ["p_nom_extendable", "p_nom_min"]] = [True, 100.0]
    network.generators.drop(columns="p_nom_max", inplace=True)
    got = evaluate(network, capture=None)
    assert not_evaluated(got, "branch_overload") == [
        "L, period None: missing finite endpoint flows or positive planning rating."
    ]
    assert not_evaluated(got, "storage_simultaneous") == [
        "Battery: separate finite StorageUnit charge/discharge and capacity are required."
    ]
    (f,) = flagged(got, "build_at_bound")
    assert "forced" in f["explanation"]
    assert not_evaluated(got, "build_at_bound") == [
        "StorageUnit Battery: no finite nonnegative optimised capacity.",
        "Line L: no finite nonnegative optimised capacity.",
    ]


@pytest.mark.parametrize(
    "fault,message",
    [
        ("other_snapshots", "No complete finite generator dispatch."),
        (
            "nan_availability",
            "Generator availability is missing, negative or non-finite.",
        ),
        (
            "negative_dispatch",
            "solar, period None: no positive admitted available energy.",
        ),
    ],
)
def test_curtailment_input_faults_are_named(network, fault, message):
    if fault == "other_snapshots":
        network.generators_t.p.index = pd.date_range("2027-01-01", periods=2, freq="h")
    if fault == "nan_availability":
        network.generators_t.p_max_pu = loss(network, Solar=[float("nan"), 1.0])
    if fault == "negative_dispatch":
        network.generators_t.p["Solar"] = [-1.0, 40.0]
    got = evaluate(network, capture=None)
    assert not flagged(got, "curtailment_share")
    assert not_evaluated(got, "curtailment_share") == [message]


def test_curtailment_counts_dark_and_fully_curtailed_hours(network):
    network.generators_t.p_max_pu = loss(network, Solar=[0.0, 1.0])
    network.generators_t.p["Solar"] = [0.0, 40.0]
    got = evaluate(network, capture=None)
    (f,) = flagged(got, "curtailment_share")
    assert f["facts"][0]["value"] == 0.6
    assert not_evaluated(got, "curtailment_share") == []


def test_curtailment_exactly_at_the_share_is_not_flagged(network):
    network.generators_t.p["Solar"] = [70.0, 70.0]
    got = evaluate(network, capture=None)
    assert got["coverage"]["rules"]["curtailment_share"] == {
        "verdict": "passed",
        "not_evaluated": [],
    }


@pytest.mark.parametrize(
    "fault",
    [
        "nan_capacity",
        "negative_capacity",
        "nan_charge",
        "nan_discharge",
        "charge_off_snapshots",
        "discharge_off_snapshots",
    ],
)
def test_storage_unit_faults_are_named_not_passed(network, fault):
    network.add("StorageUnit", "Battery", bus="B", p_nom=100.0)
    charge = loss(network, Battery=[5.0, 0.0])
    discharge = loss(network, Battery=[5.0, 0.0])
    if fault.endswith("capacity"):
        network.storage_units.loc["Battery", "p_nom"] = (
            float("nan") if fault == "nan_capacity" else -1.0
        )
    if fault in ("nan_charge", "nan_discharge"):
        (charge if fault == "nan_charge" else discharge).iloc[1, 0] = float("nan")
    if fault.endswith("off_snapshots"):
        other = pd.date_range("2027-01-01", periods=2, freq="h")
        (charge if fault.startswith("charge") else discharge).index = other
    network.storage_units_t.p_store, network.storage_units_t.p_dispatch = (
        charge,
        discharge,
    )
    got = evaluate(network, capture=None)
    assert not flagged(got, "storage_simultaneous")
    assert got["coverage"]["rules"]["storage_simultaneous"] == {
        "verdict": "not_evaluated",
        "not_evaluated": [
            "Battery: separate finite StorageUnit charge/discharge and capacity are required."
        ],
    }


def test_an_unbuilt_storage_unit_is_screened(network):
    network.add("StorageUnit", "Battery", bus="B", p_nom=0.0)
    network.storage_units_t.p_store = loss(network, Battery=[0.0, 0.0])
    network.storage_units_t.p_dispatch = loss(network, Battery=[0.0, 0.0])
    got = evaluate(network, capture=None)
    assert got["coverage"]["rules"]["storage_simultaneous"] == {
        "verdict": "passed",
        "not_evaluated": [],
    }


@pytest.mark.parametrize(
    "opt,missing",
    [
        (float("nan"), ["Generator Solar: no finite nonnegative optimised capacity."]),
        (-1.0, ["Generator Solar: no finite nonnegative optimised capacity."]),
        (0.0, []),
    ],
)
def test_optimised_capacity_must_be_finite_and_nonnegative(network, opt, missing):
    network.generators.loc["Solar", ["p_nom_extendable", "p_nom_opt"]] = [True, opt]
    got = evaluate(network, capture=None)
    assert not flagged(got, "build_at_bound")
    assert got["coverage"]["rules"]["build_at_bound"] == {
        "verdict": "not_evaluated" if missing else "passed",
        "not_evaluated": missing,
    }


@pytest.mark.parametrize("opt,expected", [(999999.0, 1), (999998.0, 0)])
def test_capacity_bound_tolerance_is_relative_to_the_bound(network, opt, expected):
    """REL_TOL * 1e6 MW = 1 MW, exactly representable at both ends."""
    network.generators.loc["Solar", ["p_nom_extendable", "p_nom_max", "p_nom_opt"]] = [
        True,
        1e6,
        opt,
    ]
    assert len(flagged(evaluate(network, capture=None), "build_at_bound")) == expected


@pytest.mark.parametrize(
    "kind,nominal,unit",
    [("Generator", "p_nom", "MW"), ("Line", "s_nom", "MVA"), ("Store", "e_nom", "MWh")],
)
def test_capacity_bound_units_follow_the_nominal_attribute(
    network, kind, nominal, unit
):
    if kind != "Generator":
        kwargs = {"bus": "B"} if kind == "Store" else {"bus0": "B", "bus1": "B"}
        network.add(kind, "Solar", **kwargs)
    static = network.components[kind].static
    static.loc[
        "Solar", [nominal + "_extendable", nominal + "_max", nominal + "_opt"]
    ] = [
        True,
        10.0,
        10.0,
    ]
    (f,) = flagged(evaluate(network, capture=None), "build_at_bound")
    assert [fact["unit"] for fact in f["facts"]] == [unit, unit]


def test_errors_sort_before_warnings_across_rules(network):
    network.add("Bus", "C")
    network.add("Line", "L", bus0="B", bus1="C", s_nom=100.0)
    network.lines_t.p0 = loss(network, L=[150.0, 10.0])
    network.lines_t.p1 = -network.lines_t.p0
    got = evaluate(
        network,
        capture={"lost_load_t": loss(network, B=[0.0, 12.0])},
        ens_targets={None: {"cap_mwh": 20.0, "source": "ENS"}},
    )
    assert [(f["rule_id"], f["severity"]) for f in got["findings"]] == [
        ("branch_overload", "error"),
        ("lost_load", "warning"),
    ]
