# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
A campus file follows a new solve and keeps what its user typed (GridSpine
coherence review 2026-12-22, issue 02): the merge as a table.
"""

import copy

import pypsa
import pytest

from gridspine.ingest.campus import build_campus
from gridspine.producers.campus import (
    I0_PERCENT,
    PFE_KW_PER_MVA,
    TIE_KM,
    _default_block,
    _trafo_class,
    campus_hourly,
    draft_campus,
)
from gridspine.producers.campus_merge import (
    _TRAFO,
    CampusMergeRefused,
    SplitMoved,
    _check_splits,
    _same,
    follow_island_edit,
    follow_solve,
    merge_campus,
    written_by_hand,
)
from gridspine.schema.contracts import ContractError
from gridspine.schema.island import validate_island_config, validate_unit_island


def a(v, source="assumed"):
    return {"value": v, "source": source}


def typed(v):
    return a(v, "datasheet")


BESS = {
    "kind": "bess", "control": "gfm_droop", "pf_rated": a(0.95), "droop_pct": a(4.0),
    "q_droop_pct": a(4.0), "tau_f_s": a(0.1), "i_max_pu": a(1.2), "k_gfm_min": a(1.0),
}  # fmt: skip
LIMITS = {
    "rocof_hz_per_s": a(1.0), "f_min_hz": a(47.5), "f_max_hz": a(51.5), "qss_band_hz": a(0.5),
}  # fmt: skip


def settings(**bess):
    return validate_island_config(
        {
            "units": {"bess": {**BESS, **bess}, "it": {"kind": "load", "critical": True}},
            "requirements": {
                "scenarios": ["seamless"], "bridge_s": a(1.0), "sustained_h": a(4.0),
                "rocof_window_ms": a(500.0), "gfm_margin": a(0.1), "genset_redundancy_n": a(0),
                "frequency_limits": {"transition": LIMITS, "steady_island": LIMITS},
            },
        }
    )  # fmt: skip


def hub(
    gen=10.0, bess=10.0, trafo=40.0, pv=0.0, line=50.0, sk=None, load=5.0, extra=()
):
    """Grid 110 kV, transformer link, MV bus, a line to a second MV bus."""
    n = pypsa.Network()
    n.set_snapshots(range(2))
    n.add("Bus", "poc", v_nom=110.0, carrier="AC", eh_poc=True)
    n.add("Bus", "mv", v_nom=20.0, carrier="AC", eh_poc=False)
    n.add("Bus", "far", v_nom=20.0, carrier="AC", eh_poc=False)
    if sk:
        n.buses["eh_sk_mva"] = float("nan")
        n.buses.loc["poc", "eh_sk_mva"] = sk
    n.add("Link", "tie", bus0="poc", bus1="mv", p_nom=trafo)
    n.add("Line", "feeder", bus0="mv", bus1="far", s_nom=line, r=0.1, x=0.2, length=2.0)
    n.add("Generator", "gen", bus="mv", carrier="diesel", p_nom=gen)
    n.add("StorageUnit", "bess", bus="mv", p_nom=bess, max_hours=2.0)
    n.add("Generator", "pv", bus="far", carrier="solar", p_nom=pv)
    n.add("Load", "it", bus="far", p_set=load)
    for cls, name, kw in extra:
        n.add(cls, name, **kw)
    return n


_DRAFTS = {}  # by the arguments: the same few networks are drafted many times


def draft(island=None, **kw):
    key = repr((island, sorted(kw.items())))
    if key not in _DRAFTS:
        _DRAFTS[key] = draft_campus(hub(**kw), island=island, f_hz=50).spec["campus"]
    return copy.deepcopy(_DRAFTS[key])


def follow(first, second, edit=lambda c: None, record=True):
    """The file drafted from ``first``, edited, then merged with ``second``."""
    old = draft(**first)
    mine = copy.deepcopy(old)
    edit(mine)
    out = merge_campus(old if record else None, mine, draft(**second))
    build_campus({"campus": out.campus})
    return out


def what(merge, kind):
    return {(n["name"], n["field"]) for n in merge.notes if n["what"] == kind}


BIGGER = dict(gen=20.0, bess=25.0, trafo=70.0, pv=8.0, line=80.0, sk=2000.0)


@pytest.mark.parametrize("record", [True, False], ids=["record", "no record"])
def test_an_untouched_file_becomes_the_new_draft(record):
    out = follow({}, {**BIGGER, "sk": None}, record=record)
    assert out.campus == draft(**{**BIGGER, "sk": None})
    assert out.record == out.campus
    assert ("pv", "p_mw") in what(out, "added") and not what(out, "kept")
    assert {
        ("gen", "p_mw"),
        ("gen", "s_mva"),
        ("tie", "sn_mva"),
        ("feeder", "max_i_ka"),
    } <= what(out, "updated")


def test_the_grid_fault_level_follows():
    out = follow({}, BIGGER)
    assert out.campus == draft(**BIGGER)
    assert ("poc", "sk_max_mva") in what(out, "updated")


def test_there_and_back_gives_the_first_file_again():
    there = follow({}, BIGGER)
    back = merge_campus(there.record, there.campus, draft())
    assert back.campus == draft() and ("pv", None) in what(back, "removed")
    again = merge_campus(back.record, back.campus, draft(**BIGGER))
    assert again.campus == draft(
        **BIGGER
    )  # removed by the app, so not "deleted by the user"


def test_a_second_merge_changes_nothing():
    once = follow(
        {}, BIGGER, lambda c: c["units"]["GEN"].update(p_mw=a(12.0), s_mva=a(15.0))
    )
    twice = merge_campus(once.record, once.campus, draft(**BIGGER))
    assert twice.campus == once.campus and twice.record == once.record
    assert {n["what"] for n in twice.notes} == {"kept"}


@pytest.mark.parametrize(
    "section,eid,group,edit",
    [
        ("units", "GEN", ("p_mw", "s_mva"), {"p_mw": a(12.0), "s_mva": a(15.5)}),
        ("units", "GEN", ("p_mw", "s_mva"), {"s_mva": typed(13.0)}),
        ("units", "BESS", ("e_mwh",), {"e_mwh": typed(33.0)}),
        ("transformers", "TIE", ("sn_mva", "vk_percent", "vkr_percent", "pfe_kw", "i0_percent"),
         {"vk_percent": typed(10.0)}),
        ("cables", "FEEDER", ("max_i_ka",), {"max_i_ka": typed(1.9)}),
    ],
)  # fmt: skip
@pytest.mark.parametrize("record", [True, False], ids=["record", "no record"])
def test_a_typed_value_keeps_its_group_and_is_named(section, eid, group, edit, record):
    out = follow({}, BIGGER, lambda c: c[section][eid].update(edit), record)
    was = {**draft()[section][eid], **edit}
    now = out.campus[section][eid]
    assert {f: now[f] for f in group} == {f: was[f] for f in group}
    assert (eid.lower(), group[0]) in what(out, "kept")
    assert out.campus["units"]["PV"]["p_mw"]["value"] == 8.0  # the rest follows


def test_a_value_whose_source_alone_was_typed_is_kept_without_a_word():
    out = follow({}, {}, lambda c: c["units"]["GEN"]["p_mw"].update(source="datasheet"))
    assert out.campus["units"]["GEN"]["p_mw"] == typed(10.0) and out.notes == []


def test_the_grid_data_typed_by_the_user_stays_together():
    out = follow({}, BIGGER, lambda c: c["pcc"].update(rx_max=typed(0.2)))
    assert out.campus["pcc"]["sk_max_mva"] == draft()["pcc"]["sk_max_mva"]
    assert ("poc", "sk_max_mva") in what(out, "kept")


def test_typed_fault_data_stays_while_the_rating_follows_and_is_flagged():
    out = follow({}, BIGGER, lambda c: c["units"]["GEN"].update(xd_pp=typed(0.2)))
    gen = out.campus["units"]["GEN"]
    assert gen["xd_pp"] == typed(0.2) and gen["p_mw"]["value"] == 20.0
    assert ("gen", "xd_pp") in what(out, "check")
    same = follow({}, {}, lambda c: c["units"]["GEN"].update(xd_pp=typed(0.2)))
    assert same.notes == []  # a better typical value is not a difference to report


def test_a_renamed_element_follows_under_its_new_id():
    def edit(c):
        c["buses"]["HALL"] = c["buses"].pop("FAR")
        c["cables"]["FEEDER"]["to_bus"] = "HALL"
        c["units"]["STORE_A"] = c["units"].pop("BESS")
        c["units"]["IT"]["bus"] = "HALL"

    out = follow({}, BIGGER, edit)
    assert out.campus["units"]["STORE_A"]["p_mw"]["value"] == 25.0
    assert (
        out.campus["units"]["PV"]["bus"] == "HALL" and "BESS" not in out.campus["units"]
    )
    assert not what(out, "kept")


def test_the_island_lists_name_a_renamed_unit_by_its_new_id():
    old = draft(island=ride("bess"))
    mine = copy.deepcopy(old)
    mine["units"]["STORE"] = mine["units"].pop("BESS")
    mine["units"]["HALL_IT"] = mine["units"].pop("IT")
    mine["island"]["ride_through_storage"] = ["STORE"]
    new = draft(island=ride("bess", "bess2"), extra=NEW_BESS)
    out = merge_campus(old, mine, with_ups(new, "IT"))
    assert out.campus["units"]["UPS"]["island"]["it_load"] == ["HALL_IT"]
    for c in (out.campus, out.record):
        assert c["island"]["ride_through_storage"] == ["STORE", "BESS2"]


def test_a_typical_value_that_the_draft_changed_is_named_beside_a_typed_one():
    old, mine, new = draft(), draft(), draft()
    mine["units"]["GEN"]["xd_pp"] = typed(0.2)
    new["units"]["GEN"]["xd_pp"] = a(0.3)
    out = merge_campus(old, mine, new)
    assert out.campus == mine and what(out, "kept") == {("gen", "xd_pp")}


def test_an_id_the_user_gave_to_something_else_is_not_overwritten():
    def edit(c):
        c["units"]["PV"] = {**copy.deepcopy(c["units"]["BESS"]), "pypsa_name": "mine"}

    out = follow({}, BIGGER, edit)
    assert out.campus["units"]["PV"]["pypsa_name"] == "mine"
    assert out.campus["units"]["PV_2"]["pypsa_name"] == "pv"


def refusal(*args, **kw):
    with pytest.raises(CampusMergeRefused) as err:
        follow(*args, **kw)
    return str(err.value)


def test_a_unit_the_user_deleted_is_refused_by_name():
    words = refusal({"pv": 3.0}, BIGGER, lambda c: c["units"].pop("PV"))
    assert "“pv” (8 MW)" in words and "was removed from" in words


def test_a_unit_on_a_bus_the_file_lacks_is_refused_by_name():
    more = [("Bus", "new", dict(v_nom=20.0, carrier="AC", eh_poc=False)),
            ("Link", "tie2", dict(bus0="mv", bus1="new", p_nom=9.0)),
            ("Generator", "gen2", dict(bus="new", carrier="diesel", p_nom=9.0))]  # fmt: skip
    words = refusal({}, {"extra": more})
    assert "bus “new”" in words and "gen2" in words and "tie2" in words


def test_every_reason_is_named_at_once():
    def edit(c):
        del c["units"]["PV"]
        c["units"]["BESS"]["k_sc"] = typed(1.4)

    words = refusal({"pv": 3.0}, {"pv": 8.0, "bess": 0.0}, edit)
    assert "pv" in words and "bess" in words


@pytest.mark.parametrize("record", [True, False], ids=["record", "no record"])
def test_a_unit_no_longer_built_goes_unless_the_user_typed_in_it(record):
    out = follow({}, {"bess": 0.0}, record=record)
    assert "BESS" not in out.campus["units"] and what(out, "removed") == {
        ("bess", None)
    }
    assert "BESS" not in out.record["units"]
    words = refusal(
        {}, {"bess": 0.0}, lambda c: c["units"]["BESS"].update(k_sc=typed(1.4)), record
    )
    assert "bess" in words and "you typed" in words


def test_a_branch_the_user_deleted_is_refused_by_name():
    second = [("Link", "tie2", dict(bus0="mv", bus1="far", p_nom=9.0))]
    words = refusal(
        {"extra": second},
        {**BIGGER, "extra": second},
        lambda c: c["cables"].pop("TIE2"),
    )
    assert "cable “tie2”" in words and "was removed from" in words


TIE2 = [("Link", "tie2", dict(bus0="poc", bus1="mv", p_nom=9.0))]


def test_a_new_branch_apart_from_one_the_project_does_not_know_is_added():
    mine = draft()
    mine["cables"]["OWN"] = {
        f: v for f, v in mine["cables"]["FEEDER"].items() if f != "pypsa_name"
    }
    for record in (draft(), None):
        out = merge_campus(record, mine, draft(extra=TIE2))
        assert what(out, "added") == {("tie2", None)} and "OWN" in out.campus["cables"]


def test_a_new_branch_between_buses_of_the_file_is_added():
    out = follow({}, {"extra": TIE2})
    assert out.campus == draft(extra=TIE2) and what(out, "added") == {("tie2", None)}


@pytest.mark.parametrize("name", [None, "old_tie"])
def test_a_new_branch_beside_one_the_project_does_not_know_is_refused(name):
    def edit(c):
        spare = c["transformers"]["SPARE"] = copy.deepcopy(c["transformers"]["TIE"])
        del spare["pypsa_name"]
        if name:
            spare["pypsa_name"] = name

    words = refusal({}, {"extra": TIE2}, edit)
    assert "tie2" in words and "SPARE" in words
    assert (
        "SPARE" in follow({}, BIGGER, edit).campus["transformers"]
    )  # alone, it is the user's


def opened(kw, *names):
    """The network of ``kw`` with these Links normally open."""
    n = hub(**kw)
    n.links["p_max_pu"] = [0.0 if x in names else 1.0 for x in n.links.index]
    return n


COUPLER = [
    ("Bus", "mv2", dict(v_nom=20.0, carrier="AC", eh_poc=False)),
    ("Link", "tie_b", dict(bus0="poc", bus1="mv2", p_nom=40.0)),
]
OPEN_COUPLER = [*COUPLER, ("Link", "coupler", dict(bus0="mv", bus1="mv2", p_nom=30.0))]


@pytest.mark.parametrize(
    "first, second, tie", [({}, TIE2, "tie2"), ({"extra": COUPLER}, OPEN_COUPLER, "coupler")],
    ids=["beside a branch", "closing a ring"],
)  # fmt: skip
def test_a_new_open_tie_is_left_out_and_named_until_it_conducts(first, second, tie):
    old = draft(**first)
    n = opened({"extra": second}, tie)
    out = follow_solve(n, old, old)
    assert out.campus == old and out.record == old
    assert what(out, "left_open") == {(tie, None)} and len(out.notes) == 1
    again = follow_solve(n, out.record, out.campus)
    assert again.campus == old and again.record == old and again.notes == out.notes
    shut = follow_solve(hub(extra=second), out.record, out.campus)
    assert shut.campus == draft(extra=second) and what(shut, "added") == {(tie, None)}


def test_a_second_open_tie_at_an_open_connection_goes_in_as_drafted():
    old = follow_solve(opened({}, "tie"), draft(), draft()).campus
    assert old["pcc"]["tie_normally_open"] is True
    n = opened({"extra": TIE2}, "tie", "tie2")
    out = follow_solve(n, old, old)
    assert out.campus == draft_campus(n, f_hz=50).spec["campus"]
    assert what(out, "added") == {("tie2", None)} and not what(out, "left_open")
    assert out.record == out.campus


def test_a_unit_with_the_name_of_an_open_tie_is_added():
    unit = ("Generator", "tie2", dict(bus="mv", carrier="diesel", p_nom=9.0))
    n = opened({"extra": [*TIE2, unit]}, "tie2")
    out = follow_solve(n, draft(), draft())
    assert what(out, "added") == {("tie2", "p_mw")}
    assert what(out, "left_open") == {("tie2", None)}


def test_an_open_tie_elsewhere_counts_as_closed_at_an_open_connection():
    old = draft(extra=COUPLER)
    n = opened({"extra": OPEN_COUPLER}, "tie", "tie_b", "coupler")
    out = follow_solve(n, old, old)
    assert out.campus["pcc"]["tie_normally_open"] is True
    assert what(out, "left_open") == {("coupler", None)} and not what(out, "added")


def test_an_open_tie_the_user_deleted_stays_deleted_when_it_conducts_again():
    old = draft(extra=TIE2)
    mine = copy.deepcopy(old)
    del mine["transformers"]["TIE2"]
    out = follow_solve(opened({"extra": TIE2}, "tie2"), old, mine)
    assert out.campus == mine and what(out, "left_open") == {("tie2", None)}
    with pytest.raises(CampusMergeRefused, match="“tie2”, but it was removed"):
        follow_solve(hub(extra=TIE2), out.record, out.campus)


def test_a_branch_of_the_file_that_the_new_solve_opens_stays_and_is_named():
    old = draft(extra=TIE2)
    out = follow_solve(opened({"extra": TIE2}, "tie2"), old, old)
    assert out.campus == old and what(out, "counted_closed") == {("tie2", None)}
    # the whole connection open: the file says so, and no branch is counted as closed
    both = follow_solve(opened({"extra": TIE2}, "tie", "tie2"), old, old)
    assert both.campus["pcc"]["tie_normally_open"] is True and not what(
        both, "counted_closed"
    )


def test_a_bus_that_only_an_open_tie_still_reaches_is_refused_by_name():
    old = draft(extra=COUPLER)
    n = opened({"extra": OPEN_COUPLER}, "coupler")
    n.remove("Link", "tie_b")
    with pytest.raises(
        CampusMergeRefused, match="only the normally open tie “coupler” joins “mv2”"
    ):
        follow_solve(n, old, old)


def test_a_tie_the_new_solve_opens_is_open_beside_a_typed_connection():
    old = draft()
    mine = copy.deepcopy(old)
    mine["pcc"]["p_connection_mw"] = typed(55.0)
    n = hub()
    n.links["p_max_pu"] = 0.0
    out = follow_solve(n, old, mine)
    assert out.campus["pcc"]["tie_normally_open"] is True
    assert out.campus["pcc"]["p_connection_mw"] == typed(55.0)


GEN2 = ("Generator", "gen2", dict(bus="mv", carrier="diesel", p_nom=30.0))
NEW_BUS = [
    ("Bus", "new", dict(v_nom=20.0, carrier="AC", eh_poc=False)),
    (
        "Line",
        "feeder2",
        dict(bus0="mv", bus1="new", s_nom=20.0, r=0.1, x=0.2, length=2.0),
    ),
    ("Generator", "gen3", dict(bus="new", carrier="diesel", p_nom=7.0)),
]


def typed_units(c):
    """No unit is recognisably the app's; the drafted transformer and cable still are."""
    for u in c["units"].values():
        u["p_mw"]["source"] = "datasheet"


