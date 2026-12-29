"""An edit of the island settings reaches the campus file (microgrid walkthrough issue 05)."""

from __future__ import annotations

import copy
import json

import pandas as pd
import pypsa
from types import SimpleNamespace

import pytest
import yaml
from fastapi import HTTPException

from services import campus_electrical_service as ce
from services import campus_island_sync as sync
from services import project_registry
from tests.test_campus_electrical_service import hub_network
from tests.test_campus_island_service import (
    _a,
    _config,
    _sidecar_path,
    user_and_db,  # noqa: F401
)

# 100 kW of load behind a 20 kV PCC, beside the size the other campus tests use.
SCALES = [1.0, 0.0025]


def _hub(scale=1.0) -> pypsa.Network:
    n = hub_network(solved=False)
    n.add("Carrier", "gas")
    n.add("Generator", "g", bus="mv", carrier="gas", p_nom=20.0, marginal_cost=90.0)
    for frame, col in (
        ("generators", "p_nom"),
        ("links", "p_nom"),
        ("storage_units", "p_nom"),
    ):
        getattr(n, frame)[col] *= scale
    n.loads["p_set"] *= scale
    n.optimize(solver_name="highs")
    return n


def _settings(**units):
    cfg = _config()
    cfg["units"]["dc_load"] = cfg["units"].pop("crit")
    cfg["requirements"]["pickup_blocks"] = _a([40.0])
    for name, change in units.items():
        cfg["units"][name].update(change)
    return cfg


@pytest.fixture(params=SCALES)
def project(request, user_and_db):  # noqa: F811
    db, user = user_and_db
    row = project_registry.create_root(db, user, "Island Campus")
    _hub(request.param).export_to_netcdf(
        str(project_registry.ensure_project_dir(row) / "network.nc")
    )
    ce.save_island(row, _settings())
    ce.draft(row)
    return row


def _campus(project) -> dict:
    return yaml.safe_load((ce.campus_dir(project) / ce.CAMPUS_FILE).read_text())[
        "campus"
    ]


def _unit(project, name="bess") -> dict:
    return next(
        u for u in _campus(project)["units"].values() if u.get("pypsa_name") == name
    )


def _hand_edit(project, change) -> None:
    campus = _campus(project)
    change(campus)
    ce.save_campus(project, yaml.safe_dump({"campus": campus}, sort_keys=False))


def _hand_unit(project, field, value, name="bess") -> None:
    def change(campus):
        unit = next(u for u in campus["units"].values() if u.get("pypsa_name") == name)
        (unit if field == "xd_pp" else unit["island"])[field] = _a(value)

    _hand_edit(project, change)


def _notes(project):
    return ce.get_state(project)["island_notes"]


def test_an_edit_arrives_and_its_undo_restores_the_file(project):
    before = _campus(project)
    ce.patch_island(project, {"units": {"bess": {"droop_pct": 5.0}}})
    assert _unit(project)["island"]["droop_pct"]["value"] == 5.0
    ce.patch_island(project, {"units": {"bess": {"droop_pct": 4.0}}})
    after = _campus(project)
    for uid, unit in before["units"].items():
        assert (
            sync.differing(unit.get("island"), after["units"][uid].get("island")) == []
        )
    assert _notes(project) == []


def test_a_requirement_arrives(project):
    cfg = _settings()
    cfg["requirements"]["frequency_limits"]["transition"]["f_min_hz"] = _a(48.0)
    cfg["requirements"]["sustained_h"] = _a(2.0)
    ce.save_island(project, cfg)
    island = _campus(project)["island"]
    assert island["frequency_limits"]["transition"]["f_min_hz"]["value"] == 48.0
    assert island["frequency_limits"]["steady_island"]["f_min_hz"]["value"] == 47.5
    assert island["sustained_h"]["value"] == 2.0


def test_a_hand_edit_of_another_field_stays_without_a_note(project):
    _hand_unit(project, "i_max_pu", 1.5)
    ce.patch_island(project, {"units": {"bess": {"droop_pct": 5.0}}})
    held = _unit(project)["island"]
    assert (held["droop_pct"]["value"], held["i_max_pu"]["value"]) == (5.0, 1.5)
    assert _notes(project) == []


