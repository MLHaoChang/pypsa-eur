# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
The campus file follows the latest solve at each run (GridSpine coherence 02,
``services.campus_follow``): the record and its hostile forms, the backup, an
edit that lands in between, the sentences, and the run's results against a
fresh draft's.
"""

import copy
import json
import threading
from types import SimpleNamespace

import pandas as pd
import pytest
import yaml
from fastapi import HTTPException

from services import campus_electrical_service as ce
from services import campus_follow as cf
from services import campus_island_cuts as cic
from services import campus_island_tuning as cit
from services import project_registry, project_write_gate, solve_capture
from tests import test_campus_electrical_service as _ces
from tests.test_campus_island_cuts import _campus, _ext_network, _resolve, ext_hub  # noqa: F401

user_and_db = _ces.user_and_db
SETTINGS = {"k": 1, "invest": False}


def file_of(project):
    return ce.campus_dir(project) / ce.CAMPUS_FILE


def record_of(project):
    return ce.campus_dir(project) / cf.RECORD_FILE


def edit(project, change):
    spec = yaml.safe_load(file_of(project).read_text())
    change(spec["campus"])
    ce.save_campus(project, yaml.safe_dump(spec, sort_keys=False))


def size(mw):
    typed = {
        "p_mw": {"value": mw, "source": "datasheet"},
        "s_mva": {"value": 1.2 * mw, "source": "datasheet"},
    }
    return lambda c: c["units"]["BESS"].update(typed)


def plan(project):
    return cf.plan(project, ce._network(project))


def texts(p, kind):
    return [x["text"] for x in p.lines if x["kind"] == kind]


# ── the record ──────────────────────────────────────────────────────────────


def test_a_draft_records_what_it_wrote_and_an_edit_does_not(ext_hub):  # noqa: F811
    drafted = _campus(ext_hub)
    record = {"campus": drafted, "left_out": {}, "restored": {}, "by_hand": False}
    assert cf.read_record(ext_hub) == (record, False)
    edit(ext_hub, size(12.0))
    assert cf.read_record(ext_hub) == (record, False)


DEEP = "[" * 20 + "]" * 20


@pytest.mark.parametrize("text", [
    '{"campus": {"pcc": {}}}', '{"campus": {"pcc": {"bus": "G"}, "island": {"ride_through_storage": 3}}}',
    '{"campus": {"pcc": {"bus": "G"}, "island": {"ride_through_storage": [{}]}}}',
    '{"campus": {"pcc": {"bus": "G"}, "units": {"A": {"island": {"it_load": 3}}}}}',
    '{"campus": {"pcc": {"bus": "G"}, "units": {"A": {"island": {"it_load": [{}]}}}}}',
    "not json", "[]", "{}", '{"campus": []}', '{"campus": {"pcc": 1}}', '{"campus": {"pcc": {"bus": {}}}}',
    '{"campus": {"pcc": {"bus": "G"}, "units": []}}', '{"campus": {"pcc": {"bus": "G"}, "units": {"A": 1}}}',
    '{"campus": {"pcc": {"bus": "G"}, "units": {"A": {"pypsa_name": ["x"]}}}}',
    '{"campus": {"pcc": {"bus": "G"}, "units": {"A": {"island": 3}}}}',
    '{"campus": {"pcc": {"bus": "G"}}, "left_out": []}', '{"campus": {"pcc": {"bus": "G"}}, "left_out": {"units": "gen"}}',
    '{"campus": {"pcc": {"bus": "G"}}, "restored": {"units": [["gen"]]}}', f'{{"campus": {{"pcc": {{"bus": "G"}}, "x": {DEEP}}}}}', "[" * 200_000,
])  # fmt: skip
def test_a_record_that_is_no_campus_counts_as_none_and_the_run_says_so(ext_hub, text):  # noqa: F811
    record_of(ext_hub).write_text(text)
    assert cf.read_record(ext_hub) == (None, True)
    _resolve(ext_hub, bess=20.0)
    p = plan(ext_hub)
    assert p.spec["campus"]["units"]["BESS"]["p_mw"]["value"] == pytest.approx(20.0)
    assert "could not be read" in texts(p, "no_record")[0]


JUNK = (None, 3, "x", [], [{}], {}, {"a": 1}, float("nan"), 10**400)


def _junked(value):
    """``value`` with one node after the other replaced by every ``JUNK``."""
    yield from (copy.deepcopy(j) for j in JUNK)
    if isinstance(value, dict):
        for k in value:
            yield {x: v for x, v in value.items() if x != k}
            for v in _junked(value[k]):
                yield {**value, k: v}


def test_a_record_with_a_misshapen_list_of_links_counts_as_none(tmp_path):
    campus = {"pcc": {"bus": "A"}, "cables": {"C": {"pypsa_names": ["a", "b"]}}}
    path = tmp_path / cf.RECORD_FILE
    path.write_text(json.dumps({"campus": campus}))
    assert cf._read(tmp_path)[0]["campus"] == campus
    for bad in (5, "ab", [1], {"a": 1}):
        campus["cables"]["C"]["pypsa_names"] = bad
        path.write_text(json.dumps({"campus": campus}))
        assert cf._read(tmp_path) == (None, True)


def test_no_record_ends_in_a_server_error(tmp_path):
    """Whatever one node of the record holds: no record, merged, or refused."""
    from gridspine.producers import campus_merge as cm
    from gridspine.producers.campus import draft_campus
    from services.adequacy.island_config import validate
    from tests.test_campus_rated_mva import _BESS, _sidecar

    raw = _sidecar(bess=_BESS)
    raw["requirements"]["ride_through_storage"] = ["bess"]
    drafts = [draft_campus(_ext_network(**kw), island=validate(raw), f_hz=50).spec["campus"]
              for kw in ({}, {"bess": 20.0, "pv2": 5.0})]  # fmt: skip
    good = {
        "campus": drafts[0],
        "left_out": {"units": ["pv2"]},
        "restored": {},
        "by_hand": False,
    }
    seen = {"none": 0, "merged": 0, "refused": 0}
    for junk in _junked(good):
        (tmp_path / cf.RECORD_FILE).write_text(json.dumps(junk))
        record, unreadable = cf._read(tmp_path)
        if record is None:
            assert unreadable
            seen["none"] += 1
            continue
        names = {k: record[k] for k in cf.NAMES}
        try:
            json.dumps(
                cm.merge_campus(
                    record["campus"], drafts[0], drafts[1], names=names
                ).record
            )
            seen["merged"] += 1
        except cm.CampusMergeRefused:
            seen["refused"] += 1
    assert seen["none"] and seen["merged"], seen


def test_an_oversized_record_is_not_read(ext_hub, monkeypatch):  # noqa: F811
    monkeypatch.setattr(cf, "MAX_RECORD_BYTES", record_of(ext_hub).stat().st_size)
    assert cf.read_record(ext_hub)[1] is False
    monkeypatch.setattr(cf, "MAX_RECORD_BYTES", record_of(ext_hub).stat().st_size - 1)
    assert cf.read_record(ext_hub) == (None, True)


def test_a_record_is_read_to_a_fixed_depth():
    v = 1
    for _ in range(cf.MAX_DEPTH):
        v = [v]
    assert cf._shallow(v) and not cf._shallow([v])


def test_a_campus_file_that_would_grow_over_the_limit_is_refused(ext_hub, monkeypatch):  # noqa: F811
    _resolve(ext_hub, pv2=5.0)
    size = len(plan(ext_hub).text.encode())
    monkeypatch.setattr(ce, "MAX_CAMPUS_BYTES", size)
    assert "PV2" in plan(ext_hub).spec["campus"]["units"]
    monkeypatch.setattr(ce, "MAX_CAMPUS_BYTES", size - 1)
    with pytest.raises(cf.FollowRefused, match=f"larger than {size - 1} bytes"):
        cf.plan(ext_hub, ce._network(ext_hub))


def test_the_file_before_its_first_update_is_kept_once(ext_hub):  # noqa: F811
    backup = ce.campus_dir(ext_hub) / cf.BACKUP_FILE
    record_of(ext_hub).unlink()
    before = file_of(ext_hub).read_text()
    _resolve(ext_hub, bess=20.0)
    p = plan(ext_hub)
    assert (
        "saved before the app recorded" in texts(p, "no_record")[0]
        and cf.BACKUP_FILE in texts(p, "no_record")[0]
    )
    assert cf.write(ext_hub, p) and backup.read_text() == before
    record_of(ext_hub).unlink()
    _resolve(ext_hub, bess=30.0)
    assert cf.write(ext_hub, plan(ext_hub)) and backup.read_text() == before


def test_a_first_run_that_changes_nothing_makes_no_backup(ext_hub):  # noqa: F811
    record_of(ext_hub).unlink()
    assert cf.write(ext_hub, plan(ext_hub)) and record_of(ext_hub).exists()
    assert not (ce.campus_dir(ext_hub) / cf.BACKUP_FILE).exists()


def test_an_update_with_a_record_makes_no_backup(ext_hub):  # noqa: F811
    _resolve(ext_hub, bess=20.0)
    assert cf.write(ext_hub, plan(ext_hub))
    assert not (ce.campus_dir(ext_hub) / cf.BACKUP_FILE).exists()


# ── the write ───────────────────────────────────────────────────────────────


def test_an_edit_between_the_plan_and_the_write_wins(ext_hub):  # noqa: F811
    _resolve(ext_hub, bess=20.0)
    p, record = plan(ext_hub), record_of(ext_hub).read_text()
    edit(ext_hub, size(12.0))
    mine = file_of(ext_hub).read_text()
    assert cf.write(ext_hub, p) is False
    assert (
        file_of(ext_hub).read_text() == mine
        and record_of(ext_hub).read_text() == record
    )


def test_a_campus_file_removed_before_the_write_stays_away(ext_hub):  # noqa: F811
    _resolve(ext_hub, bess=20.0)
    p = plan(ext_hub)
    file_of(ext_hub).unlink()
    assert cf.write(ext_hub, p) is False and not file_of(ext_hub).exists()


def test_a_layout_that_cannot_be_read_is_refused_in_its_own_words(ext_hub, monkeypatch):  # noqa: F811
    from services import dc_layout

    def broken(project):
        raise dc_layout.DcLayoutError("no such layout")

    monkeypatch.setattr(ce, "project_layout", broken)
    with pytest.raises(cf.FollowRefused, match="^no such layout$"):
        plan(ext_hub)


def test_a_changed_layout_asks_for_a_new_draft(ext_hub):  # noqa: F811
    (ce.campus_dir(ext_hub) / ce.LAYOUT_DRAFTED_FILE).write_text(
        json.dumps({"sha256": "0" * 64})
    )
    with pytest.raises(
        cf.FollowRefused,
        match="layout of the project changed.*Draft the campus file again",
    ):
        plan(ext_hub)


def unmarked(project):
    """The project no longer says where it meets the grid, so it cannot be drafted."""
    n = _ext_network(bess=20.0)
    n.buses["eh_poc"] = False
    n.export_to_netcdf(str(project_registry.project_dir(project) / "network.nc"))


def test_a_drafted_file_of_a_project_that_cannot_be_drafted_is_refused(ext_hub):  # noqa: F811
    unmarked(ext_hub)
    with pytest.raises(cf.FollowRefused, match="must mark exactly one"):
        plan(ext_hub)


# ── a file written by hand ──────────────────────────────────────────────────


def by_hand(project):
    """No rating of the file is a draft's, and nothing recorded one."""

    def typed(c):
        for u in c["units"].values():
            u["p_mw"]["source"] = "datasheet"

    edit(project, typed)
    record_of(project).unlink()