def again(out, second):
    return merge_campus(out.record, out.campus, draft(**second), names=out.names)


def left(out):
    return {
        (x["section"], x["name"], x["to"]) for x in out.notes if x["what"] == "left_out"
    }


def test_a_draft_without_a_record_gets_the_new_unit_and_leaves_out_what_hangs_on_a_missing_bus():
    second = {"extra": [GEN2, *NEW_BUS]}
    out = follow({}, second, record=False)
    assert what(out, "added") == {("gen2", "p_mw")}
    assert left(out) == {
        ("buses", "new", None),
        ("cables", "feeder2", None),
        ("units", "gen3", 7.0),
    }
    assert what(out, "left_out") == {("new", None), ("feeder2", None), ("gen3", "p_mw")}
    assert out.names["left_out"] == {
        "buses": ["new"],
        "cables": ["feeder2"],
        "units": ["gen3"],
    }
    assert out.campus == draft(extra=[GEN2])
    assert "GEN3" not in out.record["units"] and "NEW" not in out.record["buses"]
    same = again(out, second)
    assert (same.campus, same.record, same.names) == (out.campus, out.record, out.names)
    assert left(same) == left(out) and len(same.notes) == 3


def test_a_file_that_is_not_a_draft_gets_nothing_until_a_later_solve():
    first = {"extra": [GEN2, *TIE2]}
    old = draft()
    typed_units(old)
    out = merge_campus(None, old, draft(**first))
    assert out.campus == old and not what(out, "added")
    assert out.names["left_out"] == {"transformers": ["tie2"], "units": ["gen2"]}
    assert left(out) == {("transformers", "tie2", None), ("units", "gen2", 30.0)}
    later = {
        "extra": [
            *first["extra"],
            ("Generator", "gen4", dict(bus="mv", carrier="diesel", p_nom=6.0)),
        ]
    }
    out = again(out, later)
    assert what(out, "added") == {("gen4", "p_mw")} and out.names["left_out"][
        "units"
    ] == ["gen2"]
    with pytest.raises(CampusMergeRefused, match="gen3.*its bus"):
        again(out, {"extra": [*later["extra"], *NEW_BUS[:2], NEW_BUS[2]]})


