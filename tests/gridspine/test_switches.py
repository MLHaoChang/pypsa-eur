"""
Switches between campus buses: the data, its refusals and the positions.

Three things are held here, before any campus file can carry a switch:
* the checks on the ``switches`` and ``interlocks`` blocks, each refusal
  naming the switch and the field;
* the chance that a switch does not operate, against figures worked by hand
  and against the same formula in 60-digit decimal arithmetic;
* the positions the interlocks allow, against a plain search over all of them.
"""

import ast
import copy
import itertools
import math
from decimal import Decimal, localcontext
from pathlib import Path

import pytest

from gridspine.schema import switches as S
from gridspine.schema.contracts import ContractError

BUSES = {
    "PCC": 110.0,
    "PCC-M": 20.0,
    "MV-A": 20.0,
    "MV-B": 20.0,
    "LV-1": 0.4,
    "LV-A": 0.4,
    "LV-B": 0.4,
}
BRANCHES = ("T1", "T2", "C1")


def t(v, source="datasheet"):
    return {"value": v, "source": source}


def tie(**kw):
    return {
        "kind": "bus_coupler",
        "from_bus": "MV-A",
        "to_bus": "MV-B",
        "normal_position": "open",
        **kw,
    }


def transfer(**kw):
    return {
        "kind": "transfer_switch",
        "load_bus": "LV-1",
        "source_buses": ["LV-A", "LV-B"],
        "normal_position": "LV-A",
        **kw,
    }


def check(switches, interlocks=None, buses=BUSES, branches=BRANCHES, others=("LOAD1",)):
    return S.check_switching(
        switches,
        interlocks,
        buses=buses,
        branches=branches,
        others=others,
        campus_name="SITE-7",
    )


def one(spec):
    return check({"BC-20": spec}).switches["BC-20"]


def refused(*words, **kw):
    """The refusal of ``check(**kw)``; every word must be in it, and it stays short."""
    with pytest.raises(ContractError) as e:
        check(**kw)
    msg = str(e.value)
    for w in words:
        assert w in msg, (w, msg)
    assert len(msg) < 600
    return msg


# --------------------------------------------------------------------------
# the data
# --------------------------------------------------------------------------


def test_a_switch_with_only_its_required_fields_is_remote_with_library_values_marked_assumed():
    row = one(tie())
    assert (row["kind"], row["from_bus"], row["to_bus"], row["normal_position"]) == (
        "bus_coupler",
        "MV-A",
        "MV-B",
        "open",
    )
    assert row["control"] == "remote" and row["control_assumed"] is True
    for field, value in (
        ("switching_time_s", 0.1),
        ("failure_rate_per_year", 0.0036),
        ("repair_time_h", 83.0),
        ("monitored_share", 0.0),
    ):
        assert (
            row[field]["value"] == value
            and row[field]["source"] == "assumed"
            and row[field]["note"]
        )


def test_what_has_no_library_value_stays_missing_and_never_reads_as_zero():
    row = one(tie())
    for field in (
        "test_interval_years",
        "failure_on_demand",
        "i_rated_ka",
        "ik_rated_ka",
        "manual_minutes",
        "sync_check",
        "control_group",
    ):
        assert field in row and row[field] is None


def test_the_assumed_remote_time_says_what_it_stands_for_and_an_entered_one_does_not():
    assert one(tie())["switching_time_s"]["note"] == (
        "assumed: automatic scheme with fast transfer; where a person switches from a control room, enter that time"
    )
    assert one(tie(switching_time_s=t(90, "measured")))["switching_time_s"] == {
        "value": 90.0,
        "source": "measured",
        "note": "",
    }


def test_a_sync_check_and_a_control_group_are_kept_as_entered():
    row = one(tie(sync_check=True, control_group="SCHEME-1-AB"))
    assert row["sync_check"] is True and row["control_group"] == "SCHEME-1-AB"
    assert one(tie(sync_check=False))["sync_check"] is False


def test_a_name_may_have_twelve_characters():
    assert set(check({"COUPLER-20-A": tie()}).switches) == {"COUPLER-20-A"}


def test_an_entered_control_is_not_marked_as_assumed():
    assert one(tie(control="remote"))["control_assumed"] is False