def test_a_hand_written_file_runs_whatever_the_project_is(ext_hub):  # noqa: F811
    by_hand(ext_hub)
    unmarked(ext_hub)
    text = file_of(ext_hub).read_text()
    ce.run(ext_hub, SETTINGS)
    assert file_of(ext_hub).read_text() == text and not record_of(ext_hub).exists()
    lines = ce.get_state(ext_hub)["campus_follow"]
    told = [x["text"] for x in lines if x["kind"] == "not_compared"]
    assert told[0].startswith(
        "The campus file was not compared with the latest solve: the project must mark exactly one"
    )
    assert told[0].endswith(". The grid checks used it as it is.") and lines[0]["check"]


def test_a_file_that_is_not_compared_keeps_its_record(ext_hub):  # noqa: F811
    by_hand(ext_hub)
    assert cf.write(ext_hub, plan(ext_hub))
    unmarked(ext_hub)
    p, (record, _) = plan(ext_hub), cf.read_record(ext_hub)
    assert p.names == {k: record[k] for k in cf.NAMES} and p.record == record["campus"]


def test_a_layout_does_not_stop_a_file_that_never_was_a_draft(ext_hub, monkeypatch):  # noqa: F811
    by_hand(ext_hub)
    with monkeypatch.context() as m:
        m.setattr(ce, "project_layout", lambda project: {"units": {}})
        p = plan(ext_hub)
        assert p.text == p.old and p.by_hand
        assert cf.write(ext_hub, p) and cf.read_record(ext_hub)[0]["by_hand"] is True
        assert plan(ext_hub).text == p.old  # with its record too
    ce.draft(ext_hub, overwrite=True)
    assert cf.read_record(ext_hub)[0]["by_hand"] is False