def test_a_name_leaves_the_list_once_the_file_has_it_or_the_project_does_not():
    second = {"extra": [GEN2, *TIE2]}
    old = draft()
    typed_units(old)
    out = merge_campus(None, old, draft(**second))
    gone = again(out, {"extra": TIE2})
    assert gone.names["left_out"] == {"transformers": ["tie2"]}
    out.campus["units"]["GEN2"] = draft(**second)["units"]["GEN2"]
    put = again(out, second)
    assert (
        put.names["left_out"] == {"transformers": ["tie2"]}
        and "GEN2" in put.record["units"]
    )
    del put.campus["units"]["GEN2"]
    with pytest.raises(
        CampusMergeRefused, match="“gen2”.*was removed from the campus file"
    ):
        again(put, second)


def test_a_removed_unit_is_refused_also_when_the_list_names_it():
    old = draft()
    mine = copy.deepcopy(old)
    second = draft(pv=8.0)
    with pytest.raises(CampusMergeRefused, match="“pv”.*was removed"):
        merge_campus(
            draft(pv=3.0),
            mine,
            second,
            names={"left_out": {"units": ["pv", "nothing"]}},
        )
    out = merge_campus(
        old, mine, second, names={"left_out": {"units": ["pv", "nothing"]}}
    )
    assert out.names["left_out"] == {"units": ["pv"]} and out.campus == mine


def test_a_branch_beside_an_unknown_one_is_left_out_without_a_record():
    def edit(c):
        c["transformers"]["SPARE"] = {
            **c["transformers"]["TIE"],
            "pypsa_name": "old_tie",
        }
        c["transformers"]["SPARE"]["vk_percent"] = typed(11.0)
        del c["transformers"]["SPARE"]["pypsa_name"]

    out = follow({}, {"extra": TIE2}, edit, record=False)
    assert (
        out.names["left_out"] == {"transformers": ["tie2"]}
        and "TIE2" not in out.campus["transformers"]
    )


@pytest.mark.parametrize(
    "edit", [lambda c: None, typed_units], ids=["a draft", "not a draft"]
)
def test_an_open_tie_is_not_in_the_list_and_comes_once_it_conducts(edit):
    old = draft()
    edit(old)
    out = follow_solve(opened({"extra": TIE2}, "tie2"), None, old)
    assert out.names["left_out"] == {} and what(out, "left_open") == {("tie2", None)}
    shut = follow_solve(hub(extra=TIE2), out.record, out.campus, names=out.names)
    assert what(shut, "added") == {("tie2", None)}


def test_an_open_tie_on_a_missing_bus_is_in_the_list_under_its_own_name():
    out = follow_solve(opened({"extra": OPEN_COUPLER}, "coupler"), None, draft())
    assert out.names["left_out"] == {
        "buses": ["mv2"],
        "transformers": ["tie_b"],
        "cables": ["coupler"],
    }
    shut = follow_solve(
        hub(extra=OPEN_COUPLER), out.record, out.campus, names=out.names
    )
    assert shut.campus == out.campus and shut.names["left_out"] == out.names["left_out"]


VIA_NEW = [
    ("Bus", "new", dict(v_nom=20.0, carrier="AC", eh_poc=False)),
    ("Link", "in", dict(bus0="poc", bus1="new", p_nom=40.0)),
    ("Line", "on", dict(bus0="new", bus1="mv", s_nom=50.0, r=0.1, x=0.2, length=2.0)),
]


def test_a_bus_that_only_a_left_out_branch_still_reaches_is_refused_unless_the_file_was_written_by_hand():
    second = draft(extra=VIA_NEW)
    del second["transformers"]["TIE"]
    with pytest.raises(
        CampusMergeRefused,
        match="The buses “far” and “mv” are joined to the rest of the campus only by the cable “on”, which is not in "
        "the campus file. Add it there.",
    ):
        merge_campus(None, draft(), second)
    old = draft()
    typed_units(old)
    second["units"]["GEN"]["kind"] = "bess"
    del second["units"]["BESS"]
    out = merge_campus(None, old, second)  # nothing added, nothing removed
    assert out.campus == old and set(out.names["left_out"]) == {
        "buses",
        "transformers",
        "cables",
    }
    assert what(out, "kept") == {("gen", "kind")}


@pytest.mark.parametrize(
    "ends, words",
    [
        (("MV", "MV"), "“on” and “on2”, which .* Add at least one of them there."),
        (("MV", "FAR"), "“on” and “on2”, which .* Add them there."),
    ],
)
def test_the_refusal_says_whether_one_of_several_absent_branches_is_enough(ends, words):
    old, second = draft(), draft()
    on = second["cables"].pop("FEEDER")
    for (eid, name), end in zip((("ON", "on"), ("ON2", "on2")), ends):
        second["cables"][eid] = {
            **on, "pypsa_name": name, "from_bus": second["pcc"]["bus"], "to_bus": end,
        }  # fmt: skip
    del second["transformers"]["TIE"]
    if ends[1] == "MV":
        second["cables"]["KEPT"] = {**on, "from_bus": "MV", "to_bus": "FAR"}
        old["cables"] = {"KEPT": copy.deepcopy(second["cables"]["KEPT"])}
    out = {"left_out": {"cables": ["on", "on2"]}}
    with pytest.raises(CampusMergeRefused, match=words) as err:
        merge_campus(old, copy.deepcopy(old), second, names=out)
    assert "The buses “far” and “mv” are joined" in str(err.value)


def test_the_refusal_of_one_bus_is_in_the_singular():
    old, second = draft(), draft()
    second["cables"]["ON"] = {**second["cables"].pop("FEEDER"), "pypsa_name": "on"}
    with pytest.raises(CampusMergeRefused, match="The bus “far” is joined to the rest"):
        merge_campus(
            old, copy.deepcopy(old), second, names={"left_out": {"cables": ["on"]}}
        )


@pytest.mark.parametrize(
    "section, eid, name, extra",
    [("units", "GEN2", "gen2", GEN2), ("transformers", "TIE2", "tie2", TIE2[0])],
)
def test_what_a_file_without_a_record_was_given_is_left_out_once_the_user_removes_it(
    section, eid, name, extra
):
    second = {"extra": [extra]}
    out = follow({}, second, record=False)
    assert out.names == {"left_out": {}, "restored": {section: [name]}}
    out = again(out, second)
    assert out.names["restored"] == {section: [name]}
    given = out.campus[section].pop(eid)
    for _ in range(2):
        out = again(out, second)
        assert eid not in out.campus[section] and eid not in out.record[section]
        assert out.names == {
            "left_out": {section: [name]},
            "restored": {section: [name]},
        }
        assert {x[:2] for x in left(out)} == {(section, name)} and len(out.notes) == 1
    out.campus[section][eid] = given  # back again, and removed again
    out = again(out, second)
    assert out.names["left_out"] == {} and eid in out.record[section]
    del out.campus[section][eid]
    assert again(out, second).names["left_out"] == {section: [name]}
    assert again(out, {}).names == {"left_out": {}, "restored": {}}


def test_a_unit_of_the_old_file_the_user_removes_later_is_refused():
    out = follow({}, {"extra": [GEN2]}, record=False)
    del out.campus["units"]["GEN"]
    with pytest.raises(CampusMergeRefused, match="“gen”.*was removed"):
        again(out, {"extra": [GEN2]})


def with_ups(campus, *loads):
    campus["units"]["UPS"] = {
        "pypsa_name": "ups",
        "bus": "MV",
        "kind": "ups",
        "island": {"it_load": list(loads)},
    }
    campus["units"]["UPS"]["p_mw"] = a(5.0)
    return campus