def test_a_hand_edit_of_the_same_field_stays_and_is_named_until_it_is_gone(project):
    _hand_unit(project, "droop_pct", 3.0)
    ce.patch_island(project, {"units": {"bess": {"droop_pct": 5.0}}})
    assert _unit(project)["island"]["droop_pct"]["value"] == 3.0
    named = {"unit": "bess", "field": "droop_pct", "settings": 5.0, "campus": 3.0}
    assert _notes(project) == [named]
    # Another edit keeps the note; another hand value shows in it.
    ce.patch_island(project, {"units": {"bess": {"q_droop_pct": 6.0}}})
    _hand_unit(project, "droop_pct", 3.5)
    assert _notes(project) == [{**named, "campus": 3.5}]
    _hand_unit(project, "droop_pct", 5.0)
    assert _notes(project) == []


def test_the_subtransient_reactance_follows_the_same_rule(project):
    ce.save_island(project, _settings(g={"xd_pp": _a(0.2)}))
    assert _unit(project, "g")["xd_pp"]["value"] == 0.2
    _hand_unit(project, "xd_pp", 0.17, "g")
    ce.save_island(project, _settings(g={"xd_pp": _a(0.25)}))
    assert _unit(project, "g")["xd_pp"]["value"] == 0.17
    assert _notes(project) == [
        {"unit": "g", "field": "xd_pp", "settings": 0.25, "campus": 0.17}
    ]


def _vsm():
    cfg = _settings(bess={"control": "gfm_vsm", "H_v_s": _a(2.0)})
    del cfg["units"]["bess"]["tau_f_s"]
    return cfg


def test_a_new_control_takes_the_block_whole(project):
    ce.save_island(project, _vsm())
    held = _unit(project)["island"]
    assert held["control"] == "gfm_vsm" and held["H_v_s"]["value"] == 2.0
    assert "tau_f_s" not in held and _notes(project) == []


def test_a_new_control_leaves_a_hand_edited_block_whole_and_names_it(project):
    _hand_unit(project, "i_max_pu", 1.5)
    held = _unit(project)["island"]
    ce.save_island(project, _vsm())
    assert _unit(project)["island"] == held
    assert {n["field"]: (n["settings"], n["campus"]) for n in _notes(project)} == {
        "control": ("gfm_vsm", "gfm_droop"),
        "i_max_pu": (1.2, 1.5),
        "H_v_s": (2.0, None),
        "tau_f_s": (None, 0.1),
    }


def test_a_refused_unit_keeps_out_only_itself(project):
    cfg = _settings(bess={"droop_pct": _a(5.0)})
    cfg["units"]["gone"] = copy.deepcopy(cfg["units"]["bess"])
    ce.save_island(project, cfg)
    assert _unit(project)["island"]["droop_pct"]["value"] == 5.0
    (left,) = _notes(project)
    assert left["unit"] == "gone" and "no component of that name" in left["reason"]


def test_a_missing_network_never_stops_the_save_and_the_edit_arrives_later(project):
    nc = project_registry.project_dir(project) / "network.nc"
    data = nc.read_bytes()
    nc.unlink()
    out = ce.patch_island(project, {"units": {"bess": {"droop_pct": 5.0}}})
    assert out["config"]["units"]["bess"]["droop_pct"]["value"] == 5.0
    assert _unit(project)["island"]["droop_pct"]["value"] == 4.0
    (left,) = _notes(project)
    assert left["reason"] == (
        "The last change of the island settings did not reach the campus file because "
        "the project is not solved. Solve it, then save the island settings again."
    )
    nc.write_bytes(data)
    ce.patch_island(project, {"units": {"bess": {"q_droop_pct": 6.0}}})
    held = _unit(project)["island"]
    assert (held["droop_pct"]["value"], held["q_droop_pct"]["value"]) == (5.0, 6.0)
    assert _notes(project) == []


def test_unchanged_settings_leave_the_file_alone_and_no_campus_file_is_made(project):
    path = ce.campus_dir(project) / ce.CAMPUS_FILE
    before = path.read_bytes()
    ce.save_island(project, _settings())
    ce.save_island(project, json.loads(json.dumps(_settings()).replace("4.0", "4")))
    assert path.read_bytes() == before
    path.unlink()
    ce.patch_island(project, {"units": {"bess": {"droop_pct": 5.0}}})
    assert not path.exists() and _notes(project) == []


def test_both_files_or_neither(project, monkeypatch):
    from services import atomic_io

    write, campus = atomic_io.atomic_write_text, ce.campus_dir(project) / ce.CAMPUS_FILE
    before = _sidecar_path(project).read_bytes(), campus.read_bytes()

    def fails(path, text, *args, **kwargs):
        if path == campus:
            raise OSError("disk full")
        return write(path, text, *args, **kwargs)

    monkeypatch.setattr(atomic_io, "atomic_write_text", fails)
    with pytest.raises(OSError, match="disk full"):
        ce.patch_island(project, {"units": {"bess": {"droop_pct": 5.0}}})
    assert (_sidecar_path(project).read_bytes(), campus.read_bytes()) == before


