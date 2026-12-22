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
from gridspine.producers.campus import draft_campus
from gridspine.producers.campus_merge import CampusMergeRefused, merge_campus
from gridspine.schema.island import validate_island_config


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


def hub(gen=10.0, bess=10.0, trafo=40.0, pv=0.0, line=50.0, sk=None, extra=()):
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
    n.add("Load", "it", bus="far", p_set=5.0)
    for cls, name, kw in extra:
        n.add(cls, name, **kw)
    return n


def draft(island=None, **kw):
    return draft_campus(hub(**kw), island=island, f_hz=50).spec["campus"]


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
    assert {("gen", "p_mw"), ("gen", "s_mva"), ("tie", "sn_mva"), ("feeder", "max_i_ka")} <= what(out, "updated")


def test_the_grid_fault_level_follows():
    out = follow({}, BIGGER)
    assert out.campus == draft(**BIGGER)
    assert ("poc", "sk_max_mva") in what(out, "updated")


def test_there_and_back_gives_the_first_file_again():
    there = follow({}, BIGGER)
    back = merge_campus(there.record, there.campus, draft())
    assert back.campus == draft() and ("pv", None) in what(back, "removed")
    again = merge_campus(back.record, back.campus, draft(**BIGGER))
    assert again.campus == draft(**BIGGER)  # removed by the app, so not "deleted by the user"


def test_a_second_merge_changes_nothing():
    once = follow({}, BIGGER, lambda c: c["units"]["GEN"].update(p_mw=a(12.0), s_mva=a(15.0)))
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
    assert out.campus["units"]["PV"]["bus"] == "HALL" and "BESS" not in out.campus["units"]
    assert not what(out, "kept")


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
    assert "pv (8 MW)" in words and "you removed" in words


def test_a_unit_on_a_bus_the_file_lacks_is_refused_by_name():
    more = [("Bus", "new", dict(v_nom=20.0, carrier="AC", eh_poc=False)),
            ("Link", "tie2", dict(bus0="mv", bus1="new", p_nom=9.0)),
            ("Generator", "gen2", dict(bus="new", carrier="diesel", p_nom=9.0))]  # fmt: skip
    words = refusal({}, {"extra": more})
    assert "bus new" in words and "gen2" in words and "tie2" in words


def test_every_reason_is_named_at_once():
    def edit(c):
        del c["units"]["PV"]
        c["units"]["BESS"]["k_sc"] = typed(1.4)

    words = refusal({"pv": 3.0}, {"pv": 8.0, "bess": 0.0}, edit)
    assert "pv" in words and "bess" in words


@pytest.mark.parametrize("record", [True, False], ids=["record", "no record"])
def test_a_unit_no_longer_built_goes_unless_the_user_typed_in_it(record):
    out = follow({}, {"bess": 0.0}, record=record)
    assert "BESS" not in out.campus["units"] and what(out, "removed") == {("bess", None)}
    assert "BESS" not in out.record["units"]
    words = refusal({}, {"bess": 0.0}, lambda c: c["units"]["BESS"].update(k_sc=typed(1.4)), record)
    assert "bess" in words and "typed by you" in words


def test_a_branch_the_user_deleted_stays_out_and_is_named():
    second = [("Link", "tie2", dict(bus0="mv", bus1="far", p_nom=9.0))]
    out = follow({"extra": second}, {**BIGGER, "extra": second}, lambda c: c["cables"].pop("TIE2"))
    assert "TIE2" not in out.campus["cables"] and what(out, "left_out") == {("tie2", None)}


def test_an_element_the_user_added_stays():
    def edit(c):
        c["cables"]["SPARE"] = copy.deepcopy(c["cables"]["FEEDER"])
        del c["cables"]["SPARE"]["pypsa_name"]
        c["relays"] = [{"name": "R1", "branch": "TIE", "fault_bus": "MV", "timing": "time_delayed",
                        "i_pickup_ka": typed(0.5)}]  # fmt: skip

    for record in (True, False):
        out = follow({}, BIGGER, edit, record)
        assert "SPARE" in out.campus["cables"] and out.campus["relays"][0]["name"] == "R1"