def test_a_new_ups_protects_only_the_loads_of_the_file():
    late = ("Load", "it2", dict(bus="new", p_set=2.0))
    second = {"extra": [*NEW_BUS, late]}
    out = merge_campus(None, draft(), with_ups(draft(**second), "IT", "IT2"))
    assert out.campus["units"]["UPS"]["island"]["it_load"] == ["IT"]
    assert out.record["units"]["UPS"]["island"]["it_load"] == ["IT"]
    (note,) = [x for x in out.notes if x["what"] == "unprotected"]
    assert (note["name"], note["to"]) == ("ups", ["it2"])
    next_run = merge_campus(
        out.record, out.campus, with_ups(draft(**second), "IT", "IT2"), names=out.names
    )
    assert note in next_run.notes and next_run.campus == out.campus
    alone = merge_campus(None, draft(), with_ups(draft(**second), "IT2"))
    assert alone.campus == draft() and alone.names["left_out"]["units"] == [
        "gen3",
        "it2",
        "ups",
    ]
    new = with_ups(draft(**second), "IT2")
    with pytest.raises(
        CampusMergeRefused, match="UPS “UPS”, which protects only loads that are not"
    ) as err:
        merge_campus(
            draft(),
            draft(),
            new,
            names={"left_out": {**alone.names["left_out"], "units": ["gen3", "it2"]}},
        )
    assert "no longer in the solved project" not in str(err.value)


def test_an_element_the_user_added_stays():
    def edit(c):
        c["cables"]["SPARE"] = copy.deepcopy(c["cables"]["FEEDER"])
        del c["cables"]["SPARE"]["pypsa_name"]
        c["relays"] = [{"name": "R1", "branch": "TIE", "fault_bus": "MV", "timing": "time_delayed",
                        "i_pickup_ka": typed(0.5)}]  # fmt: skip

    for record in (True, False):
        out = follow({}, BIGGER, edit, record)
        assert (
            "SPARE" in out.campus["cables"] and out.campus["relays"][0]["name"] == "R1"
        )


def test_the_frequency_and_name_are_the_files():
    old = draft()
    mine = {**copy.deepcopy(old), "f_hz": 60, "name": "MY_SITE"}
    out = merge_campus(old, mine, draft())
    assert (out.campus["f_hz"], out.campus["name"]) == (
        60,
        "MY_SITE",
    ) and out.notes == []


# ── the island blocks: issue 03 lets them follow ────────────────────────────


@pytest.mark.parametrize("record", [True, False], ids=["record", "no record"])
def test_the_island_data_of_the_file_stays_as_it_is(record):
    def edit(c):
        c["units"]["BESS"]["island"]["droop_pct"] = typed(2.0)

    old, new = settings(), settings(droop_pct=a(1.0))
    for change in (lambda c: None, edit):
        out = follow({"island": old}, {**BIGGER, "island": new}, change, record)
        mine = draft(island=old)
        change(mine)
        assert out.campus["units"]["BESS"]["island"] == mine["units"]["BESS"]["island"]
        assert out.campus["island"] == mine["island"]
        assert out.campus["units"]["BESS"]["p_mw"]["value"] == 25.0
    assert (
        "island" in out.record
    ) is record  # issue 03 can tell "typed" from "not known"
    if record:
        assert (
            out.record["units"]["BESS"]["island"]
            == draft(island=old)["units"]["BESS"]["island"]
        )


def test_the_mva_uses_the_power_factor_the_file_states():
    def edit(c):
        c["units"]["BESS"]["island"]["pf_rated"] = typed(0.8)

    out = follow({"island": settings()}, {"island": settings(), "bess": 20.0}, edit)
    assert out.campus["units"]["BESS"]["s_mva"] == a(25.0, "calculated")
    again = merge_campus(out.record, out.campus, draft(island=settings(), bess=20.0))
    assert again.campus == out.campus and again.notes == []


NEW_BESS = [("StorageUnit", "bess2", dict(bus="mv", p_nom=9.0, max_hours=2.0))]


def ride(*names):
    raw = settings()
    raw["requirements"]["ride_through_storage"] = list(names)
    return raw


def test_an_added_battery_takes_its_block_and_joins_the_ride_through():
    out = follow(
        {"island": ride("bess")}, {"island": ride("bess", "bess2"), "extra": NEW_BESS}
    )
    assert out.campus == draft(island=ride("bess", "bess2"), extra=NEW_BESS)
    assert out.record == out.campus
    alone = follow(
        {"island": ride("bess")}, {"island": ride("bess"), "extra": NEW_BESS}
    )
    assert alone.campus["island"]["ride_through_storage"] == ["BESS"]


@pytest.mark.parametrize("record", [True, False], ids=["record", "no record"])
def test_an_added_battery_the_list_already_names_is_there_once(record):
    old = draft(island=ride("bess"))
    old["island"]["ride_through_storage"] = ["BESS", "BESS2"]
    new = draft(island=ride("bess", "bess2"), extra=NEW_BESS)
    assert merge_campus(old if record else None, old, new).campus == new


@pytest.mark.parametrize("record", [True, False], ids=["record", "no record"])
def test_a_removed_battery_leaves_the_ride_through(record):
    both = {"island": ride("bess", "bess2"), "extra": NEW_BESS}
    out = follow(both, {"island": ride("bess")}, record=record)
    assert out.campus == draft(island=ride("bess"))
    words = refusal(both, {"island": ride("bess")},
                    lambda c: c["units"]["BESS2"]["island"].update(droop_pct=typed(2.0)), record)  # fmt: skip
    assert "bess2" in words and "you typed" in words


def test_the_last_battery_takes_the_ride_through_list_with_it():
    one = {"island": ride("bess")}
    raw = ride("bess")
    raw["requirements"]["ride_through_storage"] = []
    out = follow(one, {"island": raw, "bess": 0.0})
    assert out.campus == draft(island=raw, bess=0.0) and out.record == out.campus
    assert "ride_through_storage" not in out.campus["island"]


def test_the_last_battery_of_the_list_is_refused_while_others_remain():
    """Without the list every battery would ride through."""
    one = {"island": ride("bess"), "extra": NEW_BESS}
    words = refusal(one, {**one, "island": ride("bess2"), "bess": 0.0},
                    lambda c: c["island"].update(ride_through_storage=["BESS"]))  # fmt: skip
    assert "“BESS”" in words and "“BESS2”" in words and "ride_through_storage" in words


def test_a_battery_that_becomes_a_ups_leaves_the_ride_through():
    raw = ride("bess2")
    raw["units"]["bess"] = validate_unit_island("bess", "ups", {
        "it_load": ["it"], "walk_in_s": a(10.0), "f_window_hz": a(2.0),
    })  # fmt: skip
    out = follow(
        {"island": ride("bess", "bess2"), "extra": NEW_BESS},
        {"island": raw, "extra": NEW_BESS},
    )
    assert out.campus["units"]["BESS"]["kind"] == "ups"
    assert out.campus["island"]["ride_through_storage"] == ["BESS2"]
    assert out.campus == draft(island=raw, extra=NEW_BESS)


def test_a_ups_follows_the_loads_it_protects():
    def site(*loads):
        raw = settings()
        raw["units"]["ups"] = validate_unit_island("ups", "ups", {
            "it_load": list(loads), "walk_in_s": a(10.0), "f_window_hz": a(2.0),
        })  # fmt: skip
        extra = [("StorageUnit", "ups", dict(bus="far", p_nom=6.0, max_hours=0.1))]
        extra += [("Load", x, dict(bus="far", p_set=1.0)) for x in loads if x != "it"]
        return {"island": raw, "extra": extra}

    one, two = site("it"), site("it", "it2")
    there = follow(one, two)
    assert there.campus["units"]["UPS"]["island"]["it_load"] == ["IT", "IT2"]
    assert there.record["units"]["UPS"]["island"]["it_load"] == ["IT", "IT2"]
    assert follow(two, one).campus["units"]["UPS"]["island"]["it_load"] == ["IT"]
    words = refusal(
        two, one, lambda c: c["units"]["UPS"]["island"].update(it_load=["IT2"])
    )
    assert "UPS" in words and "no longer in the solved project" in words
    assert "ride_through_storage" not in words


# ── with the solved project ─────────────────────────────────────────────────


def solved(**kw):
    n = hub(**kw)
    for tbl, col, p in (
        ("generators", "gen", [20.0, 8.0]),
        ("storage_units", "bess", [0.0, 0.0]),
    ):
        frame = getattr(n, f"{tbl}_t").p
        frame[col] = p
    n.loads_t.p["it"] = [5.0, 5.0]
    n.links_t.p0["tie"], n.links_t.p1["tie"] = [-15.0, -3.0], [15.0, 3.0]
    n.lines_t.p0["feeder"], n.lines_t.p1["feeder"] = [5.0, 5.0], [-5.0, -5.0]
    return n


def test_the_hours_above_a_kept_rating_are_counted():
    old = draft()
    mine = copy.deepcopy(old)
    mine["units"]["GEN"].update(p_mw=typed(12.0), s_mva=typed(15.0))
    out = follow_solve(solved(gen=20.0), old, mine)
    assert out.above == [
        {
            "id": "GEN",
            "name": "gen",
            "rated": 12.0,
            "hours": 1,
            "excess": 8.0,
            "of_year": True,
        }
    ]
    assert out.balance == []
    assert follow_solve(solved(gen=20.0), old, old).above == []
    assert follow_solve(solved(gen=15.0), old, old).above == []  # no typed rating
    n = solved(gen=20.0)
    n.snapshot_weightings["objective"] = 2.0
    assert follow_solve(n, old, mine).above[0]["of_year"] is False


def test_the_hours_of_two_investment_periods_are_not_those_of_a_year():
    old, n = draft(), hub(gen=20.0)
    n.set_investment_periods([2030, 2040])
    n.generators_t.p["gen"] = [20.0, 8.0, 20.0, 20.0]
    n.storage_units_t.p["bess"] = 0.0
    n.loads_t.p["it"] = 5.0
    n.links_t.p0["tie"], n.links_t.p1["tie"] = 0.0, 0.0
    n.lines_t.p0["feeder"], n.lines_t.p1["feeder"] = 5.0, -5.0
    mine = copy.deepcopy(old)
    mine["units"]["GEN"].update(p_mw=typed(12.0), s_mva=typed(15.0))
    (above,) = follow_solve(n, old, mine).above
    assert (above["hours"], above["of_year"]) == (3, False)