def test_a_manual_switch_keeps_its_minutes_and_has_no_seconds():
    row = one(tie(control="manual", manual_minutes=t(30)))
    assert row["manual_minutes"]["value"] == 30.0 and row["switching_time_s"] is None
    assert S.switching_time_h(row) == 0.5


def test_a_manual_and_a_remote_switch_with_the_same_time_give_the_same_hours():
    manual = one(tie(control="manual", manual_minutes=t(2)))
    remote = one(tie(switching_time_s=t(120)))
    assert S.switching_time_h(manual) == pytest.approx(
        S.switching_time_h(remote), rel=1e-15
    )
    assert S.switching_time_h(one(tie())) == pytest.approx(0.1 / 3600, rel=1e-15)


@pytest.mark.parametrize(
    "spec, carried",
    [
        (tie(), False),
        (transfer(), True),
        (
            transfer(
                load_bus="PCC-M", source_buses=["MV-A", "MV-B"], normal_position="MV-A"
            ),
            True,
        ),
        (tie(kind="tie", from_bus="LV-A", to_bus="LV-B"), True),
    ],
)
def test_breaker_figures_carried_over_to_low_voltage_and_transfer_switches_say_so(
    spec, carried
):
    row = one(spec)
    for field in ("failure_rate_per_year", "repair_time_h"):
        assert "medium-voltage" in row[field]["note"]
        assert ("carried over" in row[field]["note"]) is carried


def test_the_carried_over_note_names_the_kind_and_stays_on_the_breaker_figures():
    low, moved = one(tie(kind="tie", from_bus="LV-A", to_bus="LV-B")), one(transfer())
    assert low["repair_time_h"]["note"].endswith("this low-voltage switch")
    assert moved["repair_time_h"]["note"].endswith("this transfer switch")
    for field in ("switching_time_s", "monitored_share"):
        assert "carried over" not in low[field]["note"]


@pytest.mark.parametrize("kv, carried", [(1.0, True), (1.1, False)])
def test_low_voltage_ends_at_one_kilovolt(kv, carried):
    row = check({"BC-20": tie()}, buses={"MV-A": kv, "MV-B": kv}).switches["BC-20"]
    assert ("carried over" in row["repair_time_h"]["note"]) is carried


@pytest.mark.parametrize("n, more", [(4, False), (5, True)])
def test_unknown_fields_are_all_named_or_marked_as_cut(n, more):
    msg = refused("k3", switches={"BC-20": tie(**{f"k{i}": 1 for i in range(n)})})
    assert ("..." in msg) is more


def test_the_library_failure_data_are_those_of_the_reliability_library():
    path = Path(__file__).parents[2] / "pypsa-gui/backend/services/adequacy/bop.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    assigned = {
        n.targets[0].id if isinstance(n, ast.Assign) else n.target.id: n.value
        for n in tree.body
        if (isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name))
        or (isinstance(n, ast.AnnAssign) and n.value is not None)
    }
    library = dict(
        zip(
            (k.value for k in assigned["BOP_LIBRARY"].keys),
            assigned["BOP_LIBRARY"].values,
        )
    )
    rate, repair = (a.value for a in library["mv_switchgear"].args[1:3])
    assert (S.LIBRARY["failure_rate_per_year"], S.LIBRARY["repair_time_h"]) == (
        rate,
        repair,
    )
    assert S.ASSUMED_FAILURE_ON_DEMAND == assigned["PROTECTION_FAIL_TO_TRIP_PROB"].value


def test_the_input_is_left_as_it_was():
    spec, locks = (
        {"BC-20": tie(i_rated_ka=t(2.0))},
        {"L1": {"members": ["T1", "BC-20"], "max_closed": 1}},
    )
    before = copy.deepcopy((spec, locks))
    check(spec, locks)
    assert (spec, locks) == before


def test_no_switches_and_no_interlocks_give_an_empty_set():
    s = check(None, None)
    assert s.switches == {} and s.interlocks == {}
    assert S.allowed_positions(s) == [({}, 0)]


def test_a_bus_written_as_a_number_is_read_like_everywhere_else_in_the_file():
    buses = {"1": 20.0, "2": 20.0}
    row = check({"BC": tie(from_bus=1, to_bus=2)}, buses=buses).switches["BC"]
    assert (row["from_bus"], row["to_bus"]) == ("1", "2")