def test_a_follow_up_of_the_rating_is_no_hand_edit():
    """A new solve changes a unit's size and leaves its fast response as it was sized."""
    from gridspine.schema.island import ffr_sizing

    def block(rating, **over):
        return {"control": "gfl_fw", "droop_pct": _a(4.0), **ffr_sizing(rating), **over}

    old, new = block(10.0), block(12.0)
    assert sync.merge_block("bess", old, new, block(7.0)) == (new, [])
    kept, notes = sync.merge_block("bess", old, new, block(7.0, fw_p_limit_mw=_a(5.0)))
    assert kept["fw_p_limit_mw"]["value"] == 5.0 and [n["field"] for n in notes] == [
        "fw_k_mw_per_hz",
        "fw_ramp_mw_per_s",
        "fw_p_limit_mw",
    ]


# ── a run ─────────────────────────────────────────────────────────────────


def _run(project):
    ce.run(project, {"k": 1, "invest": False})
    return ce.campus_dir(project) / "run"


def _report(project) -> dict:
    from services.campus_island_report import island_report

    return {t["id"]: t for t in island_report(project)["tables"]}


ROCOF = "frequency_limits.transition.rocof_hz_per_s"
TWO_ROCOFS = (
    "not judged: the island settings and the campus file hold different values for the rate of change (transition): 0.5 Hz/s "
    "and 1 Hz/s"
)


def test_a_run_with_a_hand_edited_limit_does_not_judge_it_and_names_both_values(
    project,
):
    from gridspine.static import frequency as F

    def by_hand(campus):
        campus["island"]["frequency_limits"]["transition"]["rocof_hz_per_s"] = _a(1.0)

    _hand_edit(project, by_hand)
    cfg = _settings()
    cfg["requirements"]["frequency_limits"]["transition"]["rocof_hz_per_s"] = _a(0.5)
    ce.save_island(project, cfg)
    _hand_unit(project, "i_max_pu", 1.5)
    run = _run(project)

    summary = json.loads((run / ce.cs.FREQ_SUMMARY_JSON).read_text())
    assert summary["not_judged"] == [TWO_ROCOFS]
    events = pd.read_csv(run / ce.cs.FREQ_EVENTS_CSV)
    assert len(events) and not events["ok"].map(F.passed).any()
    tables = _report(project)
    table = tables["differences"]
    assert table["model"] == sync.WHO_USES_WHICH
    held = {(u, f): (a, b) for u, f, a, b in table["rows"]}
    assert held.pop(("Island requirements", ROCOF)) == (0.5, 1.0)
    ((unit, field), (settings, campus)) = held.popitem()
    assert (unit, field, campus) == ("bess", "i_max_pu", 1.5) and settings != 1.5
    assert held == {}
    assert ["not_judged", TWO_ROCOFS] in tables["freq_summary"]["rows"]


def test_a_run_reads_out_of_date_after_an_edit_and_current_after_its_undo(project):
    """Also where the campus file keeps its own value, so the file itself does not change."""
    _hand_unit(project, "droop_pct", 7.0, name="g")
    before = (ce.campus_dir(project) / ce.CAMPUS_FILE).read_bytes()
    run = _run(project)
    assert (
        json.loads((run / "island_config.json").read_text())
        == ce.get_island(project)["config"]
    )
    state = ce.get_state(project)
    assert (state["stale"], state["island_out_of_date"]) == (False, None)
    ce.patch_island(project, {"units": {"g": {"droop_pct": 5.0}}})
    state = ce.get_state(project)
    assert (state["stale"], state["island_out_of_date"]) == (True, sync.CHANGED)
    assert (ce.campus_dir(project) / ce.CAMPUS_FILE).read_bytes() == before
    ce.patch_island(project, {"units": {"g": {"droop_pct": 4.0}}})
    state = ce.get_state(project)
    assert (state["stale"], state["island_out_of_date"]) == (False, None)
    # A run from before the copy was kept.
    (run / "island_config.json").unlink()
    state = ce.get_state(project)
    assert (state["stale"], state["island_out_of_date"]) == (True, sync.NOT_RECORDED)