def test_the_balance_of_the_merged_file_names_what_is_missing():
    n = solved()
    n.add("StorageUnit", "extra", bus="mv", p_nom=0.0)
    n.storage_units_t.p["extra"] = [4.0, 0.0]
    n.links_t.p0["tie"], n.links_t.p1["tie"] = [-19.0, -3.0], [19.0, 3.0]
    (line,) = follow_solve(n, draft(), draft()).balance
    assert "hourly balance" in line


# ── a file the project cannot be drafted beside ─────────────────────────────


def by_hand(**kw):
    old = draft(**kw)
    typed_units(old)
    return old


def without_poc(n):
    n.buses["eh_poc"] = False


def unknown_carrier(n):
    n.add("Generator", "geo", bus="mv", carrier="magma", p_nom=3.0)
    n.generators_t.p["geo"] = [0.0, 0.0]


@pytest.mark.parametrize("break_it", [without_poc, unknown_carrier])
def test_a_hand_written_file_is_used_as_it_is_when_the_project_cannot_be_drafted(
    break_it,
):
    n, mine = solved(gen=20.0), by_hand()
    break_it(n)
    for record in (None, draft()):
        names = record and {"left_out": {"units": ["gen"]}}
        out = follow_solve(n, record, mine, by_hand=True, names=names)
        assert out.names == (names or {})
        assert out.campus == mine and out.record == record and out.above == []
        (note,) = out.notes
        assert note["what"] == "not_compared" and note["to"]
    for kw in ({"record": None}, {"record": draft()}):
        with pytest.raises(ContractError) as err:
            follow_solve(n, mine=mine, **kw)
        assert note["to"] == str(err.value)


def test_a_hand_written_file_keeps_its_standard_transformer():
    """M1: a standard transformer alone is not the app's."""
    out = merge_campus(None, by_hand(), draft(**BIGGER))
    assert out.campus == by_hand() and not what(out, "updated")
    assert ("tie", "sn_mva") in what(out, "kept")


def test_a_file_is_by_hand_until_one_unit_has_a_drafted_rating():
    assert not written_by_hand(draft()) and written_by_hand(by_hand())
    assert written_by_hand({**draft(), "units": None})
    unnamed = draft()
    for u in unnamed["units"].values():
        del u["pypsa_name"]
    assert written_by_hand(unnamed)


def in_two(c):
    """The generator drawn as two units, 40 % and 60 %."""
    gen = c["units"].pop("GEN")
    for uid, share in (("G1", 0.4), ("G2", 0.6)):
        c["units"][uid] = {
            **copy.deepcopy(gen),
            "pypsa_share": share,
            "p_mw": typed(10.0 * share),
            "s_mva": typed(12.5 * share),
        }


@pytest.mark.parametrize("record", [True, False], ids=["record", "no record"])
def test_a_unit_the_user_drew_as_two_is_kept_as_drawn(record):
    old = draft()
    mine = copy.deepcopy(old)
    in_two(mine)
    out = follow_solve(solved(gen=20.0), old if record else None, mine)
    assert {"G1", "G2"} <= set(out.campus["units"]) and "GEN" not in out.campus["units"]
    assert out.campus["units"]["G1"] == mine["units"]["G1"]
    assert ("gen", None) in what(out, "kept") and not what(out, "left_out")
    again = follow_solve(solved(gen=20.0), out.record, out.campus, names=out.names)
    assert again.campus == out.campus and again.record == out.record


def test_a_split_of_the_apps_own_that_the_project_no_longer_has_is_refused():
    old = draft()
    in_two(old)
    with pytest.raises(SplitMoved, match="gen as G1 .0.4., G2 .0.6."):
        follow_solve(solved(), old, copy.deepcopy(old))


def test_a_split_the_draft_draws_otherwise_is_refused():
    one, two, even = draft(), draft(), draft()
    in_two(two)
    in_two(even)
    for uid in ("G1", "G2"):
        even["units"][uid]["pypsa_share"] = 0.5
    _check_splits(two, two, copy.deepcopy(two))
    _check_splits(one, two, one)  # the user's own drawing
    for record, mine, new in ((one, one, two), (two, two, even)):
        with pytest.raises(SplitMoved, match="Draft the campus file again"):
            _check_splits(record, mine, new)


def test_a_split_unit_the_user_joined_and_renamed_stays_once_the_project_has_one():
    record, mine = draft(), draft()
    in_two(record)
    mine["units"]["ENGINE"] = mine["units"].pop("GEN")
    out = follow_solve(solved(), record, mine)
    assert out.campus == mine and out.notes == []


# ── what tells the app's values from typed ones ─────────────────────────────


@pytest.mark.parametrize(
    "x, y, same",
    [
        (1.0, 1.0 + 1e-12, True),
        (1.0, 1.001, False),
        (1.0, "1.0", False),
        (10**400, 1.0, False),
        ("a", "a", True),
        ({"a": 1.0}, {"a": 1.0 + 1e-12}, True),
        ({"a": 1.0}, {"b": 1.0}, False),
        ({"a": 1.0}, ["a"], False),
        ([1.0], 1.0, False),
        ([1.0], [1.0, 2.0], False),
        ([1.0, 2.0], [1.0, 3.0], False),
        ([1.0], (1.0 + 1e-12,), True),
    ],
)
def test_two_values_are_the_same(x, y, same):
    assert _same(x, y) is same and _same(y, x) is same


@pytest.mark.parametrize(
    "edit",
    [
        dict(sk_max_mva=typed(3000.0)),
        dict(sk_min_mva=a(2500.0)),
        dict(sk_max_mva=a(2500.0), sk_min_mva=a(2500.0)),
        dict(rx_min=a(0.2)),
        dict(rx_max=a(0.2), rx_min=a(0.2)),
    ],
    ids=[
        "from a datasheet",
        "a lower minimum",
        "no typical level",
        "another R/X",
        "no typical R/X",
    ],
)
def test_a_typed_grid_level_is_not_the_apps_without_a_record(edit):
    out = follow({}, BIGGER, lambda c: c["pcc"].update(edit), record=False)
    grid = {f: v for f, v in out.campus["pcc"].items() if f[:2] in ("sk", "rx")}
    was = {**draft()["pcc"], **edit}
    assert grid == {f: was[f] for f in grid} and len(grid) == 4
    assert ("poc", "sk_max_mva") in what(out, "kept")


def trafo(sn, tag=a):
    """The drafted data of a transformer of ``sn`` MVA, whatever its size."""
    vk, vkr = _trafo_class(sn)
    data = (sn, vk, vkr, PFE_KW_PER_MVA * sn, I0_PERCENT)
    return dict(zip(_TRAFO, map(tag, data)))


@pytest.mark.parametrize(
    "data, follows",
    [(trafo(40.0), True), (trafo(45.0), False), (trafo(40.0, typed), False)],
    ids=["as drafted", "no standard size", "from a datasheet"],
)
def test_a_transformer_is_the_apps_by_its_size_and_its_tags(data, follows):
    out = follow(
        {}, BIGGER, lambda c: c["transformers"]["TIE"].update(data), record=False
    )
    tie = out.campus["transformers"]["TIE"]
    want = draft(**BIGGER)["transformers"]["TIE"] if follows else data
    assert {f: tie[f] for f in _TRAFO} == {f: want[f] for f in _TRAFO}
    assert (("tie", "sn_mva") in what(out, "kept")) is not follows


@pytest.mark.parametrize("length", [a(3.0), typed(TIE_KM)], ids=["another", "typed"])
def test_a_tie_with_a_length_of_its_own_is_not_the_apps_without_a_record(length):
    def tie(p_nom):
        return {"extra": [("Link", "tie2", dict(bus0="mv", bus1="far", p_nom=p_nom))]}

    out = follow(
        tie(9.0),
        tie(15.0),
        lambda c: c["cables"]["TIE2"].update(length_km=length),
        record=False,
    )
    assert out.campus["cables"]["TIE2"]["length_km"] == length
    assert ("tie2", "max_i_ka") in what(out, "kept")
    plain = follow(tie(9.0), tie(15.0), record=False)
    assert plain.campus == draft(**tie(15.0))


@pytest.mark.parametrize("pf, follows", [(None, True), (typed(0.9), False)])
def test_a_load_is_the_apps_while_its_power_factor_is(pf, follows):
    out = follow(
        {},
        {"load": 8.0},
        lambda c: c["units"]["IT"].update({"pf": pf} if pf else {}),
        record=False,
    )
    assert out.campus["units"]["IT"]["p_mw"] == a(8.0 if follows else 5.0, "project")


def test_elements_without_a_name_are_matched_by_their_ids():
    old = draft()
    line = old["cables"]["FEEDER"]
    for eid in ("SPARE_1", "SPARE_2"):
        old["cables"][eid] = {f: v for f, v in line.items() if f != "pypsa_name"}
    new = copy.deepcopy(old)
    new["cables"]["SPARE_2"]["max_i_ka"] = a(9.0)
    assert merge_campus(old, old, new).campus == new
    mine = copy.deepcopy(old)
    mine["cables"]["SPARE_1"]["max_i_ka"] = typed(9.0)
    with pytest.raises(CampusMergeRefused, match="builds the cable “SPARE_1”, but you"):
        merge_campus(old, mine, draft())


def test_what_goes_without_a_record_is_what_the_app_drafted():
    out = follow({"extra": COUPLER}, {}, record=False)
    assert out.campus == draft()  # the bus too, which has no rating
    words = refusal(
        {},
        {"bess": 0.0},
        lambda c: c["units"]["BESS"].update(s_mva=a(99.0)),
        record=False,
    )
    assert "“bess”, but you typed data" in words


def test_a_tie_no_longer_built_goes_without_a_record():
    tie = [("Link", "tie2", dict(bus0="mv", bus1="far", p_nom=9.0))]
    out = follow({"extra": tie}, {}, record=False)
    assert out.campus == draft() and what(out, "removed") == {("tie2", None)}


