import pathlib
import sys

import pandas as pd
import pypsa
import pytest

BACKEND = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from services import validation_service as VS
from services.solver_service import SolverConfig


def _network(*, carrier="AC"):
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=2, freq="h"))
    n.add("Bus", "in", carrier=carrier)
    n.add("Bus", "out", carrier=carrier)
    n.add("Link", "tie", bus0="in", bus1="out", efficiency=1.4, p_nom=10)
    return n


def _same_carrier(n):
    return [
        i
        for i in VS.validate_for_run(n, SolverConfig())
        if i.code == "link_efficiency_invalid" and "same carrier" in i.message
    ]


def test_same_carrier_tie_above_one_is_refused_with_name_and_value():
    issues = _same_carrier(_network())
    assert len(issues) == 1
    assert issues[0].name == "tie"
    assert "tie" in issues[0].message and "1.4" in issues[0].message


def test_same_carrier_multiple_outputs_are_summed():
    n = _network()
    n.add("Bus", "out2", carrier="AC")
    n.links.loc["tie", "bus2"] = "out2"
    n.links.loc["tie", "efficiency"] = 0.6
    n.links.loc["tie", "efficiency2"] = 0.6
    assert _same_carrier(n)


def test_time_varying_efficiency_is_checked_at_each_snapshot():
    n = _network()
    n.links_t.efficiency["tie"] = [0.8, 1.4]
    assert _same_carrier(n)


def test_bidirectional_same_carrier_tie_is_still_bounded():
    n = _network()
    n.links.loc["tie", "p_min_pu"] = -1
    assert _same_carrier(n)


def test_bidirectional_lossy_same_carrier_tie_is_refused():
    n = _network()
    n.links.loc["tie", "efficiency"] = 0.8
    n.links.loc["tie", "p_min_pu"] = -1
    assert _same_carrier(n)


def test_bidirectional_lossless_same_carrier_tie_is_valid():
    n = _network()
    n.links.loc["tie", "efficiency"] = 1.0
    n.links.loc["tie", "p_min_pu"] = -1
    assert not _same_carrier(n)


def test_same_carrier_output_on_high_numbered_port_is_counted():
    n = _network()
    n.add("Bus", "out10", carrier="AC")
    n.links.loc["tie", "bus10"] = "out10"
    n.links.loc["tie", "efficiency"] = 0.6
    n.links.loc["tie", "efficiency10"] = 0.6
    assert _same_carrier(n)


def test_negative_same_carrier_inlet_port_is_not_counted_as_output():
    n = _network()
    n.add("Bus", "inlet", carrier="AC")
    n.links.loc["tie", "bus2"] = "inlet"
    n.links.loc["tie", "efficiency2"] = -0.5
    n.links.loc["tie", "efficiency"] = 0.8
    assert not _same_carrier(n)


def test_cross_carrier_conversions_remain_valid():
    n = _network()
    n.buses.loc["out", "carrier"] = "heat"
    assert not _same_carrier(n)


def test_existing_conversion_links_remain_valid():
    n = _network(carrier="hydrogen")
    n.buses.loc["out", "carrier"] = "AC"
    n.links.loc["tie", "efficiency"] = 3.5
    assert not _same_carrier(n)


@pytest.mark.parametrize(
    "source, target",
    [
        ("AC", "heat"),  # heat pump
        ("AC", "hydrogen"),  # electrolyser
        ("hydrogen", "AC"),  # fuel cell
        ("AC", "cooling"),  # chiller
    ],
)
def test_cross_carrier_converters_with_cop_above_one_remain_valid(source, target):
    n = _network(carrier=source)
    n.buses.loc["out", "carrier"] = target
    n.links.loc["tie", "efficiency"] = 3.5
    assert not _same_carrier(n)


def test_reverse_flow_constraint_applies_only_while_reverse_is_available():
    n = _network()
    n.links_t.p_min_pu["tie"] = [-1.0, 0.0]
    n.links_t.efficiency["tie"] = [1.0, 0.8]
    assert not _same_carrier(n)


def test_reverse_flow_accounts_for_an_extra_same_carrier_output():
    n = _network()
    n.add("Bus", "branch", carrier="AC")
    n.links.loc["tie", ["efficiency", "p_min_pu"]] = [1.0, -1.0]
    n.links.loc["tie", "bus2"] = "branch"
    n.links.loc["tie", "efficiency2"] = -0.2
    issues = _same_carrier(n)
    assert len(issues) == 1 and "1.2" in issues[0].message


def test_same_carrier_diagnostic_uses_the_reported_snapshots_value():
    n = _network()
    n.links_t.efficiency["tie"] = [1.2, 1.4]
    (issue,) = _same_carrier(n)
    assert "1.2" in issue.message and "2030-01-01 00:00:00" in issue.message