def test_an_applied_recommendation_leaves_nothing_behind_for_the_next_edit(project):
    """The tuning and the control strategy write both files themselves: the next edit is not a clash."""
    from services.campus_island_tuning import write_island_files

    sidecar, study = ce._island_paths(project)
    path = ce.campus_dir(project) / ce.CAMPUS_FILE
    config = json.loads(sidecar.read_text())
    spec = yaml.safe_load(path.read_text())
    config["units"]["bess"]["droop_pct"] = _a(3.0)
    for unit in spec["campus"]["units"].values():
        if unit.get("pypsa_name") == "bess":
            unit["island"]["droop_pct"] = _a(3.0)
    write_island_files(
        sidecar,
        path,
        study,
        sidecar.read_text(),
        json.dumps(config),
        yaml.safe_dump(spec, sort_keys=False),
    )
    ce.patch_island(project, {"units": {"bess": {"droop_pct": 6.0}}})
    assert _unit(project)["island"]["droop_pct"]["value"] == 6.0
    assert _notes(project) == []


def test_the_edit_card_names_the_campus_file_and_the_run(project):
    from harness import edit_card

    def notes(change):
        cfg = _settings(**change)
        card = edit_card.preview(
            "campus_set_island_config", {"project_id": project.name, "config": cfg}
        )
        return [r["note"] for r in card["rows"] if r["role"] == "note"]

    before = (ce.campus_dir(project) / ce.CAMPUS_FILE).read_bytes()
    change = {"bess": {"droop_pct": _a(6.0)}}
    follows = "The campus file takes these changes:"
    outdated = "The results of the last campus run become out of date."
    assert notes(change) == [follows]
    # A preview writes nothing.
    assert (ce.campus_dir(project) / ce.CAMPUS_FILE).read_bytes() == before
    assert _notes(project) == []
    run = ce.campus_dir(project) / "run"
    run.mkdir(exist_ok=True)
    (run / ce.cs.COMPLIANCE_CSV).write_text("check\n")
    assert notes(change) == [follows, outdated]
    (run / ce.cs.COMPLIANCE_CSV).unlink()
    _hand_unit(project, "droop_pct", 7.0)
    kept = (
        "The campus file keeps your own value for Droop pct of “bess”: 7 instead of 6."
    )
    assert notes(change) == [kept]
    both = {"bess": {"droop_pct": _a(6.0), "q_droop_pct": _a(6.0)}}
    assert notes(both) == [kept, "The campus file takes the other changes:"]


def test_the_edit_card_names_three_kept_values_and_counts_the_rest():
    from harness.edit_card_campus import _kept_words

    kept = [
        sync.note(
            sync.REQUIREMENTS, "frequency_limits.transition.rocof_hz_per_s", 0.5, 1.0
        ),
        sync.note(sync.REQUIREMENTS, "pickup_blocks", [2.0, 2.0], None),
        sync.note("bess", None, None, None),
        sync.note("bess", "droop_pct", 6.0, 7.0),
    ]
    assert _kept_words(kept) == (
        "The campus file keeps your own values: Transition: rate of change (1 Hz/s instead of 0.5 Hz/s), "
        "Pickup blocks (no value instead of 2 / 2), control settings of “bess”, and 1 more."
    )


def test_an_unexpected_error_goes_to_the_log_not_to_the_page(
    project, monkeypatch, caplog
):
    def broken(*_a, **_k):
        raise ce.ContractError("units.bess_1.island: internal words")

    monkeypatch.setattr(sync, "merge_campus", broken)
    ce.save_island(project, _settings(bess={"droop_pct": _a(5.0)}))
    (left,) = _notes(project)
    assert left["reason"] == (
        "The last change of the island settings did not reach the campus file: "
        "the new values do not fit the campus file."
    )
    assert "internal words" in caplog.text


def _templates():
    from project_templates import eh_templates as T

    return sorted(T.ISLAND_CONFIG)


@pytest.mark.parametrize("tid", _templates())
def test_unchanged_settings_name_nothing_in_any_template(tid):
    """What a template's own settings draw is never called a hand edit, and a merge changes nothing."""
    from project_templates import eh_templates as T
    from services.adequacy.island_config import validate

    n = T.BUILDERS[tid]()
    campus, refused = sync.draw(n, validate(T.ISLAND_CONFIG[tid]), None)
    assert refused == {}
    again, _ = sync.draw(n, validate(T.ISLAND_CONFIG[tid]), None)
    assert sync.merge_campus(again, again, campus) == (campus, [])
    assert sync.campus_differences(again, campus) == []


def test_a_change_of_a_unit_outside_the_campus_file_makes_the_run_out_of_date(project):
    """The hourly island steps read every unit of the settings, drawn in the campus file or not."""
    path = ce.campus_dir(project) / ce.CAMPUS_FILE
    config = _settings()
    config["units"]["gone"] = copy.deepcopy(config["units"]["bess"])
    ce.save_island(project, config)
    _run(project)
    assert ce.get_state(project)["stale"] is False
    before = path.read_bytes()
    config["units"]["gone"]["droop_pct"] = _a(5.0)
    ce.save_island(project, config)
    assert path.read_bytes() == before
    state = ce.get_state(project)
    assert (state["stale"], state["island_out_of_date"]) == (True, sync.CHANGED)