@pytest.mark.parametrize("value", [a(2.0), typed(2.0)], ids=["assumed", "typed"])
def test_island_data_typed_after_the_first_run_without_a_record_is_typed(value):
    first = follow({"island": settings()}, {"island": settings()}, record=False)
    assert "island" not in first.record["units"]["BESS"]
    mine = copy.deepcopy(first.campus)
    mine["units"]["BESS"]["island"]["droop_pct"] = value
    gone = draft(island=settings(), bess=0.0)
    if value["source"] == "assumed":
        assert merge_campus(first.record, mine, gone).campus == gone
        return
    with pytest.raises(CampusMergeRefused, match="“bess”, but you typed data"):
        merge_campus(first.record, mine, gone)


def with_block(pf):
    """The drafted generator with a rated power factor of ``pf`` in its block."""
    block = _default_block("genset")
    block["cos_phi_r"] = a(pf)
    return block


@pytest.mark.parametrize("over, follows", [(0.8, True), (0.9, True), (0.85, False)])
def test_a_rating_is_the_apps_over_its_constant_or_the_stated_power_factor(
    over, follows
):
    out = follow(
        {},
        BIGGER,
        lambda c: c["units"]["GEN"].update(
            s_mva=a(10.0 / over), island=with_block(0.9)
        ),
        record=False,
    )
    gen = out.campus["units"]["GEN"]
    want = (20.0, 20.0 / 0.9) if follows else (10.0, 10.0 / 0.85)
    assert (gen["p_mw"]["value"], gen["s_mva"]["value"]) == pytest.approx(want)


@pytest.mark.parametrize("bad", ["kind", "p_mw", "island"])
def test_a_rating_that_cannot_be_worked_out_is_not_the_apps(bad):
    unit = draft()["units"]["GEN"]
    unit["s_mva"] = a(99.0)
    if bad != "island":
        del unit[bad]
    else:
        unit["island"] = {"control": "no such control"}
    assert written_by_hand({"units": {"GEN": unit}})


# ── a typed kind ────────────────────────────────────────────────────────────


def test_a_typed_kind_is_kept_and_named_while_the_size_follows():
    def edit(c):
        c["units"]["PV"]["kind"] = "wind"

    out = follow({"pv": 8.0}, {"pv": 12.0}, edit)
    assert out.campus["units"]["PV"]["kind"] == "wind"
    assert out.campus["units"]["PV"]["p_mw"]["value"] == 12.0
    (note,) = [x for x in out.notes if x["field"] == "kind"]
    assert (note["what"], note["from"], note["to"]) == ("kept", "wind", "pv")
    twice = merge_campus(out.record, out.campus, draft(pv=12.0))
    assert twice.campus == out.campus and note in twice.notes


def test_a_kind_both_sides_changed_or_nobody_can_tell_is_refused():
    def edit(c):
        c["units"]["PV"]["kind"] = "wind"

    old, new = draft(pv=8.0), draft(pv=8.0)
    mine = copy.deepcopy(old)
    edit(mine)
    new["units"]["PV"]["kind"] = "genset"
    for record, now in ((old, new), (None, old)):
        with pytest.raises(
            CampusMergeRefused,
            match="The kind of “pv” is wind in the campus file and (genset|solar PV) in the solved",
        ):
            merge_campus(record, mine, now)


def kind(unit, name, **fields):
    """The user types another kind for a unit, with the data that kind needs."""

    def edit(c):
        u = c["units"][unit]
        u["kind"] = name
        for f, v in fields.items():
            u.pop(f) if v is None else u.update({f: v})

    return edit


def test_a_unit_the_record_does_not_know_with_another_kind_is_refused_by_name():
    old = draft()
    mine = draft(pv=8.0)
    mine["units"]["PV"]["kind"] = "wind"
    with pytest.raises(
        CampusMergeRefused, match="kind of “pv” is wind .* and you typed data for it"
    ):
        merge_campus(old, mine, draft(pv=8.0))


LOAD = dict(k_sc=None, rx_sc=None, s_mva=None, pf=typed(0.9))
FLAT = dict(k_sc=None, rx_sc=None, e_mwh=typed(2.0), island={"it_load": ["IT"]})


@pytest.mark.parametrize(
    "unit, now, fields, words",
    [
        ("PV", "load", LOAD, "“pv” is load in the campus file and solar PV in"),
        ("IT", "pv", dict(pf=None, s_mva=typed(9.0), k_sc=typed(1.1), rx_sc=typed(0.1)),
         "“it” is solar PV in the campus file and load in"),
        ("BESS", "pv", dict(e_mwh=None), "“bess” is solar PV in the campus file and battery storage in"),
        ("PV", "bess", dict(e_mwh=typed(16.0)), "“pv” is battery storage in the campus file and solar PV in"),
        ("BESS", "ups", FLAT, "“bess” is UPS in the campus file and battery storage in"),
        ("PV", "fuel_cell", {}, "“pv” is fuel cell in the campus file and solar PV in"),
    ],
)  # fmt: skip
def test_a_typed_kind_whose_hours_the_project_does_not_have_is_refused(
    unit, now, fields, words
):
    with pytest.raises(
        CampusMergeRefused,
        match=f"The kind of {words} the solved project, and the checks cannot read",
    ):
        follow({"pv": 8.0}, {"pv": 8.0}, kind(unit, now, **fields))


def test_a_kind_the_project_changed_is_not_looked_up_as_a_typed_one():
    """The old kind is in no table that holds the unit now."""
    old = draft()
    old["units"]["GEN"] = {**old["units"]["BESS"], "pypsa_name": "gen"}
    out = follow_solve(solved(), old, old)
    assert out.campus == draft() and ("gen", "kind") in what(out, "updated")


def test_a_typed_kind_equal_to_the_new_draft_needs_no_line():
    old, new = draft(pv=8.0), draft(pv=8.0)
    mine = copy.deepcopy(old)
    kind("PV", "wind")(mine)
    new["units"]["PV"]["kind"] = "wind"
    out = merge_campus(old, mine, new)
    assert out.campus == mine and out.notes == []


@pytest.mark.parametrize("mva", [8.0 / 0.95, 8.0 / 0.8])
def test_a_kept_kind_has_its_own_fields_and_power_factor(mva):
    """Solar typed as a genset: the MVA follows at 0.8, and the draft's k_sc does not come back."""
    edit = kind("PV", "genset", k_sc=None, xd_pp=typed(0.2), s_mva=a(mva, "calculated"))
    old = draft(pv=8.0)
    out = follow({"pv": 8.0}, {"pv": 12.0}, edit)
    unit = out.campus["units"]["PV"]
    assert "k_sc" not in unit and unit["xd_pp"] == typed(0.2)
    assert unit["p_mw"] == a(12.0, "project") and unit["s_mva"][
        "value"
    ] == pytest.approx(15.0)
    assert what(out, "kept") == {("pv", "kind")}
    assert what(out, "check") == {("pv", "xd_pp")}  # typed on an MVA that moved
    again = merge_campus(out.record, out.campus, draft(pv=12.0))
    assert again.campus == out.campus and what(again, "kept") == {("pv", "kind")}
    assert what(again, "updated") == set() and what(again, "check") == set()
    back = merge_campus(again.record, again.campus, draft(pv=8.0))
    assert back.campus["units"]["PV"]["s_mva"]["value"] == pytest.approx(10.0)
    assert old["units"]["PV"]["s_mva"]["value"] == pytest.approx(8.0 / 0.95)


def test_a_typed_size_of_a_kept_kind_stays_too():
    edit = kind(
        "PV", "genset", k_sc=None, xd_pp=typed(0.2), p_mw=typed(5.0), s_mva=typed(7.0)
    )
    out = follow({"pv": 8.0}, {"pv": 12.0}, edit)
    unit = out.campus["units"]["PV"]
    assert (unit["p_mw"], unit["s_mva"]) == (typed(5.0), typed(7.0))
    assert ("pv", "p_mw") in what(out, "kept")


def test_a_kept_kind_keeps_the_island_block_of_the_file_and_of_the_record():
    first, block = draft(island=settings(), pv=8.0), _default_block("genset")
    first["units"]["PV"]["island"] = {"control": "gfl_pq"}
    mine = copy.deepcopy(first)
    kind("PV", "genset", k_sc=None, xd_pp=typed(0.2), island=block)(mine)
    new = copy.deepcopy(first)
    new["units"]["PV"]["island"] = {"control": "gfl_fw"}
    out = merge_campus(first, mine, new)
    assert out.campus["units"]["PV"]["island"] == block
    assert out.record["units"]["PV"]["island"] == {"control": "gfl_pq"}


def test_a_typed_kind_leaves_the_hourly_balance_as_it_was():
    old = draft(pv=8.0)
    mine = copy.deepcopy(old)
    kind("PV", "wind")(mine)
    n = solved(pv=8.0)
    n.generators_t.p["pv"] = [3.0, 1.0]
    plain, kept = (follow_solve(n, old, f) for f in (old, mine))
    assert (
        kept.balance == plain.balance and kept.campus["units"]["PV"]["kind"] == "wind"
    )
    for f in (plain, kept):
        hourly, _ = campus_hourly(n, {"campus": f.campus})
        assert list(hourly.loc[hourly["unit_id"] == "PV", "p_mw"]) == [3.0, 1.0]


@pytest.mark.parametrize("low", [-1.0, -2e-3, -5e-4, 0.0])
def test_a_typed_kind_is_refused_when_the_solved_hours_take_power(low):
    old, n = draft(pv=8.0), solved(pv=8.0)
    n.generators_t.p["pv"] = [3.0, low]
    mine = copy.deepcopy(old)
    kind("PV", "wind")(mine)
    follow_solve(n, old, old)  # the project's own kind is not refused
    if low >= -5e-4:  # nothing, or the solver's noise
        assert follow_solve(n, old, mine).campus["units"]["PV"]["kind"] == "wind"
        return
    with pytest.raises(
        CampusMergeRefused,
        match="The kind of “pv” is wind in the campus file and solar PV in the solved project, and it takes power "
        "in some of its solved hours. Change its kind in the campus file.",
    ):
        follow_solve(n, old, mine)