def test_a_bus_written_as_true_is_refused_even_when_a_bus_has_that_name():
    refused(
        "BC-20",
        "to_bus",
        buses={**BUSES, "True": 20.0},
        switches={"BC-20": tie(to_bus=True)},
    )


# --------------------------------------------------------------------------
# refusals
# --------------------------------------------------------------------------

BAD_TIE = [
    (dict(colour="red"), "colour"),
    (dict(kind="fuse"), "kind"),
    (dict(kind=True), "kind"),
    (dict(kind=["tie"]), "kind"),
    (dict(from_bus="NOPE"), "from_bus"),
    (dict(to_bus=True), "to_bus"),
    (dict(to_bus=None), "to_bus"),
    (dict(to_bus=10**5000), "to_bus"),
    (dict(to_bus="MV-A"), "to_bus"),
    (dict(to_bus="LV-1"), "voltage"),
    (dict(normal_position=False), "normal_position"),
    (dict(normal_position="MV-A"), "normal_position"),
    (dict(normal_position=["open"]), "normal_position"),
    (dict(control=True), "control"),
    (dict(control="auto"), "control"),
    (dict(control=None), "control"),
    (dict(control="manual"), "manual_minutes"),
    (dict(control="manual", manual_minutes=t(0)), "manual_minutes"),
    (dict(manual_minutes=t(5)), "manual_minutes"),
    (
        dict(control="manual", manual_minutes=t(5), switching_time_s=t(1)),
        "switching_time_s",
    ),
    (dict(switching_time_s=t(0)), "switching_time_s"),
    (dict(failure_rate_per_year=t(-0.1)), "failure_rate_per_year"),
    (dict(failure_rate_per_year=0.1), "failure_rate_per_year"),
    (dict(failure_rate_per_year={"value": 0.1}), "failure_rate_per_year"),
    (dict(failure_rate_per_year=t(0.1, "guess")), "failure_rate_per_year"),
    (dict(failure_rate_per_year=t(0.1, ["measured"])), "failure_rate_per_year"),
    (dict(failure_rate_per_year={**t(0.1), "note": "x"}), "failure_rate_per_year"),
    (dict(failure_rate_per_year=t(math.nan)), "failure_rate_per_year"),
    (dict(failure_rate_per_year=t(math.inf)), "failure_rate_per_year"),
    (dict(failure_rate_per_year=t(True)), "failure_rate_per_year"),
    (dict(failure_rate_per_year=t("0.1")), "failure_rate_per_year"),
    (dict(failure_rate_per_year=t(10**5000)), "failure_rate_per_year"),
    (dict(failure_rate_per_year=t(1e-10)), "failure_rate_per_year"),
    (dict(repair_time_h=t(0)), "repair_time_h"),
    (dict(test_interval_years=t(0)), "test_interval_years"),
    (dict(test_interval_years=None), "test_interval_years"),
    (dict(monitored_share=t(1.01)), "monitored_share"),
    (dict(failure_on_demand=t(1.01)), "failure_on_demand"),
    (dict(i_rated_ka=t(0)), "i_rated_ka"),
    (dict(ik_rated_ka=t(-1)), "ik_rated_ka"),
    (dict(sync_check="yes"), "sync_check"),
    (dict(sync_check=1), "sync_check"),
    (dict(control_group=True), "control_group"),
    (dict(control_group="A B"), "control_group"),
    (dict(control_group=""), "control_group"),
    (dict(load_bus="LV-1"), "load_bus"),
]


@pytest.mark.parametrize(
    "bad, field", BAD_TIE, ids=[f"{i}-{f}" for i, (_, f) in enumerate(BAD_TIE)]
)
def test_a_bad_field_is_refused_naming_the_switch_and_the_field(bad, field):
    refused("BC-20", field, switches={"BC-20": tie(**bad)})


@pytest.mark.parametrize("missing", ["kind", "from_bus", "to_bus", "normal_position"])
def test_a_missing_required_field_is_refused(missing):
    spec = tie()
    del spec[missing]
    refused("BC-20", missing, switches={"BC-20": spec})