def test_a_unit_drawn_as_two_by_hand_is_not_a_changed_layout(ext_hub):  # noqa: F811
    def two(c):
        bess = c["units"].pop("BESS")
        for uid, share in (("B1", 0.4), ("B2", 0.6)):
            c["units"][uid] = {**copy.deepcopy(bess), "pypsa_share": share}
            c["units"][uid]["p_mw"]["value"] = 10.0 * share

    edit(ext_hub, two)
    p = plan(ext_hub)
    assert p.text == p.old
    assert texts(p, "kept") == [
        "“bess” is drawn as several elements in the campus file, so their data is kept. Check that they add up."
    ]


# ── settings the app applies ────────────────────────────────────────────────


@pytest.fixture
def applied(ext_hub):  # noqa: F811
    from services.adequacy.island_config import SIDECAR_NAME
    from tests.test_campus_rated_mva import _BESS, _sidecar

    side = project_registry.project_dir(ext_hub) / SIDECAR_NAME
    side.write_text(json.dumps(_sidecar(bess=_BESS)))
    ce.draft(ext_hub, overwrite=True)

    def apply(droop):
        old, now = file_of(ext_hub).read_text(), side.read_text()
        spec = yaml.safe_load(old)
        spec["campus"]["units"]["BESS"]["island"]["droop_pct"] = {
            "value": droop,
            "source": "assumed",
        }
        cit.write_island_files(
            side,
            file_of(ext_hub),
            side.parent / "x",
            now,
            now,
            yaml.safe_dump(spec),
        )
        return ext_hub

    return apply


def test_settings_the_app_applied_are_not_typed(applied):
    project = applied(2.5)
    assert _campus(project)["units"]["BESS"]["island"]["droop_pct"]["value"] == 2.5
    assert cf.read_record(project)[0]["campus"] == _campus(project)
    _resolve(project, bess=0.0)
    assert "BESS" not in plan(project).spec["campus"]["units"]


def test_applied_settings_make_no_record_and_a_full_disk_leaves_the_old_one(
    applied, monkeypatch, caplog
):
    project = applied(2.5)
    before = record_of(project).read_text()

    def full(*a):
        raise OSError("full")

    with monkeypatch.context() as m:
        m.setattr(cf, "atomic_write_text", full)
        applied(3.5)  # both files are written; only the record is not
    assert (
        record_of(project).read_text() == before
        and "its record was not updated" in caplog.text
    )
    record_of(project).unlink()
    applied(4.0)
    assert not record_of(project).exists()


# ── the sentences ───────────────────────────────────────────────────────────


def test_a_typed_rating_stays_and_the_difference_is_named(ext_hub):  # noqa: F811
    edit(ext_hub, size(12.0))
    _resolve(ext_hub, bess=20.0)
    p = plan(ext_hub)
    assert p.spec["campus"]["units"]["BESS"]["p_mw"] == {
        "value": 12.0,
        "source": "datasheet",
    }
    (text,) = texts(p, "kept")
    assert text.startswith(
        "Your value is kept: “bess” is 12 MW in the campus file. The latest solve built 20 MW."
    )
    assert {"unit": "BESS", "field": "p_mw", "kept": 12.0, "solve": 20.0} in p.changes


def test_the_hours_above_a_typed_rating_are_named(ext_hub):  # noqa: F811
    edit(ext_hub, size(4.0))  # the solve runs it at 5 MW in every hour
    (text,) = texts(plan(ext_hub), "kept")
    assert (
        "The solve runs “bess” above your 4 MW in" in text and "by up to 1 MW" in text
    )