def _card(project, **change):
    from harness import edit_card

    cfg = _settings(**change)
    return edit_card.preview(
        "campus_set_island_config", {"project_id": project.name, "config": cfg}
    )["rows"]


def _campus_rows(rows):
    """The card's changed values of the campus file: field, old, new."""
    return {
        r["field"].split("island.")[-1]: (r["old"], r["new"])
        for r in rows
        if r["role"] != "note" and r["field"].startswith("campus.")
    }


def test_the_card_shows_an_earlier_change_that_goes_along(project):
    nc = project_registry.project_dir(project) / "network.nc"
    data = nc.read_bytes()
    nc.unlink()
    ce.save_island(project, _settings(bess={"i_max_pu": _a(1.4)}))
    nc.write_bytes(data)
    shown = _campus_rows(
        _card(project, bess={"i_max_pu": _a(1.4), "droop_pct": _a(5.0)})
    )
    assert set(shown) >= {"i_max_pu.value", "droop_pct.value"}
    assert float(shown["i_max_pu.value"][1]) == 1.4


def test_the_card_shows_a_new_control_and_that_comments_go(project):
    from harness import edit_card

    path = ce.campus_dir(project) / ce.CAMPUS_FILE
    name = "The comments in the campus file are removed."
    cfg = _settings(bess={"control": "gfm_vsm", "H_v_s": _a(4.0)})
    del cfg["units"]["bess"]["tau_f_s"]
    rows = edit_card.preview(
        "campus_set_island_config", {"project_id": project.name, "config": cfg}
    )["rows"]
    assert any(f.startswith("control") for f in _campus_rows(rows))
    assert name not in [r.get("note") for r in rows]
    path.write_text("# my own remark\n" + path.read_text())
    assert name in [r.get("note") for r in _card(project, bess={"droop_pct": _a(5.0)})]


def test_a_sign_inside_a_text_is_no_comment():
    from harness.edit_card_campus import _has_comments

    assert not _has_comments("a: 'x # y'\nb: c#d\n")
    assert _has_comments("a: 1 # why\n") and _has_comments("# why\na: 1\n")
    assert _has_comments("a: |\n  x\n# why\nb: 1\n") and _has_comments("a: 1\n# end\n")
    assert not _has_comments("a: |\n  x # y\nb: 1\n")


def test_the_search_for_comments_reads_a_large_file_once(monkeypatch):
    """Each stretch between two values is searched once, so the time grows with the size, not its square."""
    import re

    from harness import edit_card_campus as card

    searched = 0

    class Counting:
        def __init__(self, pattern):
            self.pattern = re.compile(pattern)

        def search(self, text, start=0, end=None):
            nonlocal searched
            end = len(text) if end is None else end
            searched += end - start
            return self.pattern.search(text, start, end)

    monkeypatch.setattr(card, "re", SimpleNamespace(compile=Counting))
    text = "a:\n" + "- 'x # y'\n" * 2_000
    assert not card._has_comments(text)
    assert 0 < searched <= len(text)


_NOTE = {"unit": "bess", "field": "droop_pct", "settings": 5.0, "campus": 4.0}


@pytest.mark.parametrize(
    "text",
    [
        "[" * 100_000,
        "[]",
        '{"notes": 3}',
        '{"notes": [1, null, [], {}, {"unit": 3, "field": "x"}]}',
        '{"notes": [{"unit": "bess", "field": "droop_pct"}]}',
        '{"notes": [{"unit": [], "reason": "x"}, {"reason": 4}, {"reason": "\\ud800"}]}',
        json.dumps({"notes": [{**_NOTE, "field": 7}, {**_NOTE, "unit": {}}]}),
        json.dumps({"notes": [{**_NOTE, "field": None}]}),
        json.dumps({"notes": [{**_NOTE, "settings": 10**400}]}),
        json.dumps({"notes": [{**_NOTE, "settings": float("inf")}]}),
        json.dumps({"notes": [{**_NOTE, "campus": {"a": 1}}]}),
        '{"base": 3}',
        '{"base": {"units": []}}',
        '{"notes": [], "base": {"units": {"bess": null}, "requirements": 1e400}}',
    ],
)
def test_an_odd_record_from_a_bundle_blocks_nothing(project, text):
    (ce.campus_dir(project) / sync.SYNC_FILE).write_text(text)
    assert ce.get_state(project)["island_notes"] == []
    assert _campus_rows(_card(project, bess={"droop_pct": _a(5.0)}))
    ce.save_island(project, _settings(bess={"droop_pct": _a(5.0)}))
    assert _unit(project)["island"]["droop_pct"]["value"] == 5.0


