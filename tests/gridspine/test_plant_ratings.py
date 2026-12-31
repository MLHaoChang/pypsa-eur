"""
GC-28: a pack's ratings are its campus's declared plant ratings. The plant is
``pcc.plant.unit`` (GC-04e); its ``p_mw`` and ``s_mva`` are the rated MW and
MVA. The pack writers and ``judge_pack_results`` refuse other ratings, naming
both. Oracles are hand-written literals: the fixture's PV1 is 15 MW, 16.5 MVA.
"""

import copy

import pytest

from gridspine.drivers.readback import judge_pack_results, run_data_hash
from gridspine.handoff.emt_pack import write_emt_pack
from gridspine.handoff.test_battery import (
    PackRatings,
    check_plant_ratings,
    plant_ratings,
)
from gridspine.ingest.campus import build_campus
from gridspine.schema.contracts import ContractError
from tests.gridspine import test_emt_pack as EMT
from tests.gridspine import test_psse_pack as PSSE
from tests.gridspine.test_pack import PROFILE, _rated, _run, _snapshot

H = "ab" * 32
PV1_SOURCE = "campus plant PV1: p_mw datasheet; s_mva measured"


def declared(s):
    s = copy.deepcopy(s)
    s["campus"]["pcc"]["plant"] = {"unit": "PV1", "transformer": "TR1"}
    # each rating its own source, so the source lookup is pinned per unit and per field
    s["campus"]["units"]["PV1"]["p_mw"]["source"] = "datasheet"
    s["campus"]["units"]["PV1"]["s_mva"]["source"] = "measured"
    return s


def own(mw=15.0, mva=16.5, source="stated by the test", h=H):
    return PackRatings(mw, mva, source, h)


def test_the_plant_ratings_are_its_units_p_mw_and_s_mva_with_their_sources():
    assert plant_ratings(build_campus(declared(EMT.spec())), H) == PackRatings(
        15.0, 16.5, PV1_SOURCE, H
    )


def test_the_plant_ratings_are_the_same_in_every_period():
    s = declared(EMT.spec())
    for unit in s["campus"]["transformers"].values():
        unit["build_year"] = {"value": 2030, "source": "project"}
    campus = build_campus(s)
    assert campus.branch_years and campus.period is None
    assert plant_ratings(campus, H) == PackRatings(15.0, 16.5, PV1_SOURCE, H)
    assert check_plant_ratings(own(), campus) == "PV1"


def test_a_campus_without_a_plant_states_no_ratings_and_checks_none():
    campus = build_campus(EMT.spec())
    assert plant_ratings(campus, H) is None
    assert check_plant_ratings(own(mw=99.0), campus) is None


@pytest.mark.parametrize("field", ["mw", "mva"])
def test_a_rating_that_is_not_the_plants_is_refused_naming_both(field):
    campus = build_campus(declared(EMT.spec()))
    assert check_plant_ratings(own(), campus) == "PV1"
    with pytest.raises(ContractError) as exc:
        check_plant_ratings(own(**{field: 20.0}), campus)
    text = str(exc.value)
    for part in ("20.0", "stated by the test", f"15.0 MW and 16.5 MVA ({PV1_SOURCE})"):
        assert part in text
    assert "Write the pack with the plant's ratings" in text


def test_equality_is_exact_an_int_matches_its_float_and_a_thousandth_off_does_not():
    campus = build_campus(declared(EMT.spec()))
    assert check_plant_ratings(own(mw=15, mva=16.5), campus) == "PV1"
    for over in ({"mw": 15.001}, {"mva": 16.501}):
        with pytest.raises(ContractError, match="campus plant PV1"):
            check_plant_ratings(own(**over), campus)


def test_ratings_that_are_not_pack_ratings_are_refused():
    with pytest.raises(ContractError, match="must be a PackRatings"):
        check_plant_ratings({"rated_mw": 15.0}, build_campus(declared(EMT.spec())))


@pytest.mark.parametrize("field", ["mw", "mva"])
def test_the_emt_writer_refuses_other_ratings_and_writes_nothing(tmp_path, field):
    campus = build_campus(declared(EMT.spec()))
    with pytest.raises(ContractError, match="campus plant PV1"):
        write_emt_pack(tmp_path / "emt", campus, ratings=own(**{field: 20.0}))
    assert not (tmp_path / "emt").exists()
    write_emt_pack(tmp_path / "emt", campus, ratings=plant_ratings(campus, H))
    assert PV1_SOURCE in (tmp_path / "emt" / "ratings.json").read_text()


@pytest.mark.parametrize("field", ["mw", "mva"])
def test_the_psse_writer_refuses_other_ratings_and_writes_nothing(tmp_path, field):
    s = declared(PSSE.spec())
    with pytest.raises(ContractError, match="campus plant PV1"):
        PSSE._write(tmp_path, s, plant=PSSE.PLANT, ratings=own(**{field: 20.0}))
    assert not (tmp_path / "pack").exists()
    _hc, m, _out = PSSE._write(tmp_path, s, plant=PSSE.PLANT, ratings=own())
    assert (m["rated_mw"], m["rated_mva"]) == (15.0, 16.5)