def test_a_normally_open_tie_is_named_in_words(ext_hub):  # noqa: F811
    def tie(p_max):
        n = _ext_network()
        n.add(
            "Link",
            "tie_b",
            bus0="grid",
            bus1="mv",
            p_nom=30.0,
            p_max_pu=p_max,
            p_min_pu=0.0,
        )
        n.export_to_netcdf(str(project_registry.project_dir(ext_hub) / "network.nc"))
        return plan(ext_hub)

    p = tie(0.0)
    assert texts(p, "left_open") == [
        "Left out of the campus file: the transformer “tie_b”, because it is normally open in the latest solve. The "
        "checks do not cover the site with it closed."
    ]
    assert p.text == p.old
    assert cf.write(ext_hub, tie(1.0))
    assert "transformer “tie_b”" in _campus_added(ext_hub)
    assert texts(tie(0.0), "counted_closed") == [
        "The transformer “tie_b” is normally open in the latest solve, but the checks count it as closed. To check "
        "the site with it open, remove it from the campus file in the Text view."
    ]

    def without(c):
        c["transformers"] = {
            i: t for i, t in c["transformers"].items() if t["pypsa_name"] != "tie_b"
        }

    edit(ext_hub, without)
    after = tie(0.0)  # as the line says: not refused, not put back
    assert after.text == after.old and texts(after, "left_open") == texts(
        p, "left_open"
    )


def _campus_added(project):
    names = [t.get("pypsa_name") for t in _campus(project)["transformers"].values()]
    return [f"transformer “{x}”" for x in names]


@pytest.mark.parametrize("changes, words", [
    ([], None),
    ([{"unit": "BESS", "field": "p_mw", "kept": 20.0, "solve": 10.0}], None),
    ([{"unit": "BESS", "field": "p_mw", "kept": 20.0, "solve": 20.0}], None),
    ([{"unit": "BESS", "field": "p_mw", "from": 10.0, "to": 20.0}], None),
    ([{"unit": "BESS", "field": "p_mw", "kept": 12.0, "solve": 20.0}],
     "The checks used your size from the campus file. “BESS” is 12 MW, and the latest solve built 20 MW. That can be "
     "why some checks still fail. To check what the solve built, enter that size in the campus file and run the grid "
     "checks again."),
    ([{"unit": "BESS", "field": "p_mw", "kept": 12.0, "solve": 20.0},
      {"unit": "genset_1", "field": "p_mw", "kept": 10.0, "solve": 15.0}],
     "The checks used your sizes from the campus file. “BESS” is 12 MW, and the latest solve built 20 MW. “genset_1” "
     "is 10 MW, and the latest solve built 15 MW. That can be why some checks still fail. To check what the solve "
     "built, enter those sizes in the campus file and run the grid checks again."),
])  # fmt: skip
def test_a_size_kept_below_the_solve_explains_a_failing_trial(changes, words):
    assert cf.kept_ratings(changes) == words


@pytest.mark.parametrize("n, words", [
    (5, None), (6, " And 1 more unit is also below what the solve built. That"),
    (7, " And 2 more units are also below what the solve built. That"),
])  # fmt: skip
def test_the_trial_names_five_kept_sizes_and_counts_the_rest(n, words):
    text = cf.kept_ratings(
        [
            {"unit": f"G{i}", "field": "p_mw", "kept": 1.0, "solve": 2.0}
            for i in range(n)
        ]
    )
    assert text.count("“G") == 5
    assert words in text if words else "more unit" not in text


def test_the_trial_lists_the_units_the_solve_moved_and_nothing_else():
    sizes = [
        note("updated", field=f, old=1.0, new=2.0) for f in ("p_mw", "s_mva", "e_mwh")
    ]
    others = [
        note("added", "cables"), note("updated", "transformers", field="sn_mva", old=1.0, new=2.0),
        note("updated", field="kind", old="pv", new="wind"), note("kept", field="kind", old="pv", new="wind"),
        *out_of_file(G=3.0), note("removed"),
    ]  # fmt: skip
    *moved, gone = cf._changes(sizes + others, set())
    assert [x["field"] for x in moved] == ["p_mw", "s_mva", "e_mwh"]
    assert gone == {
        "unit": "G", "built": False, "reason": "this solve does not build g",
    }  # fmt: skip
    assert cf._changes([note("removed", old="load")], set()) == []
    assert cf._changes([note("added")], set()) == [{"unit": "G", "added": True}]
    assert cf._loads({"campus": {}}) == set()


def hub_with(project, *gensets, bus="mv"):
    """The hub re-solved with more gensets, on a bus of its own when named."""
    n = _ext_network()
    if bus not in n.buses.index:
        n.add("Bus", bus, v_nom=20.0, carrier="AC")
        n.add(
            "Line", "feeder", bus0="mv", bus1=bus, s_nom=20.0, r=0.1, x=0.2, length=2.0
        )
    for name, mw in gensets:
        n.add("Generator", name, bus=bus, carrier="diesel", p_nom=mw, p_nom_opt=mw)
    n.export_to_netcdf(str(project_registry.project_dir(project) / "network.nc"))


def test_a_project_without_a_record_names_what_its_draft_got_and_what_it_goes_without(
    ext_hub,  # noqa: F811
):  # noqa: F811
    record_of(ext_hub).unlink()
    hub_with(ext_hub, ("genset_new", 30.0))
    p = plan(ext_hub)
    assert texts(p, "added") == [
        "Added with assumed typical data: “genset_new” (30 MW). Check its data in the campus file. The app has no "
        "earlier record of this file, so it cannot tell whether you had removed it on purpose. If you had, remove it "
        "again."
    ]
    assert texts(p, "no_record") == [
        "This project was saved before the app recorded which values it wrote. An exported project holds the campus "
        f"file from before its first update as campus_electrical/{cf.BACKUP_FILE}."
    ]
    hub_with(ext_hub, ("genset_new", 30.0), bus="b2")
    p = plan(ext_hub)
    assert p.text == p.old and texts(p, "left_out") == [
        "The grid checks leave out “genset_new” (30 MW), the bus “b2” and the cable “feeder”, because they are not in "
        "the campus file. To include them, add them in the Text view, or draft the file again, which replaces your "
        "edits."
    ]
    assert cf.write(ext_hub, p)
    assert cf.read_record(ext_hub)[0]["left_out"] == {
        "buses": ["b2"],
        "cables": ["feeder"],
        "units": ["genset_new"],
    }
    second = plan(ext_hub)
    assert second.text == second.old and second.lines == p.lines
    hub_with(ext_hub)
    assert not texts(plan(ext_hub), "left_out")