def test_a_genset_of_a_link_cannot_be_typed_as_solar():
    n = solved()
    n.add("Bus", "gas", carrier="gas")
    n.add("Link", "engine", bus0="gas", bus1="mv", carrier="hydrogen engine", p_nom=9.0)
    n.links_t.p0["engine"], n.links_t.p1["engine"] = [0.0, 0.0], [0.0, 0.0]
    old = draft_campus(n, f_hz=50).spec["campus"]
    (uid,) = [i for i, u in old["units"].items() if u["pypsa_name"] == "engine"]
    assert old["units"][uid]["kind"] == "genset"
    mine = copy.deepcopy(old)
    kind(uid, "pv", xd_pp=None, k_sc=typed(1.1))(mine)
    with pytest.raises(
        CampusMergeRefused,
        match="“engine” is solar PV in the campus file and genset in",
    ):
        follow_solve(n, old, mine)


# ── empty sections and island edits ─────────────────────────────────────────


def test_an_empty_section_of_the_file_takes_a_new_branch():
    new = draft()
    old = {f: v for f, v in draft().items() if f != "cables"}
    mine = {**copy.deepcopy(old), "cables": None}
    assert merge_campus(old, mine, new).campus == new
    assert merge_campus(old, mine, copy.deepcopy(old)).campus == mine


def test_a_section_that_loses_its_last_element_is_empty():
    out = merge_campus(draft(), draft(), {**draft(), "units": {}})
    assert out.campus == {**draft(), "units": {}}


def test_a_section_the_file_leaves_empty_is_not_a_fault():
    out = merge_campus(None, {**draft(), "units": None}, draft())
    assert out.campus == {**draft(), "units": None}
    assert {x[1] for x in left(out)} == {"bess", "gen", "it"}


def test_island_data_the_app_applies_counts_as_the_apps():
    old = draft(island=settings())
    mine = copy.deepcopy(old)
    mine["units"]["STORE"] = mine["units"].pop("BESS")
    mine["units"]["STORE"]["island"]["i_max_pu"] = typed(1.4)
    applied = copy.deepcopy(mine)
    block = applied["units"]["STORE"]["island"]
    block["droop_pct"], block["added"] = a(2.0), a(1.0)
    del block["tau_f_s"]
    record = follow_island_edit(old, mine, applied)
    kept = record["units"]["STORE"]["island"]
    want = {**block, "i_max_pu": BESS["i_max_pu"]}
    assert kept == want
    assert old["units"]["BESS"]["island"]["droop_pct"] == BESS["droop_pct"]
    without = copy.deepcopy(old)
    del without["units"]["BESS"]["island"]
    assert "island" not in follow_island_edit(without, mine, applied)["units"]["STORE"]
    bare = copy.deepcopy(mine)
    del bare["units"]["STORE"]["island"]
    all_new = follow_island_edit(old, bare, applied)["units"]["STORE"]["island"]
    assert all_new == {**block, "tau_f_s": BESS["tau_f_s"]}
    del without["units"]["BESS"]
    assert follow_island_edit(without, mine, applied)["units"].keys() == {"GEN", "IT"}


def test_a_battery_with_applied_settings_goes_with_the_solve():
    old = draft(island=settings())
    mine = copy.deepcopy(old)
    mine["units"]["BESS"]["island"]["droop_pct"] = a(2.0)
    new = draft(island=settings(), bess=0.0)
    with pytest.raises(CampusMergeRefused, match="bess.*you typed data"):
        merge_campus(old, mine, new)
    assert (
        "BESS"
        not in merge_campus(follow_island_edit(old, old, mine), mine, new).campus[
            "units"
        ]
    )


# ── one element for several links of the project ────────────────────────────


def tied(*names, mw=9.0):
    """The draft with a cable FAR to MV for the links ``names``: one element."""
    c = draft()
    own = {"pypsa_name": names[0]} if len(names) == 1 else {"pypsa_names": [*names]}
    c["cables"][names[0].upper()] = {
        "from_bus": "MV",
        "to_bus": "FAR",
        **own,
        "length_km": a(TIE_KM),
        "r_ohm_per_km": a(0.1),
        "x_ohm_per_km": a(0.1),
        "c_nf_per_km": a(0.0),
        "max_i_ka": a(mw / 10, "calculated"),
    }
    return c


def test_an_element_follows_the_links_the_project_now_calls_one_connection():
    one, both = tied("t1"), tied("t1", "t2", mw=20.0)
    out = merge_campus(one, one, both)
    assert out.campus == both and out.record == both
    assert {("t1, t2", "pypsa_names"), ("t1, t2", "max_i_ka")} == what(out, "updated")
    back = merge_campus(out.record, out.campus, one)
    assert back.campus == one and ("t1", "pypsa_names") in what(back, "updated")


def test_two_elements_that_became_one_connection_leave_one():
    two = tied("t1")
    two["cables"]["T2"] = {**tied("t2")["cables"]["T2"]}
    both = tied("t1", "t2", mw=20.0)
    out = merge_campus(two, two, both)
    assert out.campus == both and [n["id"] for n in out.notes if n["what"] == "removed"] == ["T2"]  # fmt: skip
    mine = copy.deepcopy(two)
    mine["cables"]["T2"]["length_km"] = typed(0.4)
    with pytest.raises(
        CampusMergeRefused,
        match="“t1, t2” as one connection.*typed data for the cable “t2”",
    ):
        merge_campus(two, mine, both)


def test_one_connection_that_became_two_adds_the_second():
    both = tied("t1", "t2", mw=20.0)
    two = tied("t1")
    two["cables"]["T2"] = {**tied("t2")["cables"]["T2"], "to_bus": "POC"}
    two["cables"]["T2"]["from_bus"] = "MV"
    out = merge_campus(both, both, two)
    assert out.campus["cables"]["T1"] == two["cables"]["T1"]
    assert {n["id"] for n in out.notes if n["what"] == "added"} == {"T2"}


def test_links_the_user_named_stay_and_their_typed_data_follows_the_element():
    """The order of the links says nothing; a list the user changed is theirs."""
    old = tied("t1", "t2")
    mine = copy.deepcopy(old)
    mine["cables"]["T1"]["pypsa_names"] = ["t2", "t1"]
    mine["cables"]["T1"]["length_km"] = typed(0.4)
    out = merge_campus(old, mine, tied("t1", "t2", mw=20.0))
    cable = out.campus["cables"]["T1"]
    assert cable["pypsa_names"] == ["t2", "t1"] and cable["length_km"] == typed(0.4)
    assert not {n for n in what(out, "kept") if n[1] == "pypsa_names"}
    mine["cables"]["T1"]["pypsa_names"] = ["t1", "other"]
    out = merge_campus(old, mine, tied("t1", "t2", mw=20.0))
    assert out.campus["cables"]["T1"]["pypsa_names"] == ["t1", "other"]
    assert ("t1, t2", "pypsa_names") in what(out, "kept")


def test_links_match_without_a_record_too():
    both = tied("t1", "t2", mw=20.0)
    out = merge_campus(None, tied("t1", "t2"), both)
    assert out.campus == both


# ── what an earlier version of the draft marked as assumed ──────────────────


def remarked(campus):
    """``campus`` with every source ``assumed``, as the app wrote before it named the origin."""
    if isinstance(campus, dict):
        if campus.keys() == {"value", "source"}:
            return {**campus, "source": "assumed"}
        return {k: remarked(v) for k, v in campus.items()}
    return campus


@pytest.mark.parametrize("record", [True, False], ids=["record", "no record"])
def test_a_file_with_the_old_marks_follows_and_a_mark_alone_makes_no_line(record):
    old = remarked(draft())
    same = merge_campus(old if record else None, old, draft())
    assert same.campus == old and same.notes == []
    for before in (
        merge_campus(old if record else None, old, draft()).record,
        same.record,
    ):
        out = merge_campus(before, same.campus, draft(**BIGGER))
        assert remarked(out.campus) == remarked(draft(**BIGGER))
        assert not what(out, "kept")


@pytest.mark.parametrize("source", ["user", "measured", "datasheet"])
def test_a_value_with_a_source_of_the_users_stays(source):
    def edit(c):
        c["units"]["GEN"]["p_mw"] = a(11.0, source)

    for record in (True, False):
        out = follow({}, BIGGER, edit, record=record)
        assert out.campus["units"]["GEN"]["p_mw"] == a(11.0, source)
        assert ("gen", "p_mw") in what(out, "kept")


# ── the kind of a load ──────────────────────────────────────────────────────


def with_kind(kind, **kw):
    c = draft(**kw)
    if kind is not None:
        c["units"]["IT"]["load_kind"] = kind
    return c


TEMPLATE, USERS = {"value": "it", "source": "template"}, a("cooling", "user")


@pytest.mark.parametrize("record", [True, False], ids=["record", "no record"])
@pytest.mark.parametrize("now", [None, a("offices", "template")])
@pytest.mark.parametrize("kind", [None, TEMPLATE, USERS, "cooling", "not_stated"])
def test_the_kind_of_a_load_in_the_file_stays_without_a_line(record, now, kind):
    """The study names a kind that contradicts the site; the merge does not decide it."""
    old = with_kind(kind if kind in (None, TEMPLATE) else TEMPLATE)
    mine = with_kind(kind)
    out = merge_campus(old if record else None, mine, with_kind(now, load=8.0))
    assert out.campus == with_kind(kind, load=8.0)
    assert not {n for n in out.notes if n["field"] == "load_kind"}


