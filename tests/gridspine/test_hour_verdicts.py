"""
Which hours the frequency check's summary counts as failing and which as not
judged (E3-09), by hand-made tables: ``frequency.hour_verdicts``.
"""

import math
from types import SimpleNamespace

import pandas as pd
import pytest

from gridspine.static import frequency as F

HOUR = (2030, 0)
AT = {"period": 2030, "hour": 0, "scenario": "seamless"}
EVENT = {**AT, "event": "E1", "ok": True, "binding": "rocof"}
BATTERY = {
    **AT,
    "unit": "B1",
    "kind": "gfm",
    "ok": True,
    "e_mwh": 2.0,
    "join_s": 10.0,
    "until_s": 20.0,
}
UPS = {
    **AT,
    "event": "E1",
    "ups": "U1",
    "energy_mwh": 0.5,
    "e_mwh": 1.0,
    "autonomy_ok": True,
}
FLOW = {**AT, "i4_viable": True}


def verdicts(scenarios=("seamless",), tie_open=(), plan=(HOUR,), **tables):
    columns = {
        "events": F.EVENT_COLUMNS,
        "bridge": F.BRIDGE_COLUMNS,
        "ups": F.UPS_COLUMNS,
        "losses": F.LOSSES_COLUMNS,
        "planned": F.PLANNED_COLUMNS,
    }
    tables = {"events": [EVENT], "losses": [FLOW], **tables}
    study = SimpleNamespace(
        **{
            k: pd.DataFrame(tables.get(k, []), columns=list(c))
            for k, c in columns.items()
        }
    )
    fails, open_ = F.hour_verdicts(study, plan, scenarios, tie_open)
    return {k for k, hours in fails.items() if HOUR in hours}, open_.get(HOUR)


def test_an_hour_whose_checks_all_pass_neither_fails_nor_is_left_open():
    assert verdicts(bridge=[BATTERY], ups=[UPS]) == (set(), None)


@pytest.mark.parametrize(
    "tables, kind",
    [
        ({"events": [{**EVENT, "ok": False}]}, "events"),
        ({"events": [{**EVENT, "event": "E4", "pickup_complete": False}]}, "events"),
        ({"bridge": [{**BATTERY, "pickup_complete": False}]}, "events"),
        ({"bridge": [{**BATTERY, "ok": False}]}, "energy"),
        ({"ups": [{**UPS, "energy_mwh": 1.2, "autonomy_ok": False}]}, "energy"),
        ({"planned": [{**AT, "scenario": "planned", "feasible": False}]}, "planned"),
    ],
)
def test_each_table_can_fail_the_hour(tables, kind):
    assert verdicts(**tables) == ({kind}, None)


@pytest.mark.parametrize(
    "tables, why",
    [
        ({"events": [{**EVENT, "ok": None}]}, "E1 has no result"),
        (
            {"bridge": [{**BATTERY, "ok": None, "e_mwh": math.nan}]},
            "the energy stored in B1 is not known",
        ),
        (
            {"bridge": [{**BATTERY, "ok": False, "e_mwh": math.nan}]},
            "the energy stored in B1 is not known",
        ),
        (
            {"bridge": [{**BATTERY, "ok": None}]},
            "the stored energy of B1 has no result",
        ),
        (
            {"bridge": [{**BATTERY, "join_s": 30.0}]},
            "the simulated time ends before the gensets have joined",
        ),
        (
            {"ups": [{**UPS, "e_mwh": math.nan, "autonomy_ok": False}]},
            "the energy stored in U1 is not known",
        ),
        (
            {"ups": [{**UPS, "autonomy_ok": False}]},
            "U1 is still on battery at the end of the simulated time",
        ),
        (
            {"ups": [{**UPS, "event": "E2", "energy_mwh": 1.2, "autonomy_ok": None}]},
            "what U1 did has no result",
        ),
        ({"events": []}, "the scenario seamless has no result"),
    ],
)
def test_an_hour_with_a_check_that_says_nothing_is_not_judged(tables, why):
    assert verdicts(**tables) == (set(), why)


@pytest.mark.parametrize("it_mw, fails", [(1.0, set()), (1.2, {"events"})])
def test_a_ups_above_its_rating_fails_the_hour_whatever_its_energy(it_mw, fails):
    ups = {**BATTERY, "unit": "U1", "kind": "ups", "it_mw": it_mw, "rating_mw": 1.0}
    assert verdicts(bridge=[ups]) == (fails, None)


def test_an_event_that_does_not_apply_leaves_nothing_open():
    assert verdicts(
        events=[{**EVENT, "ok": None, "binding": F.TIE_OPEN_NA}], tie_open=(HOUR,)
    ) == (set(), None)


@pytest.mark.parametrize("ok", [False, None])
def test_a_rerun_at_another_current_limit_decides_nothing(ok):
    assert verdicts(events=[EVENT, {**EVENT, "ok": ok, "i_max_pu": 1.2}]) == (
        set(),
        None,
    )
    assert verdicts(events=[{**EVENT, "i_max_pu": 1.2}]) == (
        set(),
        "the scenario seamless has no result",
    )


def test_a_failed_event_explains_its_own_ups_and_battery():
    failed = {**EVENT, "ok": False}
    assert verdicts(
        events=[failed],
        ups=[{**UPS, "energy_mwh": 1.2, "autonomy_ok": False}],
        bridge=[{**BATTERY, "join_s": 30.0}],
    ) == ({"events"}, None)


@pytest.mark.parametrize("scenario", ["seamless", "ups_bridged", "planned"])
def test_a_flow_that_does_not_hold_is_open_with_the_tie_closed_and_a_failure_with_it_open(
    scenario,
):
    """In every scenario, also one that studies no seamless event."""
    at = {"scenario": scenario}
    tables = {
        "events": [{**EVENT, **at}],
        "losses": [{**FLOW, "i4_viable": False, "i4_reason": "did not settle"}],
        "planned": [{**AT, **at, "feasible": True}] if scenario == "planned" else [],
    }
    assert verdicts((scenario,), **tables) == (
        set(),
        f"{F.NOT_VIABLE_CLOSED}: did not settle",
    )
    assert verdicts((scenario,), tie_open=(HOUR,), **tables)[0] == {"events"}


def test_a_scenario_or_an_hour_without_a_row_is_named():
    assert verdicts(("seamless", "planned")) == (
        set(),
        "the scenario planned has no result",
    )
    assert verdicts(events=[{**EVENT, "hour": 1}]) == (
        set(),
        "the scenario seamless has no result",
    )


def _start(*blocks, of, **row):
    """The rows of a start from a dead bus that reached ``blocks`` of ``of``."""
    row = {**EVENT, "scenario": "ups_bridged", "event": "E4", "blocks": of, **row}
    return verdicts(("ups_bridged",), events=[{**row, "block": b} for b in blocks])


def test_a_start_that_stops_before_the_last_block_of_the_hours_load_fails_the_hour():
    """Each block it reached holds the limits; the hour's load takes three."""
    assert _start(1, 2, 3, of=3) == (set(), None)
    assert _start(1, 2, of=3) == ({"events"}, None)
    assert _start(1, of=1) == (set(), None)


def test_a_start_with_two_values_for_its_blocks_is_open_however_many_it_reached():
    why = f"{F.NOT_JUDGED}: pickup blocks 2 and 3"
    assert _start(1, of=3, ok=None, binding=why) == (set(), why)


def test_an_hour_without_critical_load_has_nothing_to_start():
    assert _start(math.nan, of=math.nan, ok=None, binding=F.NO_CRITICAL_LOAD) == (
        set(),
        None,
    )