def test_forward_flow_constraint_applies_only_while_forward_is_available():
    n = _network()
    n.links.loc["tie", "p_min_pu"] = -1.0
    n.links_t.p_max_pu["tie"] = [0.0, 1.0]
    n.links_t.efficiency["tie"] = [1.2, 1.0]
    assert not _same_carrier(n)


@pytest.mark.parametrize(
    "path",
    ["create", "update", "bulk", "bulk_rows", "edit_card", "bulk_card", "assistant"],
)
@pytest.mark.parametrize("carrier", ["AC", "heat"])
def test_link_efficiency_at_edit_boundaries(install_network, path, carrier):
    from types import SimpleNamespace

    from fastapi import HTTPException

    from harness import edit_card
    from services import assistant_tools, network_bulk, network_crud
    from services.pypsa_service import PyPSAService

    n = _network()
    n.buses.loc["out", "carrier"] = carrier
    n.links.loc["tie", "efficiency"] = 0.9
    n.add("Generator", "supply", bus="in", p_nom=20)
    n.add("Load", "demand", bus="out", p_set=1)
    if path == "create":
        n.remove("Link", "tie")
    install_network(n)
    before = n.links.copy()
    carriers_before = n.carriers.copy()
    attrs = {"efficiency": 1.4}

    def edit():
        if path == "create":
            return network_crud._create_component(
                "Link",
                "links",
                "tie",
                {
                    **attrs,
                    "bus0": "in",
                    "bus1": "out",
                    "p_nom": 10,
                    "carrier": "new",
                },
            )
        if path == "update":
            return network_crud._update_component(
                "Link", "links", "tie", {**attrs, "carrier": "new"}
            )
        if path == "bulk_rows":
            return network_bulk.apply_bulk_update(
                {
                    "component_class": "Link",
                    "rows": [
                        {"name": "tie", "updates": {**attrs, "carrier": "new"}},
                    ],
                }
            )
        if path == "bulk":
            return network_bulk.apply_bulk_update(
                {
                    "component_class": "Link",
                    "names": ["tie"],
                    "updates": attrs,
                }
            )
        if path == "edit_card":
            return edit_card._update_component_preview(
                {"component_class": "Link", "name": "tie", "attrs": attrs}
            )
        if path == "bulk_card":
            return edit_card._bulk_preview(
                {"component_class": "Link", "names": ["tie"], "updates": attrs}
            )
        change = SimpleNamespace(
            component_class="Link", names=["tie"], attribute="efficiency", value=1.4
        )
        return assistant_tools._preview_candidate(
            PyPSAService.get_active_context(), [change]
        )

    if carrier == "AC":
        with pytest.raises(HTTPException) as refused:
            edit()
        detail = refused.value.detail
        assert detail["error_kind"] == (
            "change_preflight_failed"
            if path == "assistant"
            else "link_efficiency_invalid"
        )
        assert "tie" in detail["message"] and "1.4" in detail["message"]
        pd.testing.assert_frame_equal(n.links, before)
        pd.testing.assert_frame_equal(n.carriers, carriers_before)
    else:
        result = edit()
        if path == "assistant":
            candidate, diffs, _, validation = result
            assert candidate.network.links.at["tie", "efficiency"] == 1.4
            assert diffs[0]["after"] == 140.0
            assert validation["ok"]
            pd.testing.assert_frame_equal(n.links, before)
        elif path in {"edit_card", "bulk_card"}:
            assert any(
                row["field"] == "efficiency" and row["new"] == 1.4 for row in result
            )
            pd.testing.assert_frame_equal(n.links, before)
        else:
            assert n.links.at["tie", "efficiency"] == 1.4


def test_bulk_link_refusal_leaves_other_rows_and_lazy_columns_untouched(
    install_network,
):
    from fastapi import HTTPException

    from services.network_bulk import apply_bulk_update

    n = _network()
    n.links.at["tie", "efficiency"] = 0.9
    n.add("Link", "other", bus0="in", bus1="out", efficiency=0.9)
    install_network(n)
    before = n.links.copy()
    with pytest.raises(HTTPException) as refused:
        apply_bulk_update(
            {
                "component_class": "Link",
                "rows": [
                    {
                        "name": "other",
                        "updates": {"efficiency": 0.8, "eh_process": True},
                    },
                    {"name": "tie", "updates": {"efficiency": 1.4}},
                ],
            }
        )
    assert refused.value.detail["error_kind"] == "link_efficiency_invalid"
    pd.testing.assert_frame_equal(n.links, before)


