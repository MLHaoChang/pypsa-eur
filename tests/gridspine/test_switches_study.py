"""
A campus study with switches: the critical hours, the sizing and the results
of a run (slice 3).
"""

import pandas as pd
import pytest

from gridspine.ranking.campus import campus_metrics, select_campus_hours
from gridspine.schema.contracts import ContractError
from tests.gridspine.test_switches_campus import (
    beside,
    interlocks_only,
    transfer_campus,
    two_bars,
)

#: MW of each unit in two hours. MV1 and MV2 hang on TR1, MV3 on TR2.
POWER = {
    "DC_LOAD": (-50.0, -20.0),
    "BESS1": (0.0, 0.0),
    "PV1": (15.0, 0.0),
    "GEN1": (0.0, 5.0),
    "DC_2": (-10.0, -4.0),
    "DC_4": (-2.0, -1.0),
}


def metrics(spec):
    units = spec["campus"]["units"]
    rows = [
        {"unit_id": u, "period": 2030, "hour": h, "p_mw": p, "status": 1}
        for u in units
        for h, p in enumerate(POWER[u])
    ]
    hourly = pd.DataFrame(rows)
    net = -hourly.groupby("hour")["p_mw"].sum()
    pcc = pd.DataFrame(
        {"period": 2030, "hour": net.index, "weight": 1.0, "import_mw": net.to_numpy()}
    )
    return campus_metrics(hourly, pcc, spec).loc[2030]


def groups(spec):
    found = metrics(spec)
    return {c: found[c].tolist() for c in found if c.startswith("trafo_")}


# --------------------------------------------------------------------------
# critical hours


def test_an_open_coupler_leaves_two_transformer_groups():
    # TR1: -50 + 15 = -35 and -20 + 5 = -15 MW; TR2: its own load
    assert groups(two_bars()) == {"trafo_TR1_mw": [35.0, 15.0], "trafo_TR2_mw": [10.0, 4.0]}


def test_a_closed_coupler_makes_one_group_of_the_two_transformers():
    assert groups(two_bars(normal_position="closed")) == {"trafo_TR1+TR2_mw": [45.0, 19.0]}


@pytest.mark.parametrize(
    "position, tr1, tr2",
    [("MV2", 37.0, 10.0), ("MV3", 35.0, 12.0), ("open", 35.0, 10.0)],
)
def test_the_load_of_a_transfer_switch_belongs_to_the_side_it_stands_on(position, tr1, tr2):
    found = groups(transfer_campus(position))
    assert (found["trafo_TR1_mw"][0], found["trafo_TR2_mw"][0]) == (tr1, tr2)


def test_a_load_without_supply_still_counts_in_the_consumption():
    """Its hour is selected, so that the study can fail there."""
    spec = transfer_campus("open")
    assert metrics(spec)["consumption_mw"].tolist() == [62.0, 25.0]
    selected = select_campus_hours(metrics(spec).set_index(
        pd.MultiIndex.from_product([[2030], [0, 1]], names=["period", "hour"])), k=1)
    assert "max_consumption_mw" in selected.set_index("hour").at[0, "reasons"]


def test_a_cable_beside_a_closed_coupler_is_no_way_of_its_own():
    """Both ends of the cable are one bus then, and nothing else changes."""
    spec = two_bars(normal_position="closed", from_bus="MV1", to_bus="MV2")
    assert groups(spec) == {"trafo_TR1_mw": [35.0, 15.0], "trafo_TR2_mw": [10.0, 4.0]}


def test_a_chain_of_closed_switches_is_one_bus():
    spec = two_bars(normal_position="closed")
    spec["campus"]["switches"]["BC-2"] = {
        "kind": "tie", "from_bus": "MV2", "to_bus": "MV3", "normal_position": "closed"}
    assert groups(spec) == {"trafo_TR1+TR2_mw": [45.0, 19.0]}


@pytest.mark.parametrize("spec", [beside(two_bars(), "switches"), beside(interlocks_only(), "interlocks")])
def test_the_critical_hours_refuse_a_block_beside_the_campus(spec):
    with pytest.raises(ContractError, match="beside “campus”"):
        metrics(spec)