def test_a_unit_an_older_project_was_given_is_left_out_once_the_user_removes_it(
    ext_hub,  # noqa: F811
):  # noqa: F811
    record_of(ext_hub).unlink()
    hub_with(ext_hub, ("genset_new", 30.0))
    assert cf.write(ext_hub, plan(ext_hub))
    edit(ext_hub, lambda c: c["units"].pop("GENSET_NEW"))
    for _ in range(2):
        p = plan(ext_hub)
        assert (
            p.text == p.old
            and "leave out “genset_new” (30 MW), because it is"
            in texts(p, "left_out")[0]
        )
        assert cf.write(ext_hub, p)


def out_of_file(**sizes):
    return [{"what": "left_out", "section": "units", "id": x, "name": x, "field": "p_mw", "from": None, "to": mw}
            for x, mw in sizes.items()]  # fmt: skip


def test_five_elements_left_out_are_named_once():
    line = cf._left_out(out_of_file(**dict.fromkeys("abcde", 1.0)))
    assert "leave out “a” (1 MW), “b” (1 MW)" in line["text"]
    assert line["text"].count("“e”") == 1 and "5 units" not in line["text"]


def test_the_line_of_what_is_left_out_names_the_five_largest_and_adds_up_a_split_unit():
    one = cf._left_out(out_of_file(g=3.0))
    assert one == {"all": ["“g” (3 MW)"], "text": (
        "The grid checks leave out “g” (3 MW), because it is not in the campus file. To include it, add it in the "
        "Text view, or draft the file again, which replaces your edits."
    )}  # fmt: skip
    split = cf._left_out([*out_of_file(b=4.0, a=3.0), *out_of_file(a=3.0)])
    assert "leave out “a” (6 MW) and “b” (4 MW), because they are" in split["text"]
    five = cf._left_out(out_of_file(a=1.0, b=2.0, c=3.0, d=4.0, e=5.0))
    assert "“b” (2 MW) and “a” (1 MW), because" in five["text"]
    bus = {
        "what": "left_out",
        "section": "buses",
        "id": "B2",
        "name": "b2",
        "field": None,
        "from": None,
        "to": None,
    }
    units = out_of_file(a=1.0, b=2.0, c=3.0, d=4.0, e=50.0)
    assert cf._left_out([*units, *out_of_file(f=0.5)])["text"] == (
        "The grid checks leave out 6 units (60.5 MW together), because they are not in the campus file: “e” (50 MW), "
        "“d” (4 MW), “c” (3 MW), “b” (2 MW), “a” (1 MW) and 1 more. To include them, add them in the Text view, or "
        "draft the file again, which replaces your edits."
    )
    six = cf._left_out([bus, *units])
    assert (
        "leave out 6 units and buses (60 MW of units), because they are" in six["text"]
    )
    assert len(six["all"]) == 6 and six["all"][-1] == "the bus “b2”"
    buses = [{**bus, "name": f"b{i}"} for i in range(6)]
    assert "leave out 6 buses, because" in cf._left_out(buses)["text"]
    line = {**bus, "section": "cables", "name": "on"}
    assert (
        "leave out 7 elements (60 MW of units), because"
        in cf._left_out([bus, line, *units])["text"]
    )
    assert "leave out 7 elements, because" in cf._left_out([line, *buses])["text"]


def test_a_document_lists_every_name_a_sentence_only_counts(ext_hub):  # noqa: F811
    run = ce.campus_dir(ext_hub) / "run"
    run.mkdir()
    few, many = (
        cf._left_out(out_of_file(**{x: 3.0 for x in names}))
        for names in ("abcde", "abcdef")
    )
    lines = [{"kind": "left_out", "check": True, **x} for x in (few, many)]
    cf.write_lines(run, lines)
    assert cf.read_lines(run) == lines
    each = [f"Left out of the grid checks: “{x}” (3 MW)." for x in "abcdef"]
    assert cf.run_texts(ext_hub) == [few["text"], many["text"], *each]
    cf.write_lines(run, [{"kind": "added", "check": True, **many}])
    assert cf.run_texts(ext_hub)[1] == "Added to the campus file: “a” (3 MW)."


def told_by(notes, *, units=None, above=(), balance=(), **how):
    done = SimpleNamespace(notes=notes, above=list(above), balance=list(balance))
    how = {"no_record": False, "unreadable": False, "changed": True, **how}
    return cf._lines(done, spec={"campus": {"units": units or {}, "cables": {}}}, **how)


def note(what, section="units", name="g", field=None, old=None, new=None):
    return {
        "what": what,
        "section": section,
        "id": name.upper(),
        "name": name,
        "field": field,
        "from": old,
        "to": new,
    }


