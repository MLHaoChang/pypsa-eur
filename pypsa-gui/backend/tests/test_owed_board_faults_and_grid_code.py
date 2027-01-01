# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Regression coverage for lost supply paths and the selected bay voltage rule."""

from dataclasses import replace

import pandas as pd
import pytest
import yaml

from project_templates.eh_templates import BUILDERS
from services import campus_electrical_service as ce
from services import campus_grid_code_service as codes
from services.adequacy import board_faults as B
from tests.test_adequacy_board_faults import board, parts_of
from tests.test_campus_electrical_service import hub, user_and_db  # noqa: F401


def test_a_cut_path_loses_power_even_when_the_same_source_still_reaches_the_load():
    # The one source has 8 MW. Two parallel feeders deliver 2 + 3 = 5 MW
    # against the same 7 MW dual-fed load. Opening one leaves only 2 MW.
    # The 2 MW feeder enters the source as drawn and carries power in reverse.
    layout = B.Layout(
        {"source": ("s",), "load_board": ("a", "b")},
        (
            B.Connection("generator", "s"),
            B.Connection("reverse", "a"),
            B.Connection("reverse", "s"),
            B.Connection("forward", "s"),
            B.Connection("forward", "b"),
            B.Connection("load", "a"),
            B.Connection("load", "b"),
        ),
        frozenset({"generator"}),
        frozenset({"load"}),
        both_ways=frozenset({"reverse"}),
        power={"generator": 8.0, "reverse": 4.0, "forward": 3.0},
        back={"reverse": 2.0},
        needs={"load": 7.0},
    )
    opened = B.Connection("forward", "b")
    assert (
        layout._feeding("load", opened=opened)
        == layout._feeding("load")
        == {"generator"}
    )
    assert layout._flow(("load",)) == 5.0
    assert layout._flow(("load",), opened=opened) == 2.0
    assert "load" not in layout.kept(opened=opened)
    assert "load" in replace(layout, needs={}).kept(opened=opened)


def test_an_off_feeder_keeps_its_breakers_but_adds_no_power_to_the_hospital():
    network = BUILDERS["eh_microgrid"]()
    network.links.at["hospital_feeder", "active"] = False
    network.add("Link", "emergency_feeder", bus0="island", bus1="hospital", p_nom=1.0)
    layout = B.layout_of(
        network,
        outside={"mainland"},
        loads=["hospital_load"],
        peaks_mw={"hospital_load": 2.0},
    )
    feeder = "links/hospital_feeder"
    load = "loads/hospital_load"
    assert feeder in layout.off
    assert B.Connection(feeder, "island") in layout.connections
    assert B.Connection(feeder, "hospital") in layout.connections
    # The live feeder gives 1 MW against 2 MW demand. The switched-off
    # 10 MW feeder gives 0 MW. Turning it on would supply the full 2 MW.
    assert layout._flow((load,)) == 1.0
    assert not layout.carries((load,))
    network.links.at["hospital_feeder", "active"] = True
    energised = B.layout_of(
        network,
        outside={"mainland"},
        loads=["hospital_load"],
        peaks_mw={"hospital_load": 2.0},
    )
    assert energised._flow((load,)) == 2.0

    # Two feeder breakers and one load breaker on the hospital board.
    # Each contributes 87/650 bus-fault hours plus 5.2/1000 breaker-fault hours.
    hospital = parts_of(layout)[B.SECTION, "hospital"]
    assert (hospital.connections, hospital.share) == (3, 1)
    assert hospital.hours == pytest.approx(3 * (87 / 650 + 5.2 / 1000))


def test_a_fault_on_another_board_leaves_the_healthy_coupler_carrying_power():
    local = board()
    layout = replace(
        local,
        boards={**local.boards, "b": ("b", "b (2)")},
        connections=(
            *local.connections,
            B.Connection("g3", "b (2)"),
            B.Connection("tie", "b"),
            B.Connection("tie", "a"),
        ),
        sources=local.sources | {"g3"},
        power={"g1": 2.0, "g2": 4.0, "g3": 3.0, "tie": 1.0},
        needs={"load": 6.0},
    )
    # Losing both sections of b removes its 1 MW tie. The two live sources
    # still give 2 + 4 = 6 MW over a's closed coupler against 6 MW demand.
    assert layout._flow(("load",), lost=("b", "b (2)")) == 6.0
    assert layout.carries(("load",), lost=("b", "b (2)"))
    # Losing the far section of a opens that coupler, leaving 2 + 1 = 3 MW.
    assert layout._flow(("load",), lost=("a (2)",)) == 3.0
    assert not layout.carries(("load",), lost=("a (2)",))


def test_the_bay_note_uses_the_project_voltage_or_the_assumed_band(hub):  # noqa: F811
    ce.draft(hub)
    name = "own_bay_voltage"
    profile = codes.new_draft(hub, name)["profile"]
    profile["campus_voltage"].update(v_min=0.85, clause="Synthetic campus voltage band")
    codes.save_draft(hub, name, yaml.safe_dump(profile, sort_keys=False))
    codes.publish(hub, name)

    settings = {"k": 1, "invest": False, "n_minus_1": False, "margin": 0.0}
    ratings = ce.campus_dir(hub) / "run" / ce.cs.SWITCHGEAR_RATING_CSV
    # A 40 MW load at PF 0.95 draws 1,215 A at 20 kV, below 1,250 A.
    # At 0.85 pu it draws 1,430 A and at 0.9 pu it draws 1,351 A.
    ce.run(hub, {**settings, "profile": name})
    own = pd.read_csv(ratings).set_index("bus").at["MV", "bays_note"]
    assert "“DC_LOAD” can take 1,430 A at the lowest allowed voltage (0.85 pu)" in own
    ce.run(hub, settings)
    default = pd.read_csv(ratings).set_index("bus").at["MV", "bays_note"]
    assert (
        "“DC_LOAD” can take 1,351 A at the lowest allowed voltage (0.9 pu)" in default
    )