@pytest.mark.parametrize(
    "bad, field",
    [
        (dict(source_buses=["LV-A"]), "source_buses"),
        (dict(source_buses=["LV-A", "LV-A"]), "source_buses"),
        (dict(source_buses=["LV-A", "LV-1"]), "source_buses"),
        (dict(source_buses=["LV-A", "LV-B", "MV-A"]), "source_buses"),
        (dict(source_buses="LV-A"), "source_buses"),
        (dict(source_buses={"LV-A": 1, "LV-B": 1}), "source_buses"),
        (dict(source_buses=["LV-A", "NOPE"]), "source_buses"),
        (dict(source_buses=["LV-A", ["LV-B"]]), "source_buses"),
        (dict(source_buses=["LV-A", "MV-B"]), "voltage"),
        (dict(load_bus="NOPE"), "load_bus"),
        (dict(load_bus="MV-A"), "voltage"),
        (dict(normal_position="closed"), "normal_position"),
        (dict(normal_position="LV-1"), "normal_position"),
        (dict(from_bus="LV-A"), "from_bus"),
    ],
)
def test_a_bad_transfer_switch_is_refused(bad, field):
    refused("TS-1", field, switches={"TS-1": transfer(**bad)})


def test_a_source_bus_named_open_is_refused_since_it_would_read_as_a_position():
    refused(
        "TS-1",
        "open",
        buses={**BUSES, "open": 0.4},
        switches={
            "TS-1": transfer(source_buses=["open", "LV-B"], normal_position="LV-B")
        },
    )


def test_a_test_interval_and_an_own_chance_together_are_refused_by_name():
    refused(
        "BC-20",
        "test_interval_years",
        "failure_on_demand",
        switches={"BC-20": tie(test_interval_years=t(1), failure_on_demand=t(0.02))},
    )


@pytest.mark.parametrize(
    "field, top",
    [
        ("switching_time_s", 3600),
        ("failure_rate_per_year", 100),
        ("repair_time_h", 87600),
        ("test_interval_years", 100),
        ("i_rated_ka", 1000),
        ("ik_rated_ka", 1000),
    ],
)
def test_every_number_has_an_upper_bound(field, top):
    assert one(tie(**{field: t(top)}))[field]["value"] == top
    refused("BC-20", field, switches={"BC-20": tie(**{field: t(top * 1.001)})})


def test_manual_minutes_have_an_upper_bound():
    assert (
        S.switching_time_h(one(tie(control="manual", manual_minutes=t(10080)))) == 168
    )
    refused(
        "manual_minutes",
        switches={"BC-20": tie(control="manual", manual_minutes=t(10081))},
    )


@pytest.mark.parametrize(
    "name", ["T1", "LOAD1", "GRID", "TOO-LONG-NAME", "A B", "", True, 5, "TS-1~1"]
)
def test_a_bad_or_taken_switch_name_is_refused(name):
    refused("switches", switches={name: tie()}, others=("LOAD1", "GRID"))


@pytest.mark.parametrize("key", ["switches", "interlocks"])
@pytest.mark.parametrize("bad", [[], "x", 0, False])
def test_a_block_that_is_not_a_mapping_is_refused_even_when_it_is_empty(key, bad):
    refused(key, "mapping", **{"switches": None, key: bad})


def test_a_switch_that_is_not_a_mapping_is_refused():
    refused("BC-20", "mapping", switches={"BC-20": ["tie"]})


def test_a_refusal_never_repeats_a_long_input():
    refused("BC-20", switches={"BC-20": tie(kind="x" * 10_000)})
    refused("BC-20", switches={"BC-20": tie(**{"y" * 10_000: 1})})
    refused("BC-20", switches={"BC-20": tie(**{f"k{i}": 1 for i in range(5000)})})
    refused("switches", switches={"z" * 10_000: tie()})
    refused(
        "L1",
        switches={"BC-20": tie()},
        interlocks={"L1": {"members": ["BC-20", "q" * 10_000], "max_closed": 1}},
    )
    refused("BC-20", switches={"BC-20": {1: 2, "a": 3, None: 4, **tie()}})