def test_a_unit_out_of_service_and_a_changed_connection_read_as_sentences():
    out = told_by(
        [
            note("not_built", new="bess"),
            note("updated", "cables", "t1, t2", "pypsa_names", "t1", "t1, t2"),
            note("kept", "cables", "t1, t2", "pypsa_names", "t1, other", "t1, t2"),
        ]
    )
    (gone,) = told_by([{**note("removed", "cables", "t2"), "to": "t1, t2"}])
    assert gone["text"] == (
        "Removed: the cable “t2”, because “t1, t2” is now one connection in the project."
    )
    assert {x["kind"]: (x["text"], x["check"]) for x in out} == {
        "not_built": (
            "“g” is out of service in the grid checks, because the latest solve does not build it. Your data for it "
            "stays in the campus file.",
            True,
        ),
        "kept": (
            "Your value is kept: the project link of “t1, t2” is “t1, other” in the campus file. The latest solve "
            "gives “t1, t2”.",
            True,
        ),
        "updated": (
            "Updated from the latest solve: “t1, t2” project link from “t1” to “t1, t2”.",
            False,
        ),
    }


def test_loads_a_ups_does_not_protect_are_named():
    def told(*loads):
        (line,) = told_by([{**note("unprotected", name="ups"), "to": list(loads)}])
        assert line["kind"] == "unprotected" and line["check"]
        return line["text"]

    assert told("it2") == (
        "The UPS “ups” does not protect “it2” in the grid checks, because that load is not in the campus file."
    )
    assert "“a” and “b” in the grid checks, because those loads are not" in told(
        "a", "b"
    )


def test_the_lines_come_in_the_order_of_what_there_is_to_do():
    notes = [
        note("removed"), note("updated", field="p_mw", old=1.0, new=2.0), note("left_open", "cables"),
        note("counted_closed", "cables"), {**note("unprotected"), "to": ["it"]}, note("left_out", new=3.0),
        note("added", new=3.0), note("check", field="k_sc", old=1.2), note("kept", field="p_mw", old=1.0, new=2.0),
    ]  # fmt: skip
    lines = told_by(notes, balance=["hourly balance: open"], no_record=True)
    assert [x["kind"] for x in lines] == [
        "no_record", "kept", "check", "added", "left_out", "unprotected", "counted_closed", "balance", "left_open",
        "updated", "removed",
    ]  # fmt: skip
    assert [x["kind"] for x in lines if not x["check"]] == ["updated", "removed"]


def test_a_load_is_not_built_by_the_solve():
    load = {"IT": {"kind": "load"}}
    size = note("kept", name="it", field="p_mw", old=4.0, new=5.0)
    above = {"id": "IT", "hours": 310, "excess": 1.0, "of_year": True}
    (line,) = told_by([size], units=load, above=[above])
    assert line["text"] == (
        "Your value is kept: “it” is 4 MW in the campus file. The project has 5 MW. “it” takes more than your 4 MW in "
        "310 hours, by up to 1 MW. The load flow uses the solve's power in those hours, and the fault levels use your "
        "rating."
    )
    assert cf._changes([size], {"IT"}) == [] and len(cf._changes([size], set())) == 1
    gone = [note("removed", name="it", old="load"), note("removed", name="g", old="genset"),
            note("removed", "buses", "far"), note("removed", "cables", "on")]  # fmt: skip
    assert [x["text"] for x in told_by(gone)] == [
        "Removed, because the project no longer has it: “it”.",
        "Removed, because the latest solve no longer builds it: “g”.",
        "Removed, because the project no longer has it: the bus “far”.",
        "Removed, because the project no longer has it: the cable “on”.",
    ]


def test_several_added_units_share_a_line():
    many = [note("added", name=x, new=3.0) for x in "abcdef"]
    _, line = told_by(many[:2], no_record=True)
    assert line["text"] == (
        "Added with assumed typical data: “a” (3 MW) and “b” (3 MW). Check their data in the campus file. The app has "
        "no earlier record of this file, so it cannot tell whether you had removed them on purpose. If you had, remove "
        "them again."
    )
    (line,) = told_by(many)
    assert (
        "“e” (3 MW) and 1 more. Check their" in line["text"] and len(line["all"]) == 6
    )
    (line,) = told_by([note("added", "transformers", x) for x in "ab"])
    assert line["text"].startswith(
        "Added from the latest solve: transformers “a” and “b”. Their sizes are"
    )


def test_the_first_run_without_a_record_lists_every_value():
    both = [note("updated", field=f, old=1.0, new=2.0) for f in ("p_mw", "s_mva")]
    (line,) = told_by(both)
    assert "MVA" not in line["text"] and line["values"] == 1
    first, line = told_by(both, no_record=True)
    assert (
        line["text"]
        == "Updated from the latest solve: “g” from 1 MW to 2 MW, rating from 1 MVA to 2 MVA."
    )
    assert (
        line["values"] == 2
        and "all of these were taken as the app's own" in first["text"]
    )


ONE_VALUE = "so the value below was taken as the app's own. If you typed it, enter it again in the campus file."
ONE_UNIT = "so “x” was taken as the app's own. If you added it yourself, add it again in the campus file."
ONE_CABLE = "so the cable “x” was taken as the app's own. If you added it yourself, add it again in the campus file."
ALL = "so all of these were taken as the app's own. If you typed one of them, enter it again in the campus file."


@pytest.mark.parametrize("unreadable", [False, True])
@pytest.mark.parametrize("values, gone, end", [
    (("p_mw",), (), ONE_VALUE), ((), ("units",), ONE_UNIT), ((), ("cables",), ONE_CABLE), (("p_mw", "s_mva"), (), ALL),
    (("p_mw",), ("units",), ALL), ((), ("units", "cables"), ALL),
])  # fmt: skip
def test_what_was_changed_without_a_record_is_told_with_its_way_back(
    values, gone, end, unreadable
):
    listed = [note("updated", field=f, old=1.0, new=2.0) for f in values]
    listed += [note("removed", section, name="x") for section in gone]
    start = (
        "The app's record of the values it wrote could not be read"
        if unreadable
        else "This project was saved before the app recorded which values it wrote"
    )
    text = told_by(listed, no_record=True, unreadable=unreadable)[0]["text"]
    assert text.startswith(f"{start}, {end} An exported project holds")