def test_the_frequency_and_name_are_the_files():
    old = draft()
    mine = {**copy.deepcopy(old), "f_hz": 60, "name": "MY_SITE"}
    out = merge_campus(old, mine, draft())
    assert (out.campus["f_hz"], out.campus["name"]) == (60, "MY_SITE") and out.notes == []


# ── the island blocks ────────────────────────────────────────────────────────


@pytest.mark.parametrize("record", [True, False], ids=["record", "no record"])
def test_the_island_block_follows_the_settings(record):
    out = follow({"island": settings()}, {"island": settings(droop_pct=a(1.0))}, record=record)
    assert out.campus["units"]["BESS"]["island"]["droop_pct"] == a(1.0)
    assert what(out, "updated") == {("bess", "droop_pct")}


@pytest.mark.parametrize("record", [True, False], ids=["record", "no record"])
def test_a_typed_island_value_stays_and_is_named(record):
    def edit(c):
        c["units"]["BESS"]["island"]["droop_pct"] = typed(2.0)

    out = follow({"island": settings()}, {"island": settings()}, edit, record)
    assert out.campus["units"]["BESS"]["island"]["droop_pct"] == typed(2.0)
    (note,) = [n for n in out.notes if n["what"] == "kept"]
    assert (note["from"], note["to"]) == (2.0, 4.0)


def test_the_mva_uses_the_power_factor_the_file_keeps():
    def edit(c):
        c["units"]["BESS"]["island"]["pf_rated"] = typed(0.8)

    out = follow({"island": settings()}, {"island": settings(), "bess": 20.0}, edit)
    assert out.campus["units"]["BESS"]["s_mva"] == a(25.0)
    again = merge_campus(out.record, out.campus, draft(island=settings(), bess=20.0))
    assert again.campus == out.campus and what(again, "kept") == {("bess", "pf_rated")}


def test_a_new_control_mode_takes_its_own_fields():
    vsm = {k: v for k, v in BESS.items() if k != "tau_f_s"} | {"control": "gfm_vsm", "H_v_s": a(4.0)}
    raw = settings()
    new = validate_island_config(
        {"units": {"bess": vsm, "it": {"kind": "load", "critical": True}},
         "requirements": {"scenarios": ["seamless"], "bridge_s": a(1.0), "sustained_h": a(4.0),
                          "rocof_window_ms": a(500.0), "gfm_margin": a(0.1), "genset_redundancy_n": a(0),
                          "frequency_limits": {"transition": LIMITS, "steady_island": LIMITS}}}
    )  # fmt: skip

    def edit(c):
        c["units"]["BESS"]["island"].update(tau_f_s=typed(0.3), droop_pct=typed(2.0))

    out = follow({"island": raw}, {"island": new}, edit)
    block = out.campus["units"]["BESS"]["island"]
    assert block["control"] == "gfm_vsm" and "tau_f_s" not in block and block["H_v_s"] == a(4.0)
    assert block["droop_pct"] == typed(2.0)
    assert what(out, "dropped") == {("bess", "tau_f_s")}


def test_a_typed_control_mode_keeps_its_block():
    def edit(c):
        block = c["units"]["BESS"]["island"]
        del block["tau_f_s"]
        block.update(control="gfm_vsm", H_v_s=typed(5.0))

    out = follow({"island": settings()}, {"island": settings(droop_pct=a(1.0))}, edit)
    block = out.campus["units"]["BESS"]["island"]
    assert block["control"] == "gfm_vsm" and block["droop_pct"] == a(4.0)
    assert what(out, "kept") == {("bess", "control")}


def test_a_frequency_limit_typed_in_the_file_stays_alone():
    def edit(c):
        c["island"]["frequency_limits"]["transition"]["f_min_hz"] = typed(48.0)

    out = follow({"island": settings()}, {"island": settings()}, edit)
    assert out.campus["island"]["frequency_limits"]["transition"]["f_min_hz"] == typed(48.0)
    assert what(out, "kept") == {("island requirements", "frequency_limits.transition.f_min_hz")}


def test_settings_added_after_the_draft_reach_the_file():
    out = follow({}, {"island": settings()})
    assert out.campus == draft(island=settings())