def test_a_long_reason_from_a_bundle_is_cut(project):
    path = ce.campus_dir(project) / sync.SYNC_FILE
    path.write_text(
        json.dumps({"notes": [{"unit": None, "reason": "x" * 9000}, _NOTE]})
    )
    long, _ = ce.get_state(project)["island_notes"]
    assert len(long["reason"]) == 500


def test_the_requirements_are_compared_when_the_units_cannot_be(project):
    """A name the project does not have stops the drawing; the limits still have two values."""
    from services.adequacy.island_config import validate

    cfg = copy.deepcopy(_settings())
    campus = yaml.safe_load((ce.campus_dir(project) / ce.CAMPUS_FILE).read_text())[
        "campus"
    ]
    held = campus["island"]["frequency_limits"]["transition"]["rocof_hz_per_s"]["value"]
    cfg["requirements"]["frequency_limits"]["transition"]["rocof_hz_per_s"] = _a(9.0)
    n, layout = sync._network_and_layout(project)
    config = validate(cfg)
    config["requirements"]["ride_through_storage"] = ["nowhere"]
    found = sync.compare_at_run(n, config, campus, layout)
    assert "were not compared" in found[0]["reason"]
    assert sync.requirement_differences(found) == {ROCOF: (9.0, held)} and held != 9.0


def test_a_campus_save_during_an_island_save_waits_and_is_kept(project, monkeypatch):
    import threading

    campus = _campus(project)
    unit = next(u for u in campus["units"].values() if u.get("pypsa_name") == "g")
    unit["s_mva"]["value"] = 77.0
    text = yaml.safe_dump({"campus": campus}, sort_keys=False)
    second = threading.Thread(target=ce.save_campus, args=(project, text))
    real, waited = sync._network_and_layout, []

    def network(*args):
        second.start()
        second.join(1.0)
        waited.append(second.is_alive())
        return real(*args)

    monkeypatch.setattr(sync, "_network_and_layout", network)
    ce.save_island(project, _settings(bess={"droop_pct": _a(5.0)}))
    second.join(30)
    assert waited == [True] and not second.is_alive()
    assert _unit(project, "g")["s_mva"]["value"] == 77.0


@pytest.mark.parametrize(
    "text",
    [
        "campus: [",
        "campus: {units: null}",
        "campus: {units: [1]}",
        "[" * 5000,
        "campus: " + "9" * 5000,
        # read by PyYAML, past the depth of a campus file
        "campus: {units: {}}\nx: " + "[" * 60 + "]" * 60,
    ],
)
def test_a_broken_campus_file_does_not_block_the_island_save(project, text):
    path = ce.campus_dir(project) / ce.CAMPUS_FILE
    path.write_text(text)
    ce.save_island(project, _settings(bess={"droop_pct": _a(5.0)}))
    assert path.read_text() == text
    held = json.loads(ce._island_paths(project)[0].read_text())
    assert held["units"]["bess"]["droop_pct"]["value"] == 5.0
    why = "did not reach the campus file: the campus file cannot be read."
    assert _notes(project)[0]["reason"].endswith(why)


@pytest.mark.parametrize("writer", ["draft", "follow"])
def test_every_writer_of_the_campus_file_waits_for_the_lock(project, writer):
    import threading

    from tests.test_campus_island_cuts import refresh

    work = {
        "draft": lambda: ce.draft(project, True),
        "follow": lambda: refresh(project),
    }[writer]
    done = threading.Event()
    other = threading.Thread(target=lambda: (work(), done.set()))
    with ce.campus_file_lock(project):
        other.start()
        assert not done.wait(3.0)
    assert done.wait(60)


@pytest.mark.parametrize("odd", [3, "x", {"value": None}])
@pytest.mark.parametrize("where", ["campus", "unit"])
def test_an_island_that_is_no_block_does_not_block_the_save(project, where, odd):
    def damage(campus):
        held = campus if where == "campus" else next(iter(campus["units"].values()))
        held["island"] = odd
        return campus

    path = ce.campus_dir(project) / ce.CAMPUS_FILE
    text = yaml.safe_dump({"campus": damage(_campus(project))}, sort_keys=False)
    path.write_text(text)
    ce.save_island(project, _settings(bess={"droop_pct": _a(5.0)}))
    assert path.read_text() == text
    why = "did not reach the campus file: the campus file cannot be read."
    assert _notes(project)[0]["reason"].endswith(why)