def test_the_counts_are_limited_before_the_entries_are_read():
    many = {f"S{i}": tie() for i in range(64)}
    assert len(check(many).switches) == 64
    refused("64", "65", switches={**{f"S{i}": "junk" for i in range(65)}})
    locks = {f"L{i}": {"members": ["T1", "T2"], "max_closed": 2 - 1} for i in range(32)}
    ok = {f"L{i}": {"members": ["S1", "S2"], "max_closed": 1} for i in range(32)}
    assert len(check(many, ok).interlocks) == 32
    refused("32", "33", switches=many, interlocks={**locks, "L32": "junk"})
    members = [f"S{i}" for i in range(33)]
    assert (
        len(
            check(many, {"L": {"members": members[:32], "max_closed": 1}}).interlocks[
                "L"
            ]["members"]
        )
        == 32
    )
    refused(
        "L",
        "32",
        "33",
        switches=many,
        interlocks={"L": {"members": members, "max_closed": 1}},
    )


# --------------------------------------------------------------------------
# interlocks
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "lock, word",
    [
        ("x", "mapping"),
        ({"members": ["T1", "BC-20"]}, "max_closed"),
        ({"max_closed": 1}, "members"),
        ({"members": ["T1", "BC-20"], "max_closed": 1, "why": 1}, "why"),
        ({"members": "T1", "max_closed": 1}, "members"),
        ({"members": ["T1"], "max_closed": 1}, "members"),
        ({"members": ["T1", "T1"], "max_closed": 1}, "twice"),
        ({"members": {"T1": 1, "T2": 1}, "max_closed": 1}, "members"),
        ({"members": ["T1", "NOPE"], "max_closed": 1}, "NOPE"),
        ({"members": ["T1", "LOAD1"], "max_closed": 1}, "LOAD1"),
        ({"members": ["T1", True], "max_closed": 1}, "True"),
        ({"members": ["T1", ["T2"]], "max_closed": 1}, "T2"),
        ({"members": ["T1", "BC-20"], "max_closed": 0}, "max_closed"),
        ({"members": ["T1", "BC-20"], "max_closed": 2}, "max_closed"),
        ({"members": ["T1", "BC-20"], "max_closed": True}, "max_closed"),
        ({"members": ["T1", "BC-20", "T2"], "max_closed": 2.0}, "max_closed"),
    ],
)
def test_a_bad_interlock_is_refused_by_name(lock, word):
    refused("L1", word, switches={"BC-20": tie()}, interlocks={"L1": lock})


@pytest.mark.parametrize("name", ["T1", "BC-20", "LOAD1", "A B", "TOO-LONG-NAME", 7])
def test_a_bad_or_taken_interlock_name_is_refused(name):
    refused(
        "interlocks",
        switches={"BC-20": tie()},
        interlocks={name: {"members": ["T1", "BC-20"], "max_closed": 1}},
    )


MAIN_TIE = {"MAIN-TIE": {"members": ["T1", "T2", "BC-20"], "max_closed": 2}}


def test_a_normal_position_that_breaks_an_interlock_is_refused_naming_it_and_its_members():
    refused(
        "MAIN-TIE",
        "T1",
        "T2",
        "BC-20",
        switches={"BC-20": tie(normal_position="closed")},
        interlocks=MAIN_TIE,
    )


def test_two_incomers_and_the_coupler_are_never_all_closed():
    s = check({"BC-20": tie()}, MAIN_TIE)
    assert S.interlocks_hold(s, {"BC-20": "open"})
    assert not S.interlocks_hold(s, {"BC-20": "closed"})
    assert S.allowed_positions(s) == [({"BC-20": "open"}, 0)]


def test_an_element_that_is_out_counts_as_open():
    s = check({"BC-20": tie()}, MAIN_TIE)
    assert S.interlocks_hold(s, {"BC-20": "closed"}, out=("T1",))
    assert S.allowed_positions(s, out=("T1",)) == [
        ({"BC-20": "open"}, 0),
        ({"BC-20": "closed"}, 1),
    ]


def test_a_switch_that_is_out_is_open_and_is_not_operated():
    s = check({"BC-20": tie(normal_position="closed"), "TS-1": transfer()})
    got = S.allowed_positions(s, out=("BC-20",))
    assert {p["BC-20"] for p, _ in got} == {"open"}
    assert got[0] == ({"BC-20": "open", "TS-1": "LV-A"}, 0)
    locked = check(
        {"BC-20": tie()}, {"L": {"members": ["T1", "BC-20"], "max_closed": 1}}
    )
    assert S.interlocks_hold(locked, {"BC-20": "closed"}, out=("BC-20",))