def test_the_default_power_factor_goes_with_the_kind_the_file_has():
    mine, new = draft(), with_kind(TEMPLATE, load=8.0)
    new["units"]["IT"]["pf"] = a(0.98)
    for record in (mine, None):
        out = merge_campus(record, mine, copy.deepcopy(new))
        assert out.campus == draft(load=8.0)
        assert merge_campus(out.record, out.campus, copy.deepcopy(new)).notes == []
    new["units"]["IT"]["pf"] = a(0.9, "project")
    out = merge_campus(mine, mine, new)
    assert out.campus["units"]["IT"]["pf"] == a(0.9, "project")


def test_a_load_with_a_kind_of_the_template_goes_and_one_of_the_users_does_not():
    gone = draft()
    del gone["units"]["IT"]
    out = merge_campus(with_kind(None), with_kind(None), with_kind(TEMPLATE))
    assert "IT" not in merge_campus(out.record, out.campus, gone).campus["units"]
    out = merge_campus(with_kind(TEMPLATE), with_kind(USERS), with_kind(TEMPLATE))
    with pytest.raises(CampusMergeRefused, match="“it”.*you typed data"):
        merge_campus(out.record, out.campus, gone)


def test_the_state_of_the_app_is_written_into_the_draft():
    def state(units):
        units["IT"]["load_kind"] = TEMPLATE

    first = draft()
    del first["units"]["IT"]
    out = follow_solve(solved(), first, first, state=state)
    assert out.campus["units"]["IT"] == with_kind(TEMPLATE)["units"]["IT"]


# ── switches ────────────────────────────────────────────────────────────────


def switched(position="closed", **ends):
    c = draft()
    c["buses"]["FAR_B"] = {"vn_kv": 20.0}
    c["switches"] = {
        "BC-20": {
            "kind": "bus_coupler",
            "from_bus": "FAR",
            "to_bus": "FAR_B",
            "normal_position": position,
            **ends,
        }
    }
    return c


@pytest.mark.parametrize("position", ["open", "closed"])
def test_a_file_with_switches_follows_and_keeps_them(position):
    mine = switched(position)
    out = follow_solve(solved(**BIGGER), draft(), mine)
    assert out.campus["switches"] == mine["switches"]
    assert out.campus["units"] == draft(**BIGGER)["units"]


def test_a_bus_or_branch_a_switch_names_is_not_removed():
    mine, new = switched(), draft()
    for s, i in (("buses", "FAR"), ("cables", "FEEDER"), ("units", "IT")):
        del new[s][i]
    with pytest.raises(CampusMergeRefused, match="the bus “far”, but “BC-20”"):
        merge_campus(draft(), mine, new)
    mine["interlocks"] = {"K1": {"members": ["BC-20", "FEEDER"], "rule": "one"}}
    with pytest.raises(CampusMergeRefused, match="the cable “feeder”, but “K1”"):
        merge_campus(draft(), mine, new)


def test_a_new_branch_beside_a_switch_is_refused():
    mine = switched(from_bus="MV", to_bus="FAR")
    del mine["cables"]["FEEDER"]
    old = draft()
    del old["cables"]["FEEDER"]
    with pytest.raises(CampusMergeRefused, match="the switch “BC-20”.*count twice"):
        merge_campus(old, mine, draft())


# ── a unit that the solve does not build ────────────────────────────────────


def test_a_typed_unit_the_solve_does_not_build_stays_and_is_named():
    old = draft()
    mine = copy.deepcopy(old)
    mine["units"]["BESS"]["k_sc"] = typed(1.4)
    new = draft(bess=0.0)
    out = merge_campus(old, mine, new, unbuilt={"bess"})
    assert out.campus["units"]["BESS"] == mine["units"]["BESS"]
    assert what(out, "not_built") == {("bess", None)} and not what(out, "removed")
    again = merge_campus(out.record, out.campus, new, unbuilt={"bess"})
    assert again.campus == out.campus and again.record == out.record
    back = merge_campus(again.record, again.campus, draft(bess=20.0))
    unit = back.campus["units"]["BESS"]
    assert unit["p_mw"] == a(20.0, "project") and unit["k_sc"] == typed(1.4)


def test_an_untouched_unit_the_solve_does_not_build_goes_and_a_deleted_one_is_refused():
    old, new = draft(), draft(bess=0.0)
    assert merge_campus(old, old, new, unbuilt={"bess"}).campus == new
    mine = copy.deepcopy(old)
    mine["units"]["BESS"]["k_sc"] = typed(1.4)
    with pytest.raises(CampusMergeRefused, match="bess.*you typed data"):
        merge_campus(old, mine, new)


def test_the_solved_project_says_which_units_it_does_not_build():
    n = solved(bess=0.0)
    mine = draft()
    mine["units"]["BESS"]["k_sc"] = typed(1.4)
    out = follow_solve(n, draft(), mine)
    assert what(out, "not_built") == {("bess", None)}


# ── what an earlier merge must not forget ───────────────────────────────────


def test_a_typed_power_factor_with_the_apps_tag_survives_the_next_merges():
    old, mine = draft(), draft()
    mine["units"]["IT"]["pf"] = a(0.9)
    out = merge_campus(old, mine, draft())
    assert out.campus == mine and out.record["units"]["IT"]["pf"] == a(0.95)
    new = draft()
    new["units"]["IT"]["pf"] = a(0.99, "project")
    out = merge_campus(out.record, out.campus, new)
    assert out.campus["units"]["IT"]["pf"] == a(0.9)
    assert ("it", "pf") in what(out, "kept")


PROJECT = frozenset({"poc", "mv", "far", "tie", "feeder", "gen", "bess", "pv", "it"})


def test_a_unit_left_out_stays_so_through_a_solve_that_does_not_build_it():
    mine = draft()
    del mine["units"]["GEN"]
    names = {"left_out": {"units": ["gen", "never"]}, "restored": {}}
    record = copy.deepcopy(mine)
    gone = merge_campus(record, mine, draft(gen=0.0), names=names, project=PROJECT)
    assert gone.names["left_out"] == {"units": ["gen"]}
    back = merge_campus(
        gone.record, gone.campus, draft(), names=gone.names, project=PROJECT
    )
    assert back.campus == mine and left(back) == {("units", "gen", 10.0)}
    # the project has it no longer, or the file has it again: the name goes
    out = merge_campus(record, mine, draft(gen=0.0), names=names, project={"mv"})
    assert out.names["left_out"] == {}
    out = merge_campus(draft(), draft(), draft(), names=names, project=PROJECT)
    assert out.names["left_out"] == {}


def test_a_removed_unit_is_refused_also_after_a_solve_that_did_not_build_it():
    mine = draft()
    del mine["units"]["GEN"]
    gone = merge_campus(draft(), mine, draft(gen=0.0), project=PROJECT)
    assert gone.campus == {**mine} and gone.notes == []
    with pytest.raises(CampusMergeRefused, match="“gen”.*removed from the campus"):
        merge_campus(gone.record, gone.campus, draft(), project=PROJECT)
    out = merge_campus(draft(), mine, draft(gen=0.0), project=PROJECT - {"gen"})
    assert "GEN" not in out.record["units"]


def test_a_unit_that_went_with_the_solve_comes_back_without_a_refusal():
    gone = merge_campus(draft(), draft(), draft(gen=0.0), project=PROJECT)
    back = merge_campus(gone.record, gone.campus, draft(), project=PROJECT)
    assert back.campus["units"].keys() == draft()["units"].keys()


def test_the_solved_project_gives_the_names():
    mine = draft()
    del mine["units"]["GEN"]
    names = {"left_out": {"units": ["gen"]}, "restored": {}}
    n = solved(gen=0.0)
    n.generators_t.p["gen"] = 0.0
    n.storage_units_t.p["bess"] = [15.0, 3.0]
    n.links_t.p0["tie"], n.links_t.p1["tie"] = [10.0, -2.0], [-10.0, 2.0]
    out = follow_solve(n, copy.deepcopy(mine), mine, names=names)
    assert out.names["left_out"] == {"units": ["gen"]}


def test_a_load_and_a_generator_of_one_name_follow_each_their_own():
    extra = {"extra": [("Load", "gen", dict(bus="far", p_set=2.0))]}
    old, new = draft(**extra), draft(gen=20.0, **extra)
    out = merge_campus(old, old, new)
    assert out.campus == new and not what(out, "kept")
    _check_splits(old, old, new)
    # the generator goes: the load is not taken for it
    out = merge_campus(old, old, draft(gen=0.0, **extra))
    assert {u["kind"] for u in out.campus["units"].values() if u["pypsa_name"] == "gen"} == {"load"}  # fmt: skip


def test_a_line_and_a_link_of_one_name_are_not_one_element_drawn_twice():
    extra = {
        "extra": [("Link", "feeder", dict(bus0="mv", bus1="far", p_nom=9.0))],
    }
    old, new = draft(**extra), draft(line=80.0, **extra)
    out = merge_campus(old, old, new)
    assert out.campus == new and not what(out, "kept")


def test_a_file_written_by_hand_gets_no_field_it_lacks():
    mine = draft()
    for unit in mine["units"].values():
        unit["p_mw"] = typed(unit["p_mw"]["value"])
    del mine["units"]["GEN"]["xd_pp"]
    mine["units"]["GEN"].update(kind="pv", k_sc=typed(1.2))
    assert written_by_hand(mine)
    out = merge_campus(None, mine, draft())
    assert out.campus == mine
    again = merge_campus(out.record, out.campus, draft())
    assert again.campus == mine


def test_the_removed_element_of_one_connection_names_what_it_is_now():
    two = tied("t1")
    two["cables"]["T2"] = {**tied("t2")["cables"]["T2"]}
    out = merge_campus(two, two, tied("t1", "t2"))
    (note,) = [n for n in out.notes if n["what"] == "removed"]
    assert (note["name"], note["to"]) == ("t2", "t1, t2")