def test_native_link_edits_can_repair_old_projects(install_network):
    from services.network_crud import _update_component
    from services.network_bulk import apply_bulk_update

    n = _network()
    n.add("Link", "other", bus0="in", bus1="out")
    install_network(n)
    _update_component("Link", "links", "tie", {"efficiency": 1.4, "p_nom": 20})
    apply_bulk_update(
        {"component_class": "Link", "names": ["tie"], "updates": {"p_nom": 30}}
    )
    _update_component("Link", "links", "other", {"efficiency": 0.9})
    _update_component("Link", "links", "tie", {"efficiency": 0.8})
    assert n.links.at["tie", "p_nom"] == 30
    assert n.links.at["tie", "efficiency"] == 0.8


def test_native_reconnect_checks_retained_time_series(install_network):
    from fastapi import HTTPException

    from services.network_crud import _update_component

    n = _network()
    n.buses.at["out", "carrier"] = "heat"
    n.add("Bus", "new", carrier="AC")
    n.links.at["tie", "efficiency"] = 0.9
    n.links_t.efficiency["tie"] = [0.8, 1.4]
    install_network(n)
    before = n.links.copy()
    profile = n.links_t.efficiency.copy()
    with pytest.raises(HTTPException) as refused:
        _update_component("Link", "links", "tie", {"bus1": "new"})
    assert refused.value.detail["error_kind"] == "link_efficiency_invalid"
    assert "2030-01-01 01:00:00" in refused.value.detail["message"]
    pd.testing.assert_frame_equal(n.links, before)
    pd.testing.assert_frame_equal(n.links_t.efficiency, profile)


def test_refused_create_does_not_register_a_new_port_in_shared_defaults(
    install_network,
):
    from itertools import count

    from fastapi import HTTPException

    from services.network_crud import _create_component

    n = pypsa.Network()
    n.add("Bus", ["in", "out", "branch"], carrier="AC")
    install_network(n)
    before = n.links.copy()
    defaults = n.components.links.defaults.copy()
    port = next(number for number in count(10) if f"bus{number}" not in defaults.index)

    with pytest.raises(HTTPException) as refused:
        _create_component(
            "Link",
            "links",
            "tie",
            {
                "bus0": "in",
                "bus1": "out",
                "efficiency": 0.6,
                f"bus{port}": "branch",
                f"efficiency{port}": 0.8,
            },
        )
    assert refused.value.detail["error_kind"] == "link_efficiency_invalid"
    assert "1.4" in refused.value.detail["message"]
    pd.testing.assert_frame_equal(n.links, before)
    pd.testing.assert_frame_equal(n.components.links.defaults, defaults)


@pytest.mark.parametrize("path", ["update", "bulk"])
def test_reconnect_compares_numeric_looking_bus_names_exactly(install_network, path):
    from fastapi import HTTPException

    from services import network_bulk, network_crud

    n = pypsa.Network()
    n.add("Bus", "in", carrier="AC")
    n.add("Bus", "1", carrier="heat")
    n.add("Bus", "01", carrier="AC")
    n.add("Link", "tie", bus0="in", bus1="1", efficiency=1.4)
    install_network(n)
    before = n.links.copy()

    with pytest.raises(HTTPException) as refused:
        if path == "update":
            network_crud._update_component("Link", "links", "tie", {"bus1": "01"})
        else:
            network_bulk.apply_bulk_update(
                {
                    "component_class": "Link",
                    "names": ["tie"],
                    "updates": {"bus1": "01"},
                }
            )
    assert refused.value.detail["error_kind"] == "link_efficiency_invalid"
    pd.testing.assert_frame_equal(n.links, before)


@pytest.mark.parametrize("port", ["bus0", "bus1"])
@pytest.mark.parametrize("carrier", ["AC", "heat"])
def test_link_validation_uses_exact_bus_identifiers(port, carrier):
    n = _network()
    n.add("Bus", "end", carrier="heat" if carrier == "AC" else "AC")
    n.add("Bus", " end", carrier=carrier)
    n.links.at["tie", port] = " end"

    assert bool(_same_carrier(n)) == (carrier == "AC")


def test_native_reconnect_refuses_exact_whitespace_prefixed_ac_bus(install_network):
    from fastapi import HTTPException

    from services.network_crud import _update_component

    n = _network()
    n.buses.at["out", "carrier"] = "heat"
    n.add("Bus", "end", carrier="heat")
    n.add("Bus", " end", carrier="AC")
    install_network(n)
    before = n.links.copy()

    with pytest.raises(HTTPException) as refused:
        _update_component("Link", "links", "tie", {"bus1": " end"})

    assert refused.value.detail["error_kind"] == "link_efficiency_invalid"
    assert "1.4" in refused.value.detail["message"]
    pd.testing.assert_frame_equal(n.links, before)