def test_a_healthy_transformer_is_never_opened_to_make_a_position_legal():
    """
    The only way to close the coupler would be to open T1 or T2. Neither
    is offered: a position names switches, and the closed coupler is absent.
    """
    s = check({"BC-20": tie()}, MAIN_TIE)
    for position, _ in S.allowed_positions(s):
        assert set(position) == {"BC-20"} and position["BC-20"] == "open"
    with pytest.raises(ContractError, match="T1"):
        S.interlocks_hold(s, {"BC-20": "closed", "T1": "open"})


@pytest.mark.parametrize(
    "position",
    [
        {},
        {"BC-20": "ajar"},
        {"BC-20": True},
        {"BC-20": ["open"]},
        {"BC-20": "open", "X": "open"},
    ],
)
def test_a_position_that_is_not_one_of_this_campus_is_refused(position):
    with pytest.raises(ContractError):
        S.interlocks_hold(check({"BC-20": tie()}), position)


def test_an_unknown_name_that_is_out_is_refused_and_never_ignored():
    s = check({"BC-20": tie()})
    for fn in (
        lambda: S.allowed_positions(s, out=("T9",)),
        lambda: S.interlocks_hold(s, {"BC-20": "open"}, out=("T9",)),
    ):
        with pytest.raises(ContractError, match="T9"):
            fn()
    with pytest.raises(ContractError, match="list"):
        S.allowed_positions(s, out="T1")


# --------------------------------------------------------------------------
# positions
# --------------------------------------------------------------------------


def _brute(s, out=(), max_operations=None):
    names = sorted(s.switches)
    found = {}
    for combo in itertools.product(*(S.positions_of(s.switches[n]) for n in names)):
        p = dict(zip(names, combo))
        if any(p[n] != "open" for n in names if n in out):
            continue
        ops = sum(
            p[n] != s.switches[n]["normal_position"] for n in names if n not in out
        )
        closed = {n for n in names if p[n] != "open"} | (set(BRANCHES) - set(out))
        if all(
            len(closed & set(k["members"])) <= k["max_closed"]
            for k in s.interlocks.values()
        ) and (max_operations is None or ops <= max_operations):
            found[tuple(combo)] = ops
    return found


@pytest.mark.parametrize("out", [(), ("T1",), ("S2",), ("TS-1", "C1")])
@pytest.mark.parametrize("ops", [None, 0, 1, 2])
def test_the_allowed_positions_are_those_of_a_plain_search(out, ops):
    s = check(
        {
            "S1": tie(),
            "S2": tie(normal_position="closed"),
            "TS-1": transfer(),
            "S3": tie(kind="tie"),
        },
        {
            "L1": {"members": ["S1", "S2", "S3"], "max_closed": 1},
            "L2": {"members": ["T1", "TS-1", "S3"], "max_closed": 2},
        },
    )
    got = S.allowed_positions(s, out=out, max_operations=ops)
    assert {tuple(p[n] for n in sorted(p)): k for p, k in got} == _brute(s, out, ops)
    assert len(got) == len(_brute(s, out, ops))
    assert [k for _, k in got] == sorted(k for _, k in got)


@pytest.mark.parametrize("ops", [None, 0, 1])
@pytest.mark.parametrize("most_closed", [(1, 3, 1), (2, 3, 2), (2, 3, 1)])
def test_the_positions_with_one_element_out_are_those_of_a_search_for_each(
    ops, most_closed
):
    """Also with one element in two interlocks, and one alone in its own."""
    members = (["S1", "S2", "T1"], ["S2", "TS-1", "T1", "C1"], ["S1", "S3", "T2"])
    s = check(
        {"S1": tie(), "S2": tie(), "TS-1": transfer(), "S3": tie(kind="tie")},
        {
            f"L{i}": {"members": m, "max_closed": k}
            for i, (m, k) in enumerate(zip(members, most_closed))
        },
    )
    want = [(p, None) for p, _ in S.allowed_positions(s, max_operations=ops)]
    normal = list(want)
    for x in ("C1", "T1", "T2"):
        got = S.allowed_positions(s, out=[x], max_operations=ops)
        want += [(p, x) for p, _ in got if (p, None) not in normal]
    assert S.positions_with_one_out(s, len(want), ops) == (want, len(want))
    assert S.positions_with_one_out(s, len(want) - 1, ops) == ([], len(want))
    assert len(want) > len(normal) or ops == 0


