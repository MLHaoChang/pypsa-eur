"""A campus that declares its plant gets packs rated with that plant's ratings (grid-compliance GC-28).

End to end: the run's PSS/E bundles carry EMT packs rated from ``pcc.plant``;
the judgment is checked against the run's own campus, never the project's
edited one; a pack whose ratings are not the plant's is a plain 422 and
nothing is written; a rated pack of a campus that declares no plant says so.
"""

import json

import pytest
import yaml
from fastapi import HTTPException

from gridspine.drivers.readback import COMPLIANCE_DIR
from gridspine.handoff.psse_pack import SUBDIR, grid_following
from gridspine.handoff.test_battery import (
    RATINGS_JSON,
    PackRatings,
    file_sha256,
    files_hash,
    ratings_from_json,
    ratings_json,
)
from gridspine.ingest.campus import build_campus
from services import campus_electrical_service as ce
from services import campus_judgment as cj
from tests import test_campus_electrical_service as _ces
from tests.test_campus_island_hours_run import _island_campus, _run
from tests.test_campus_island_tables import _sidecar
from tests.test_campus_judgment import _pack, _with_zero_sequence

hub, user_and_db = _ces.hub, _ces.user_and_db

NOT_CHECKED = "not checked: this campus does not declare its plant"


def _campus_spec(project):
    return yaml.safe_load((ce.campus_dir(project) / ce.CAMPUS_FILE).read_text())


def _declare_plant(project):
    """Declare the campus's first grid-following unit as its plant, on a transformer at the PCC."""
    spec = _campus_spec(project)
    campus = build_campus(spec)
    unit = next(u for u in campus.units.index if grid_following(campus, u))
    net, pcc = campus.net, spec["campus"]["pcc"]["bus"]
    grid_bus = int(net.bus.index[net.bus["name"] == pcc][0])
    trafo = next(
        str(net.trafo.at[i, "name"])
        for i in net.trafo.index
        if grid_bus in (net.trafo.at[i, "hv_bus"], net.trafo.at[i, "lv_bus"])
    )
    spec["campus"]["pcc"]["plant"] = {"unit": unit, "transformer": trafo}
    ce.save_campus(project, yaml.safe_dump(spec, sort_keys=False))
    return unit


def _setup(project, *, plant):
    _sidecar(project)
    _island_campus(project)
    _with_zero_sequence(project)
    unit = _declare_plant(project) if plant else None
    run = _run(project)
    bundle = ce.psse_bundles(project)["bundles"][0]["name"]
    return run, bundle, unit


def _rerate(pack, **over):
    """Rewrite the pack's ratings consistently (file, its SHA-256, the manifest copy, the data_hash)."""
    m = json.loads((pack / "manifest.json").read_text())
    own = PackRatings(
        **{**{k: m.get(k) for k in PackRatings.__dataclass_fields__}, **over}
    )
    text = ratings_json(own)
    (pack / RATINGS_JSON).write_text(text)
    m["files"][RATINGS_JSON] = file_sha256(text)
    m["data_hash"] = files_hash(m["files"])
    m.update(own.as_dict())
    (pack / "manifest.json").write_text(json.dumps(m))


def test_the_run_rates_its_packs_from_the_plant_and_the_judgment_says_they_match(hub):
    run, bundle, unit = _setup(hub, plant=True)
    own = ratings_from_json((_pack(run, bundle) / RATINGS_JSON).read_text())
    campus = build_campus(yaml.safe_load((run / "campus.yaml").read_text()))
    assert (own.rated_mw, own.rated_mva) == (
        float(campus.units.at[unit, "p_mw"]),
        float(campus.units.at[unit, "s_mva"]),
    )
    assert own.rating_source.startswith(f"campus plant {unit}: p_mw ")
    # every bundle's PSS/E pack carries the same ratings, in its file and its manifest (GK A2 M1)
    for b in ce.psse_bundles(hub)["bundles"]:
        psse = run / ce.cs.PSSE_DIR / b["name"] / SUBDIR
        assert ratings_from_json((psse / RATINGS_JSON).read_text()) == own
        manifest = json.loads((psse / "manifest.json").read_text())
        assert {k: manifest[k] for k in own.as_dict()} == own.as_dict()
        assert (
            ratings_from_json((_pack(run, b["name"]) / RATINGS_JSON).read_text()) == own
        )
    cj.judge(hub, bundle)
    assert (
        cj.get_judgment(hub)["header"]["plant_ratings"] == f"match campus plant {unit}"
    )


def test_the_judgment_checks_the_runs_campus_not_the_project_campus_edited_since(hub):
    run, bundle, unit = _setup(hub, plant=True)
    spec = _campus_spec(hub)
    spec["campus"]["units"][unit]["p_mw"]["value"] = 0.5 * float(
        spec["campus"]["units"][unit]["p_mw"]["value"]
    )
    ce.save_campus(hub, yaml.safe_dump(spec, sort_keys=False))
    cj.judge(hub, bundle)
    got = cj.get_judgment(hub)
    assert got["header"]["plant_ratings"] == f"match campus plant {unit}"
    assert got["run_stale"] is True


def test_a_pack_whose_ratings_are_not_the_plants_is_a_plain_422_and_writes_nothing(hub):
    run, bundle, unit = _setup(hub, plant=True)
    pack = _pack(run, bundle)
    cj.judge(hub, bundle)  # an earlier judgment that the refusal must leave as it is
    before = {p.name: p.read_bytes() for p in (run / COMPLIANCE_DIR).iterdir()}
    sidecar = (run / cj.JUDGMENT_SOURCE_FILE).read_bytes()
    _rerate(
        pack,
        rated_mw=json.loads((pack / "manifest.json").read_text())["rated_mw"] + 0.001,
    )
    with pytest.raises(HTTPException) as exc:
        cj.judge(hub, bundle)
    assert exc.value.status_code == 422
    assert exc.value.detail["error_kind"] == "campus_plant_ratings_mismatch"
    text = json.dumps(exc.value.detail)
    assert (
        f"campus plant {unit}: p_mw" in text
        and "Write the pack with the plant's ratings" in text
    )
    assert "Traceback" not in text and "ContractError" not in text
    assert {p.name: p.read_bytes() for p in (run / COMPLIANCE_DIR).iterdir()} == before
    assert (run / cj.JUDGMENT_SOURCE_FILE).read_bytes() == sidecar


def test_a_campus_without_a_plant_writes_unrated_packs(hub):
    run, bundle, _ = _setup(hub, plant=False)
    assert not (_pack(run, bundle) / RATINGS_JSON).exists()
    cj.judge(hub, bundle)
    assert "plant_ratings" not in cj.get_judgment(hub)["header"]


def test_a_rated_pack_of_a_campus_without_a_plant_reads_not_checked(hub):
    from gridspine.drivers.readback import run_data_hash

    run, bundle, _ = _setup(hub, plant=False)
    _rerate(
        _pack(run, bundle),
        rated_mw=10.0,
        rated_mva=12.0,
        rating_source="stated by the test",
        campus_data_hash=run_data_hash(run),
    )
    cj.judge(hub, bundle)
    assert cj.get_judgment(hub)["header"]["plant_ratings"] == NOT_CHECKED