def _declared_run(tmp_path):
    from tests.gridspine.test_campus import campus_spec

    run, _ = _run(tmp_path, declared(campus_spec()))
    return run, run_data_hash(run)


def test_the_driver_judges_a_pack_on_its_campus_plant_ratings(tmp_path):
    run, h = _declared_run(tmp_path)
    j = judge_pack_results(
        run,
        _rated(tmp_path, campus_data_hash=h, rated_mw=15.0, rated_mva=16.5),
        PROFILE,
    )
    assert j["header"]["plant_ratings"] == "match campus plant PV1"


@pytest.mark.parametrize("over", [{"rated_mw": 20.0}, {"rated_mva": 20.0}])
def test_the_driver_refuses_a_pack_whose_ratings_are_not_the_plants(tmp_path, over):
    run, h = _declared_run(tmp_path)
    ok = {"campus_data_hash": h, "rated_mw": 15.0, "rated_mva": 16.5}
    judge_pack_results(run, _rated(tmp_path / "ok", **ok), PROFILE)
    before = _snapshot(run / "compliance")
    with pytest.raises(ContractError) as exc:
        judge_pack_results(run, _rated(tmp_path / "x", **{**ok, **over}), PROFILE)
    assert "20.0" in str(exc.value) and PV1_SOURCE in str(exc.value)
    assert _snapshot(run / "compliance") == before  # nothing written


def test_a_campus_without_a_plant_flags_the_ratings_as_not_checked(tmp_path):
    run, _ = _run(tmp_path)
    j = judge_pack_results(
        run, _rated(tmp_path, campus_data_hash=run_data_hash(run)), PROFILE
    )
    assert (
        j["header"]["plant_ratings"]
        == "not checked: this campus does not declare its plant"
    )


def test_an_unrated_pack_is_judged_as_on_master(tmp_path):
    # GC-13 R6: no plant_ratings key, the judgment is judge_pack's own
    from gridspine.readback.pack import judge_pack
    from tests.gridspine.test_pack import RATINGS, _full_pack

    pack = _full_pack(tmp_path / "plain")
    j = judge_pack_results(tmp_path / "bare", pack, PROFILE, RATINGS)
    assert "plant_ratings" not in j["header"]
    assert j == judge_pack(pack, PROFILE, RATINGS)


def test_the_study_rates_its_packs_from_the_declared_plant(tmp_path, monkeypatch):
    # R1: psse_campus is plant_ratings' caller; it passes them to every bundle
    from gridspine.drivers import campus_study as cs

    seen = []
    campus = build_campus(declared(EMT.spec()))
    monkeypatch.setattr(cs, "load_run_campus", lambda run: campus)
    monkeypatch.setattr(cs, "campus_tables", lambda run: (_hourly(), None))
    monkeypatch.setattr("gridspine.drivers.readback.run_data_hash", lambda run: H)
    monkeypatch.setattr(
        "gridspine.handoff.campus_bundle.export_campus_bundle",
        lambda *a, ratings=None, **k: seen.append(ratings) or _stop(),
    )
    with pytest.raises(_Stop):
        cs.psse_campus(tmp_path, hours=[(0, 0)])
    assert seen == [PackRatings(15.0, 16.5, PV1_SOURCE, H)]


class _Stop(Exception):
    """Ends psse_campus once the first bundle has been asked for."""


def _stop():
    raise _Stop


def _hourly():
    import pandas as pd

    return pd.DataFrame(
        {"period": [0], "hour": [0], "unit_id": ["PV1"], "p_mw": [1.0], "status": [1]}
    )


def test_a_run_campus_that_no_longer_builds_is_a_plain_refusal(tmp_path):
    # a mapping that parses (so the hash matches) but is not a campus: refused, nothing written
    import yaml

    run = tmp_path / "run"
    run.mkdir()
    (run / "campus.yaml").write_text(yaml.safe_dump({"campus": {"name": "x"}}))
    with pytest.raises(ContractError) as exc:
        judge_pack_results(
            run, _rated(tmp_path, campus_data_hash=run_data_hash(run)), PROFILE
        )
    assert str(exc.value) == (
        "This run's campus description no longer builds, so the pack's ratings "
        "cannot be checked against its plant. Run the campus study again."
    )
    assert not (run / "compliance").exists()


def test_a_rated_psse_pack_of_another_plant_unit_is_refused(tmp_path):
    from gridspine.handoff.psse_pack import Plant

    s = declared(PSSE.spec())
    other = Plant("BESS1", PSSE.PLANT.branch)
    with pytest.raises(
        ContractError,
        match="models plant unit BESS1, but its ratings are this campus's plant, unit PV1",
    ):
        PSSE._write(tmp_path, s, plant=other, ratings=own())
    assert not (tmp_path / "pack").exists()


def test_the_plant_unit_check_needs_both_plants(tmp_path):
    # rated, no REPCA plant given: written; a plant given on a campus that declares none: written
    _hc, m, _out = PSSE._write(tmp_path / "a", declared(PSSE.spec()), ratings=own())
    assert m["rated_mw"] == 15.0
    _hc, m, _out = PSSE._write(
        tmp_path / "b", PSSE.spec(), plant=PSSE.PLANT, ratings=own(mw=99.0)
    )
    assert m["rated_mw"] == 99.0