def test_the_combinations_are_tried_once_for_all_elements(monkeypatch):
    """Not once for each element that an interlock names."""
    s = check(
        {"S1": tie(), "S2": tie()},
        {"L": {"members": ["S1", "S2", "T1", "T2", "C1"], "max_closed": 3}},
    )
    calls, tries = [], S._tries
    monkeypatch.setattr(S, "_tries", lambda *a: calls.append(a) or tries(*a))
    assert S.positions_with_one_out(s, 100)[1] == 1 + 2 * 3
    assert len(calls) == 1


def test_the_order_does_not_depend_on_the_order_of_the_file():
    a, b = (
        {"S1": tie(), "S2": tie(), "TS-1": transfer()},
        {"TS-1": transfer(), "S2": tie(), "S1": tie()},
    )
    assert S.allowed_positions(check(a)) == S.allowed_positions(check(b))


def test_a_transfer_switch_has_three_positions_and_never_both_sources():
    s = check({"TS-1": transfer()})
    assert S.allowed_positions(s) == [
        ({"TS-1": "LV-A"}, 0),
        ({"TS-1": "LV-B"}, 1),
        ({"TS-1": "open"}, 1),
    ]


def test_just_under_the_limit_is_complete_and_just_over_is_refused_by_name():
    ten = {f"S{i}": tie() for i in range(10)}
    assert len(S.allowed_positions(check(ten))) == 1024
    with pytest.raises(ContractError) as e:
        S.allowed_positions(check({**ten, "S10": tie()}))
    assert (
        "1024" in str(e.value)
        and "SITE-7" in str(e.value)
        and "max_operations" in str(e.value)
    )


def test_the_limit_on_tried_combinations_is_checked_before_the_search(monkeypatch):
    names = [f"S{i}" for i in range(64)]
    s = check(
        {n: tie() for n in names},
        {f"L{i}": {"members": names[i : i + 32], "max_closed": 1} for i in range(32)},
    )
    assert len(S.allowed_positions(s, max_operations=1)) == 65
    monkeypatch.setattr(S, "combinations", None)  # any try would fail on it
    with pytest.raises(ContractError, match="SITE-7.*100000"):
        S.allowed_positions(s)


@pytest.mark.parametrize(
    "out", [None, 5, "T1", [["T1"]], [{}], [10**5000], [True], {"T1": 1}]
)
def test_a_list_of_outages_that_is_not_names_is_refused(out):
    s = check({"BC-20": tie()})
    for fn in (
        lambda: S.allowed_positions(s, out=out),
        lambda: S.interlocks_hold(s, {"BC-20": "open"}, out=out),
    ):
        with pytest.raises(ContractError) as e:
            fn()
        assert len(str(e.value)) < 300


@pytest.mark.parametrize(
    "position", [None, 5, ["BC-20"], [10**5000], {10**5000: "open"}]
)
def test_a_position_that_is_not_a_mapping_of_the_switches_is_refused(position):
    with pytest.raises(ContractError):
        S.interlocks_hold(check({"BC-20": tie()}), position)


def test_a_nested_input_is_shown_shortened_as_a_whole():
    deep = {f"{i}" * 90: {f"{k}" * 90: "x" * 90 for k in range(9)} for i in range(9)}
    msg = refused("kind", switches={"BC-20": tie(kind=deep)})
    assert len(msg) < 250


def test_the_number_of_tried_combinations_is_exact_at_the_limit(monkeypatch):
    s = check({"S1": tie(), "S2": tie(), "TS-1": transfer()})  # 2 x 2 x 3
    monkeypatch.setattr(S, "MAX_TRIED", 12)
    assert len(S.allowed_positions(s)) == 12
    monkeypatch.setattr(S, "MAX_TRIED", 11)
    with pytest.raises(ContractError):
        S.allowed_positions(s)
    assert (
        len(S.allowed_positions(s, max_operations=1)) == 5
    )  # none, S1, S2, TS-1 twice


@pytest.mark.parametrize("bad", [-1, 1.0, True, "2"])
def test_a_number_of_operations_that_is_not_a_whole_number_is_refused(bad):
    with pytest.raises(ContractError, match="max_operations"):
        S.allowed_positions(check({"BC-20": tie()}), max_operations=bad)