def test_a_unit_removed_without_a_record_stays_once_the_user_adds_it_again(ext_hub):  # noqa: F811
    _resolve(ext_hub, pv2=5.0)
    assert cf.write(ext_hub, plan(ext_hub))
    unit = _campus(ext_hub)["units"]["PV2"]
    record_of(ext_hub).unlink()
    _resolve(ext_hub)
    p = plan(ext_hub)
    assert len(texts(p, "removed")) == 1 and "so “pv2” was" in texts(p, "no_record")[0]
    assert cf.write(ext_hub, p) and "PV2" not in _campus(ext_hub)["units"]
    edit(ext_hub, lambda c: c["units"].update(PV2=unit))
    for _ in range(2):
        p = plan(ext_hub)
        assert p.spec["campus"]["units"]["PV2"] == unit and not texts(p, "removed")
        assert cf.write(ext_hub, p)


def test_a_value_that_is_not_there_and_a_switch_are_told_in_words():
    (line,) = told_by(
        [note("updated", "pcc", "poc", field="tie_normally_open", new=True)]
    )
    assert line["text"].endswith("“poc” normally open tie from not set to yes.")
    (line,) = told_by(
        [note("kept", "pcc", "poc", field="tie_normally_open", old=False, new=True)]
    )
    assert "is no in the campus file. The latest solve gives yes." in line["text"]


def test_two_values_get_the_digits_it_takes_to_tell_them_apart():
    def told(a, b, field="p_mw"):
        (line,) = told_by([note("updated", field=field, old=a, new=b)])
        return line["text"].split("“g” ")[1]

    assert told(12.34567, 20.0) == "from 12.35 MW to 20 MW."
    assert told(10.0001, 10.0002) == "from 10.0001 MW to 10.0002 MW."
    assert told(1.0, 2.0, "some_field") == "some field from 1 to 2."


def test_a_kind_is_told_in_the_apps_words():
    from services.equipment_schedule import KIND_LABELS

    (kept,) = told_by([note("kept", field="kind", old="wind", new="pv")])
    assert kept["text"] == (
        "Your value is kept: the kind of “g” is wind in the campus file. The latest solve gives solar PV."
    )
    (updated,) = told_by([note("updated", field="kind", old="fuel_cell", new="bess")])
    assert (
        updated["text"]
        == "Updated from the latest solve: “g” kind from fuel cell to battery storage."
    )
    for kind in ("genset", "bess", "ups", "fuel_cell", "pv", "wind"):
        assert ce.cs.kind_word(kind).lower() == KIND_LABELS[kind].lower()
    assert ce.cs.kind_word("typo") == "“typo”"


def test_an_unreadable_record_is_told_also_when_nothing_changed():
    (line,) = told_by([], no_record=True, unreadable=True, changed=False)
    assert line["check"] and line["text"] == (
        "The app's record of the values it wrote could not be read. Where the campus file and the latest solve differ, "
        "the campus file was used."
    )
    assert told_by([], no_record=True, changed=False) == []
    apart = {**note("not_compared", "pcc"), "to": "no solve."}
    (line,) = told_by([apart], no_record=True, unreadable=True, changed=False)
    assert line["kind"] == "not_compared"


@pytest.mark.parametrize("refusal, words", [
    ("“g” was removed. Add it there.",
     "“g” was removed. Add it there in the Text view, or draft the file again, which replaces your edits."),
    ("The kind of “g” is wind. Change its kind in the campus file.",
     "The kind of “g” is wind. Change its kind in the campus file. Or draft the file again, which replaces your edits."),
])  # fmt: skip
def test_a_refusal_names_both_ways_on(refusal, words):
    assert cf._or_redraft(refusal) == words


# ── a whole run ─────────────────────────────────────────────────────────────


def results(project):
    run = ce.campus_dir(project) / "run"
    return pd.read_csv(run / "campus_short_circuit.csv")


def test_a_run_after_a_new_solve_gives_the_redrafted_fault_levels(ext_hub):  # noqa: F811
    ce.run(ext_hub, SETTINGS)
    first = results(ext_hub)
    _resolve(ext_hub, bess=30.0, pv2=15.0)
    ce.run(ext_hub, SETTINGS)
    followed, file, state = results(ext_hub), _campus(ext_hub), ce.get_state(ext_hub)
    assert not followed.equals(first)
    assert state["stale"] is False
    assert {x["kind"] for x in state["campus_follow"]} >= {"added", "updated"}
    text = file_of(ext_hub).read_text()
    ce.run(ext_hub, SETTINGS)  # nothing left to follow
    assert (
        file_of(ext_hub).read_text() == text and ce.get_state(ext_hub)["stale"] is False
    )
    ce.draft(ext_hub, overwrite=True)
    assert _campus(ext_hub) == file
    ce.run(ext_hub, SETTINGS)
    pd.testing.assert_frame_equal(results(ext_hub), followed)


def test_a_requester_who_lost_edit_access_leaves_the_file_as_it_was(ext_hub):  # noqa: F811
    before, record = file_of(ext_hub).read_text(), record_of(ext_hub).read_text()
    _resolve(ext_hub, bess=20.0)

    def refuse():
        raise project_write_gate.RequesterViewOnly()

    with pytest.raises(project_write_gate.RequesterViewOnly):
        ce.run(ext_hub, SETTINGS, may_write=refuse)
    assert (
        file_of(ext_hub).read_text() == before
        and record_of(ext_hub).read_text() == record
    )