def _apply(project, value):
    """An apply: the same droop into both files, by the one writer the applies share."""
    from services.campus_island_tuning import write_island_files

    sidecar, study = ce._island_paths(project)
    path = ce.campus_dir(project) / ce.CAMPUS_FILE
    old, spec = sidecar.read_text(), yaml.safe_load(path.read_text())
    cfg = json.loads(old)
    cfg["units"]["bess"]["droop_pct"] = _a(value)
    for unit in spec["campus"]["units"].values():
        if unit.get("pypsa_name") == "bess":
            unit["island"]["droop_pct"] = _a(value)
    write_island_files(sidecar, path, study, old, json.dumps(cfg), yaml.safe_dump(spec))


def test_an_edit_after_an_apply_is_not_taken_for_a_hand_edit(project):
    nc = project_registry.project_dir(project) / "network.nc"
    data = nc.read_bytes()
    nc.unlink()
    ce.patch_island(project, {"units": {"bess": {"droop_pct": 5.0}}})
    assert "reason" in _notes(project)[0]
    nc.write_bytes(data)
    _apply(project, 3.0)
    ce.patch_island(project, {"units": {"bess": {"droop_pct": 4.5}}})
    assert _unit(project)["island"]["droop_pct"]["value"] == 4.5
    assert _notes(project) == []


def test_an_apply_ends_the_note_on_the_value_it_writes(project):
    _hand_unit(project, "droop_pct", 3.0)
    ce.patch_island(project, {"units": {"bess": {"droop_pct": 5.0}}})
    assert len(_notes(project)) == 1
    _apply(project, 4.5)
    assert _notes(project) == []


def test_a_unit_the_draft_refuses_keeps_its_block(project):
    campus = _campus(project)
    uid = next(k for k, u in campus["units"].items() if u.get("pypsa_name") == "bess")
    new = copy.deepcopy(campus)
    del new["units"][uid]["island"]
    out, notes = sync.merge_campus(campus, new, campus, left_out=frozenset({"bess"}))
    assert (out, notes) == (campus, [])
    out, _ = sync.merge_campus(campus, new, campus)
    assert "island" not in out["units"][uid]


def test_a_damaged_network_does_not_block_the_island_save(project, monkeypatch):
    def damaged(path):
        raise RuntimeError("NetCDF: HDF error")

    monkeypatch.setattr(ce.cs, "load_solved_network", damaged)
    ce.save_island(project, _settings(bess={"droop_pct": _a(5.0)}))
    why = "campus file: the project's network file cannot be read."
    assert _notes(project)[0]["reason"].endswith(why)


def test_a_unit_refused_once_follows_again(project):
    good = _settings()["units"]
    # A value of its own, not the draft's: only the kept ``base`` tells it from a hand edit.
    ce.save_island(project, _settings(bess={"droop_pct": _a(4.5)}))
    cfg = _settings()
    cfg["units"]["bess"] = copy.deepcopy(good["g"])
    ce.save_island(project, cfg)
    assert _notes(project)[0]["unit"] == "bess"
    assert _unit(project)["island"]["droop_pct"]["value"] == 4.5
    for droop in (5.0, 6.0):
        ce.save_island(project, _settings(bess={"droop_pct": _a(droop)}))
        assert _unit(project)["island"]["droop_pct"]["value"] == droop
        assert _notes(project) == []
    assert _campus(project)["island"] == _drafted_needs(project)


def _drafted_needs(project):
    """What a new draft from the settings of now holds for the requirements."""
    text, _ = ce.planned_draft(project, True)
    return yaml.safe_load(text)["campus"]["island"]


def test_a_named_hand_edit_survives_a_failed_transfer(project):
    _hand_unit(project, "droop_pct", 3.0)
    ce.patch_island(project, {"units": {"bess": {"droop_pct": 5.0}}})
    nc = project_registry.project_dir(project) / "network.nc"
    data = nc.read_bytes()
    nc.unlink()
    ce.patch_island(project, {"units": {"bess": {"q_droop_pct": 6.0}}})
    named = {"unit": "bess", "field": "droop_pct", "settings": 5.0, "campus": 3.0}
    assert named in _notes(project) and len(_notes(project)) == 2
    nc.write_bytes(data)
    ce.patch_island(project, {"units": {"bess": {"q_droop_pct": 7.0}}})
    assert _notes(project) == [named]
    assert _unit(project)["island"]["q_droop_pct"]["value"] == 7.0