# --------------------------------------------------------------------------
# the chance that it does not operate
# --------------------------------------------------------------------------


def rated(**kw):
    return one(tie(**{k: t(v) for k, v in kw.items()}))


def test_the_agreed_example_gives_the_agreed_figures():
    row = rated(failure_rate_per_year=0.01, test_interval_years=1, repair_time_h=50)
    p = S.failure_on_demand(row)
    assert p.how == "test_interval" and p.value == pytest.approx(0.004983, abs=5e-7)
    q = S.out_of_service(row)
    assert q == pytest.approx(0.5 / 8760.5, rel=1e-14)
    assert p.value + 0.01 * 50 / 8760 == pytest.approx(0.0050405, abs=5e-8)


def _exact(x):
    with localcontext() as ctx:
        ctx.prec = 60
        x = Decimal(x)
        return float(1 - (1 - (-x).exp()) / x)


@pytest.mark.parametrize(
    "rate, years",
    [
        (1e-9, 1e-9),
        (1e-9, 1.0),
        (1e-6, 0.5),
        (0.01, 1.0),
        (0.3, 1.0),
        (0.499, 1.0),
        (0.5, 1.0),
        (0.501, 1.0),
        (1.0, 1.0),
        (5.0, 2.0),
        (100.0, 100.0),
    ],
)
def test_the_formula_is_exact_from_very_small_to_very_large(rate, years):
    got = S.failure_on_demand(
        rated(failure_rate_per_year=rate, test_interval_years=years)
    ).value
    assert got == pytest.approx(_exact(rate * years), rel=1e-12) and 0 < got < 1


def test_only_failures_that_stay_unnoticed_count_on_demand_and_all_count_for_repair():
    row = rated(
        failure_rate_per_year=0.02,
        monitored_share=0.5,
        test_interval_years=1,
        repair_time_h=50,
    )
    assert S.failure_on_demand(row).value == pytest.approx(_exact(0.01), rel=1e-12)
    assert S.out_of_service(row) == pytest.approx(1.0 / 8761.0, rel=1e-14)


def test_without_an_interval_the_chance_is_one_in_a_hundred_and_names_the_interval_it_stands_for():
    p = S.failure_on_demand(rated(failure_rate_per_year=0.01))
    assert (p.value, p.how) == (0.01, "assumed")
    assert p.stands_for_years == pytest.approx(2.013445, abs=1e-6)
    assert _exact(0.01 * p.stands_for_years) == pytest.approx(0.01, rel=1e-13)
    half = S.failure_on_demand(rated(failure_rate_per_year=0.01, monitored_share=0.5))
    assert half.stands_for_years == pytest.approx(2 * p.stands_for_years, rel=1e-14)
    again = rated(failure_rate_per_year=0.01, test_interval_years=p.stands_for_years)
    assert S.failure_on_demand(again).value == pytest.approx(0.01, rel=1e-13)
    assert S.failure_on_demand(one(transfer())).value == 0.01


@pytest.mark.parametrize("kw", [dict(failure_rate_per_year=0), dict(monitored_share=1)])
@pytest.mark.parametrize("interval", [{}, dict(test_interval_years=1)])
def test_no_unnoticed_failure_gives_zero_and_says_why(kw, interval):
    p = S.failure_on_demand(rated(**kw, **interval))
    assert (p.value, p.how, p.stands_for_years) == (0.0, "no_unnoticed_failures", None)


def test_monitoring_everything_leaves_the_time_under_repair():
    assert S.out_of_service(rated(monitored_share=1)) > 0
    assert S.out_of_service(rated(failure_rate_per_year=0)) == 0


@pytest.mark.parametrize(
    "extra", [{}, dict(failure_rate_per_year=0), dict(monitored_share=1)]
)
def test_an_entered_chance_replaces_only_the_chance_on_demand(extra):
    row, without = rated(failure_on_demand=0.2, **extra), rated(**extra)
    p = S.failure_on_demand(row)
    assert (p.value, p.how, p.stands_for_years) == (0.2, "entered", None)
    assert S.out_of_service(row) == S.out_of_service(without)


@pytest.mark.parametrize("v", [0, 1])
def test_an_entered_chance_may_be_never_or_always(v):
    p = S.failure_on_demand(rated(failure_on_demand=v))
    assert (p.value, p.how) == (v, "entered")