def test_a_trial_keeps_the_new_campus_file_with_its_results_or_neither(
    ext_hub,  # noqa: F811
    monkeypatch,
):  # noqa: F811
    """R5c: edit access that goes during a trial's study leaves the campus file,
    its record and the results as the trial before left them."""
    ce.run(ext_hub, SETTINGS)
    run = ce.campus_dir(ext_hub) / "run"
    files = [
        file_of(ext_hub),
        record_of(ext_hub),
        run / cf.NOTES_FILE,
        run / ce.cs.CAMPUS_YAML,
    ]
    before = [p.read_bytes() for p in files]
    asked = []

    def may_write():
        asked.append(1)
        if len(asked) == 4:  # cuts, solve, rerun, then the study's own
            raise project_write_gate.RequesterViewOnly()

    row = {
        "applicable": True,
        "period": 0,
        "hour": 0,
        "scenario": "seamless",
        "kind": "inertia",
        "required": 1.0,
    }
    monkeypatch.setattr(cic, "_proposed_rows", lambda project: [row])
    out = cic.apply_loop(
        ext_hub, solve=lambda p: _resolve(p, bess=20.0) or 1.0, rerun=lambda p: cic._rerun(p, SETTINGS, may_write),
        stop_event=threading.Event(), may_write=may_write,
    )  # fmt: skip
    assert (
        len(asked) == 4
        and out["stopped"] == project_write_gate.KIND
        and out["refused"]["before"] == "rerun"
    )
    assert [p.read_bytes() for p in files] == before


def test_a_trial_lists_what_its_study_took_from_the_solve(ext_hub):  # noqa: F811
    ce.run(ext_hub, SETTINGS)
    _resolve(ext_hub, bess=20.0)
    changes = cic._rerun(ext_hub, SETTINGS)
    assert {"unit": "BESS", "field": "p_mw", "from": 10.0, "to": 20.0} in changes
    assert any(x["kind"] == "updated" for x in ce.get_state(ext_hub)["campus_follow"])


def test_an_edit_while_the_checks_run_stays_and_the_run_reads_out_of_date(ext_hub):  # noqa: F811
    _resolve(ext_hub, bess=20.0)
    ce.run(ext_hub, SETTINGS, may_write=lambda: edit(ext_hub, size(12.0)))
    state = ce.get_state(ext_hub)
    assert _campus(ext_hub)["units"]["BESS"]["p_mw"]["value"] == 12.0
    assert state["stale"] is True and state["campus_follow"][0]["kind"] == "moved"


def test_a_campus_file_behind_the_solve_is_refused_before_the_run(ext_hub):  # noqa: F811
    edit(ext_hub, lambda c: c["units"].pop("BESS"))
    with pytest.raises(HTTPException) as exc:
        ce.run(ext_hub, SETTINGS)
    assert (
        exc.value.status_code == 422
        and exc.value.detail["error_kind"] == "campus_file_behind"
    )
    assert (
        "“bess” (10 MW), but it was removed from the campus file"
        in exc.value.detail["message"]
    )
    assert not (ce.campus_dir(ext_hub) / "run").exists()


def test_a_queued_solve_compares_the_campus_file_by_its_frequency_alone(ext_hub):  # noqa: F811
    d = project_registry.project_dir(ext_hub)
    before, hashes = solve_capture.sidecar_state(d), solve_capture.sidecar_hashes(d)
    edit(ext_hub, size(12.0))
    assert (
        solve_capture.sidecar_hashes(d) != hashes
        and solve_capture.sidecar_state(d) == before
    )
    edit(ext_hub, lambda c: c.update(f_hz=60))
    assert solve_capture.sidecar_state(d) != before


# ── wherever the run's verdicts are printed ─────────────────────────────────


KEPT = "Your value is kept: “bess” is 12 MW in the campus file. The latest solve built 20 MW."


@pytest.fixture
def ran(ext_hub):  # noqa: F811
    edit(ext_hub, size(12.0))
    _resolve(ext_hub, bess=20.0)
    ce.run(ext_hub, SETTINGS)
    return ext_hub


def test_the_lines_are_in_the_workbook_the_pack_and_the_report(ran):
    import pathlib
    from models.report import Table
    from routers import reports
    from services.grid_compliance import sources
    from services.reports import chapters
    from services.results_workbook import views_grid

    run = SimpleNamespace(name="run", network=_ext_network(bess=20.0))
    for view in (views_grid._grid_code, views_grid._electrical_design):
        assert any(x.startswith(KEPT) for x in view(run, ran).notes)

    verdicts = Table(table_id="t", columns=["Verdict"], rows=[["pass"]], caption="c")
    first, lines = sources.judged_against_run(ran, [verdicts])
    assert first == verdicts and any(row[0].startswith(KEPT) for row in lines.rows)
    assert (
        sources.judged_against_run(ran, []) == []
    )  # no verdicts, nothing to print beside them

    project = SimpleNamespace(name=ran.name, org_id=ran.org_id, uuid=ran.id)
    d = pathlib.Path(project_registry.project_dir(ran))
    texts = reports._campus_file_lines(d, project)
    readiness = chapters.grid_readiness_payload({"rows": [], "campus_follow": texts})
    island = chapters.island_payload(
        {
            "report": {
                "tables": [{"id": chapters.ISLAND_TABLES[0], "columns": [], "rows": []}]
            },
            "campus_follow": texts,
        }
    )
    for told in (
        chapters.grid_readiness_disclosures(readiness),
        chapters.island_disclosures(island),
    ):
        assert any(x.startswith(f"Campus file — {KEPT}") for x in told)


@pytest.mark.parametrize(
    "text",
    ["not json", "[]", '{"lines": 3}', '{"lines": [1, {"text": 2}, {"kind": "x"}]}'],
)
def test_sentences_that_cannot_be_read_are_none(ext_hub, text):  # noqa: F811
    assert cf.run_texts(ext_hub) == []
    run = ce.campus_dir(ext_hub) / "run"
    run.mkdir()
    (run / cf.NOTES_FILE).write_text(text)
    assert cf.run_texts(ext_hub) == []