def test_a_unit_renamed_by_hand_still_follows(project):
    def rename(campus):
        uid = next(
            k for k, u in campus["units"].items() if u.get("pypsa_name") == "bess"
        )
        campus["units"]["MY_BATTERY"] = campus["units"].pop(uid)
        needs = campus["island"]
        for field in ("ride_through_storage",):
            if needs.get(field):
                needs[field] = ["MY_BATTERY" if x == uid else x for x in needs[field]]

    _hand_edit(project, rename)
    ce.save_island(project, _settings(bess={"droop_pct": _a(5.0)}))
    held = _campus(project)["units"]["MY_BATTERY"]
    assert held["island"]["droop_pct"]["value"] == 5.0
    assert _notes(project) == []


def test_a_unit_renamed_by_hand_is_named_as_the_file_names_it(project):
    old = _campus(project)
    uid = next(k for k, u in old["units"].items() if u.get("pypsa_name") == "bess")
    old["island"].pop("ride_through_storage", None)
    new, held = copy.deepcopy(old), copy.deepcopy(old)
    new["island"]["ride_through_storage"] = [uid]
    held["units"]["MY_BATTERY"] = held["units"].pop(uid)
    out, notes = sync.merge_campus(old, new, held)
    assert out["island"]["ride_through_storage"] == ["MY_BATTERY"] and notes == []


def test_a_new_draft_ends_the_notes(project):
    _hand_unit(project, "droop_pct", 3.0)
    ce.patch_island(project, {"units": {"bess": {"droop_pct": 5.0}}})
    assert (ce.campus_dir(project) / sync.SYNC_FILE).is_file()
    ce.draft(project, overwrite=True)
    assert not (ce.campus_dir(project) / sync.SYNC_FILE).exists()
    assert _unit(project)["island"]["droop_pct"]["value"] == 5.0


def test_a_merged_file_the_campus_checks_refuse_is_not_written(project, monkeypatch):
    path = ce.campus_dir(project) / ce.CAMPUS_FILE
    before = path.read_text()

    def refuse(text):
        raise HTTPException(status_code=422, detail="refused")

    monkeypatch.setattr(ce, "check_campus_text", refuse)
    ce.save_island(project, _settings(bess={"droop_pct": _a(5.0)}))
    assert path.read_text() == before
    assert _notes(project)[0]["reason"].endswith("do not fit the campus file.")


# ── the campus file follows a new solve (GridSpine coherence 02) ────────────


def _solve_again(project, **sizes) -> None:
    path = project_registry.project_dir(project) / "network.nc"
    n = pypsa.Network(str(path))
    for name, factor in sizes.items():
        n.storage_units.loc[name, ["p_nom", "p_nom_opt"]] *= factor
    if 0.0 in sizes.values():
        n.storage_units_t.p[:] = 0.0
    path.unlink()
    n.export_to_netcdf(str(path))


def test_settings_that_were_carried_over_do_not_count_as_typed(project):
    from tests.test_campus_island_cuts import refresh

    ce.patch_island(project, {"units": {"bess": {"droop_pct": 5.0}}})
    assert _unit(project)["island"]["droop_pct"]["value"] == 5.0
    _solve_again(project, bess=2.0)
    refresh(project)
    assert _unit(project)["island"]["droop_pct"]["value"] == 5.0
    _solve_again(project, bess=0.0)
    refresh(project)  # nothing in it was typed, so it goes
    assert "bess" not in {u["pypsa_name"] for u in _campus(project)["units"].values()}


def test_a_value_typed_in_the_campus_file_keeps_a_unit_the_solve_does_not_build(project):
    from tests.test_campus_island_cuts import refresh

    _hand_unit(project, "droop_pct", 3.0)
    ce.patch_island(project, {"units": {"bess": {"droop_pct": 5.0}}})
    _solve_again(project, bess=0.0)
    refresh(project)
    assert _unit(project)["island"]["droop_pct"]["value"] == 3.0


def test_a_unit_that_comes_with_the_solve_ends_its_note(project):
    from tests.test_campus_island_cuts import refresh

    _solve_again(project, bess=0.0)
    refresh(project)
    path = project_registry.project_dir(project) / "network.nc"
    path.unlink()
    _hub().export_to_netcdf(str(path))
    ce.patch_island(project, {"units": {"bess": {"droop_pct": 5.0}}})
    assert [x["unit"] for x in _notes(project)] == ["bess"]
    refresh(project)
    assert _unit(project)["island"]["droop_pct"]["value"] == 5.0
    assert _notes(project) == []
    ce.patch_island(project, {"units": {"bess": {"droop_pct": 4.5}}})
    assert _unit(project)["island"]["droop_pct"]["value"] == 4.5
    assert _notes(project) == []
