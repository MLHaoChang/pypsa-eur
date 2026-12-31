"""
The campus study passes the plant and the model set to its PSS/E bundles (GC-04d, GK A2 Q1-Q5).

A run directory is written by hand (``write_run``), so the driver is tested
without a solve. Oracles:
* with a plant and the run's own model set, every island hour's pack holds
  REPCA1, one psspy script per test-battery case and the citation;
* without them, every file ``psse_campus`` writes matches literal digests
  recorded from master 0fba5e80, and no other file is written;
* a model set that is not the run's campus, or that cannot be checked, is
  refused before anything is written; a refusal keeps an earlier ``psse/``
  and a new call replaces it whole.
"""

import hashlib
import json
from pathlib import Path

import pytest
import yaml

from gridspine.drivers import campus_study as D
from gridspine.handoff.dyr_writer import PocBranch
from gridspine.handoff.psse_pack import SUBDIR, Plant
from gridspine.schema.contracts import ContractError
from gridspine.schema.model_set import new_model_set
from tests.gridspine.test_campus_bundle import SCRIPTS
from tests.gridspine.test_campus_island_frequency_driver import campus_spec, write_run

THREE = (
    (0, "max_island_dp_up"),
    (1, "max_import"),
    (2, "min_stored_energy"),
)  # island hours 0 and 2
PLANT = Plant("PV1", PocBranch("trafo", 0, 0))  # TR1, grid end at the PCC

#: Every file ``psse_campus`` writes for ``_run`` with no plant or model set,
#: sha256, recorded from master 0fba5e80 (before GC-04d); the manifests re-recorded
#: for GC-27 (PSS/E: pack, file SHA-256s and data_hash added; EMT: pack_version 2;
#: every other file unchanged). DC 10 re-recorded each hour's README.md, emt/README.md
#: and both manifests, and added emt/converter_controls.csv (the converter control table).
#: DC 48 re-recorded each hour's README.md and manifest.json and added model_assignment.csv
#: (the model assignment); every .dyr, .raw and pack file is unchanged.
#: DC 48 PR2 re-recorded each hour's README.md, manifest.json and model_assignment.csv and
#: added dc_load_models.csv; every .dyr, .raw and pack file is unchanged.
#: DC 50 PR-1 (the EMT pack's network at each hour; moving commits 8a25f1f2, 5b04f9a6, be364467, eb8a03b4)
#: re-recorded each hour's emt/README.md, emt/manifest.json, emt/to_be_supplied.csv and
#: manifest.json and added emt/build_network.py and emt/network/*.csv, recomputed from this
#: branch on base origin/master 3cf79487: README gains only the network note, to_be_supplied
#: only the network rows (checked by stripping them back to master's digests); every other
#: entry is master's.
#: G2 (load model by load kind) re-recorded each hour's README.md, manifest.json and model_assignment.csv and
#: dropped dc_load_models.csv: this campus states no load kind; every .dyr, .raw and pack file is unchanged.
#: E3-06 (droop, gain and limits of a governor on the machine's MVA) re-recorded each hour's README.md, manifest.json,
#: model_assignment.csv, both .dyr and the psse_v35 manifest; every .raw is unchanged.
#: E3-05 (the drafted governor is a published one) re-recorded each hour's README.md, manifest.json, model_assignment.csv, both .dyr and the
#: psse_v35 manifest; every .raw is unchanged.
#: The running-genset rule (#3124) re-recorded each hour's README.md: six assumption lines more (checked by
#: stripping them back to G2's digest).
#: DC 47 issue 83 (the PSS/E pack states each genset's ZX) re-recorded each hour's
#: manifest.json (recomputed with DC 50 PR-1 merged), psse_v35/README.md and psse_v35/manifest.json;
#: every .raw and .dyr is unchanged, since this genset's X''d is the 0.15 pu written before.
#: The hour after its reactive correction: both READMEs and both manifests of each hour say whether the case is
#: before or after it; every .raw and .dyr is unchanged, as this run stored no correction.
MASTER_SHA256 = {
    "TEST_HUB_p2030_h0/emt/build_network.py": "8f3ab0b009e72a19489ce1070914d81096eef673fc60fd75dc0b828d8f8b9f6c",  # DC 50 PR-1
    "TEST_HUB_p2030_h0/emt/network/branches.csv": "3e5009a0c0611e830a688af80272521afda8ccce006b81d552cdc09a4c50697c",  # DC 50 PR-1
    "TEST_HUB_p2030_h0/emt/network/buses.csv": "a1b29d79c39bd55f53d3f82558fb36ec759c4fdd52d7ee7e4de203531d7c73cc",  # DC 50 PR-1
    "TEST_HUB_p2030_h0/emt/network/excluded.csv": "2345bad40461424ae965ad91b7501a531900bf260b646c88ecbef21478330d3e",  # DC 50 PR-1
    "TEST_HUB_p2030_h0/emt/network/injections.csv": "0df47268344c46663749ebc56ff562958d12da7cafc4fde5521e74234d0bde90",  # DC 50 PR-1
    "TEST_HUB_p2030_h0/emt/network/shunts.csv": "a4ac00c367698ba2e29fb1ff614b3e2c1c124ac012ca0ae6a6f30548ff88f276",  # DC 50 PR-1
    "TEST_HUB_p2030_h2/emt/build_network.py": "8f3ab0b009e72a19489ce1070914d81096eef673fc60fd75dc0b828d8f8b9f6c",  # DC 50 PR-1
    "TEST_HUB_p2030_h2/emt/network/branches.csv": "3e5009a0c0611e830a688af80272521afda8ccce006b81d552cdc09a4c50697c",  # DC 50 PR-1
    "TEST_HUB_p2030_h2/emt/network/buses.csv": "a1b29d79c39bd55f53d3f82558fb36ec759c4fdd52d7ee7e4de203531d7c73cc",  # DC 50 PR-1
    "TEST_HUB_p2030_h2/emt/network/excluded.csv": "2345bad40461424ae965ad91b7501a531900bf260b646c88ecbef21478330d3e",  # DC 50 PR-1
    "TEST_HUB_p2030_h2/emt/network/injections.csv": "0df47268344c46663749ebc56ff562958d12da7cafc4fde5521e74234d0bde90",  # DC 50 PR-1
    "TEST_HUB_p2030_h2/emt/network/shunts.csv": "a4ac00c367698ba2e29fb1ff614b3e2c1c124ac012ca0ae6a6f30548ff88f276",  # DC 50 PR-1
    "TEST_HUB_p2030_h2/model_assignment.csv": "52d16a2bd5aa265465378de0f12344c728ecabfe920abb4d0076074409fc00b6",
    "TEST_HUB_p2030_h0/model_assignment.csv": "52d16a2bd5aa265465378de0f12344c728ecabfe920abb4d0076074409fc00b6",
    "TEST_HUB_p2030_h0/README.md": "e4c23f72c3d70ac877c93480f979c75855e6cdc3dfcdd76250bddc87e95010bc",  # the unit trip tries every source: one line of the assumptions
    "TEST_HUB_p2030_h0/TEST_HUB_p2030_h0.dyr": "bcb922af747ce3d9831b314c6fb48ee390c71919ba3d5b3f206c28a89b5decd2",
    "TEST_HUB_p2030_h0/TEST_HUB_p2030_h0.raw": "86b2d3133bc332049baf4c5225a58c3b1ebf3cba31219f55b6703b9bd14f3d2f",
    "TEST_HUB_p2030_h0/emt/README.md": "cd14300d258b1d1ac00ae11fe248127da0dab598046e1811d0841b2c37f584bd",
    "TEST_HUB_p2030_h0/emt/RSCAD_NOTES.md": "be12376e26799425ed992cfa063df31874849a655a581168f6fe4b1aabf3c46f",
    "TEST_HUB_p2030_h0/emt/cables.csv": "ab71639d60c2f1f9ef6c5e6b74022ebe8170a14a91269250f7b692ba53fb12bf",
    "TEST_HUB_p2030_h0/emt/converter_controls.csv": "fd7f806593b25246105da0645aed086c2a40f890096d1d513d028fefb2abc245",
    "TEST_HUB_p2030_h0/emt/converters.csv": "7750448f4191c420c9029c9de12c6e073df27568eb69f0f30753692255c1d6db",
    "TEST_HUB_p2030_h0/emt/earthing_transformers.csv": "c37f283c8998522b5f445ef65a77a0820cb8db13c1b7c9a8569053748f2cb051",
    "TEST_HUB_p2030_h0/emt/filters.csv": "dea3c8e1b304894569137c8b04bdeed1163c841bbab0b2a3c1d8076b3b0c885d",
    "TEST_HUB_p2030_h0/emt/gensets.csv": "c3f9f15688f2c0b527af561171aacf8ef9b2732dde1debddcb84554441a6bb8e",
    "TEST_HUB_p2030_h0/emt/insulation.csv": "28545e4d1ba616b621789a96554cdf91a8d23e555a4dbb6134665d9b47a3e940",
    "TEST_HUB_p2030_h0/emt/manifest.json": "4bf8da9f715e9df2f65fc97f29a1e8165e723fad63bbfa68b777d34f237da961",
    "TEST_HUB_p2030_h0/emt/plant_units.csv": "0d7d180157832d0f44c7972d7dd532daf9bfc1ed5972d463e0e47e3b0dda87e3",
    "TEST_HUB_p2030_h0/emt/protection_relays.csv": "8146034b47da26b89b6e1dc7b7417c18cec06ca47301fa815b86a56be9330cc5",
    "TEST_HUB_p2030_h0/emt/thevenin_set.csv": "f6cde30356a138b0b6edeb34de8b9bbfb02fbfaef349f2a43017c0c9e19792d5",
    "TEST_HUB_p2030_h0/emt/thevenin_set.json": "24ce7281cd71ec1a2b905b631876ec549a111c5c6263ae413e0aae004ea5fbc7",
    "TEST_HUB_p2030_h0/emt/thevenin_stages.csv": "170265815ae0d94a361463a39e801ff09fe342cdf936121bc0fbbe064a2ea39c",
    "TEST_HUB_p2030_h0/emt/to_be_supplied.csv": "e983a89d56ae0c9f05f1ad6940e33547bf8723adb2cf9facdb86ca08741fc84b",
    "TEST_HUB_p2030_h0/emt/transformers.csv": "4c884604346c64d7008be9d76cb52a2d88a80e02173c8c98700c10b79eb2abef",
    "TEST_HUB_p2030_h0/gfm_models.csv": "bac9e6eabd15162aba26ea15de2cf27d491c150b9b20127dec64e1c743f86077",
    "TEST_HUB_p2030_h0/manifest.json": "4e146d913d89094e33cbf33b475948494b00c529ca47161ec663730f8ace25c3",
    "TEST_HUB_p2030_h0/psse_v35/README.md": "86814b14a746b1806714f554cf29fa952843b54cc4693dfd2a1cec4a05722a2e",
    "TEST_HUB_p2030_h0/psse_v35/TEST_HUB_p2030_h0.con": "a29a2f212b370b74305ebf070f8b0c24f0de0cbf6aea9797a3f39004e1d9c49b",
    "TEST_HUB_p2030_h0/psse_v35/TEST_HUB_p2030_h0.conmap.csv": "6ee3d7f208adb5eb9ca99a909be4fcd03ccff4851fb194c8143689945eb49a3d",
    "TEST_HUB_p2030_h0/psse_v35/TEST_HUB_p2030_h0.dyr": "034372b8b55df6846798a8796c1e91b990a41bdd4527f5442aa327bc1d88aa37",
    "TEST_HUB_p2030_h0/psse_v35/TEST_HUB_p2030_h0.mon": "919bd3668f0ae9dad850c9ffe65d3d901f8eb256abd78b4240533187276322d2",
    "TEST_HUB_p2030_h0/psse_v35/TEST_HUB_p2030_h0.raw": "029169314605de53508a0878486515acda92427122cb2cdbf8e6c1297cb39393",
    "TEST_HUB_p2030_h0/psse_v35/TEST_HUB_p2030_h0.seq": "e92ca7eac5e470b7080a4995ed37f1231f96abc11251b62b84ddd7e164f057b0",
    "TEST_HUB_p2030_h0/psse_v35/TEST_HUB_p2030_h0.sub": "723fb87c92a186e6a0e78dd08f54e44e41f01f2a446eb54161cc8d3b595139b4",
    "TEST_HUB_p2030_h0/psse_v35/manifest.json": "ed5af7060f07ebe173005295b931cbe17d158bd04d4d38e6bb3556ce06d98138",
    "TEST_HUB_p2030_h2/README.md": "6eed5950beeb1e4a3e4b1282d6c8d081e857c9bbe03e504911333beb9357ab08",  # the same line
    "TEST_HUB_p2030_h2/TEST_HUB_p2030_h2.dyr": "bcb922af747ce3d9831b314c6fb48ee390c71919ba3d5b3f206c28a89b5decd2",
    "TEST_HUB_p2030_h2/TEST_HUB_p2030_h2.raw": "0ef76ab523c2cca01f59de8bf7ffb480444635952e81db9d89f8264369b6f373",
    "TEST_HUB_p2030_h2/emt/README.md": "cd14300d258b1d1ac00ae11fe248127da0dab598046e1811d0841b2c37f584bd",
    "TEST_HUB_p2030_h2/emt/RSCAD_NOTES.md": "be12376e26799425ed992cfa063df31874849a655a581168f6fe4b1aabf3c46f",
    "TEST_HUB_p2030_h2/emt/cables.csv": "ab71639d60c2f1f9ef6c5e6b74022ebe8170a14a91269250f7b692ba53fb12bf",
    "TEST_HUB_p2030_h2/emt/converter_controls.csv": "fd7f806593b25246105da0645aed086c2a40f890096d1d513d028fefb2abc245",
    "TEST_HUB_p2030_h2/emt/converters.csv": "7750448f4191c420c9029c9de12c6e073df27568eb69f0f30753692255c1d6db",
    "TEST_HUB_p2030_h2/emt/earthing_transformers.csv": "c37f283c8998522b5f445ef65a77a0820cb8db13c1b7c9a8569053748f2cb051",
    "TEST_HUB_p2030_h2/emt/filters.csv": "dea3c8e1b304894569137c8b04bdeed1163c841bbab0b2a3c1d8076b3b0c885d",
    "TEST_HUB_p2030_h2/emt/gensets.csv": "c3f9f15688f2c0b527af561171aacf8ef9b2732dde1debddcb84554441a6bb8e",
    "TEST_HUB_p2030_h2/emt/insulation.csv": "28545e4d1ba616b621789a96554cdf91a8d23e555a4dbb6134665d9b47a3e940",
    "TEST_HUB_p2030_h2/emt/manifest.json": "4bf8da9f715e9df2f65fc97f29a1e8165e723fad63bbfa68b777d34f237da961",
    "TEST_HUB_p2030_h2/emt/plant_units.csv": "0d7d180157832d0f44c7972d7dd532daf9bfc1ed5972d463e0e47e3b0dda87e3",
    "TEST_HUB_p2030_h2/emt/protection_relays.csv": "8146034b47da26b89b6e1dc7b7417c18cec06ca47301fa815b86a56be9330cc5",
    "TEST_HUB_p2030_h2/emt/thevenin_set.csv": "f6cde30356a138b0b6edeb34de8b9bbfb02fbfaef349f2a43017c0c9e19792d5",
    "TEST_HUB_p2030_h2/emt/thevenin_set.json": "24ce7281cd71ec1a2b905b631876ec549a111c5c6263ae413e0aae004ea5fbc7",
    "TEST_HUB_p2030_h2/emt/thevenin_stages.csv": "170265815ae0d94a361463a39e801ff09fe342cdf936121bc0fbbe064a2ea39c",
    "TEST_HUB_p2030_h2/emt/to_be_supplied.csv": "e983a89d56ae0c9f05f1ad6940e33547bf8723adb2cf9facdb86ca08741fc84b",
    "TEST_HUB_p2030_h2/emt/transformers.csv": "4c884604346c64d7008be9d76cb52a2d88a80e02173c8c98700c10b79eb2abef",
    "TEST_HUB_p2030_h2/gfm_models.csv": "bac9e6eabd15162aba26ea15de2cf27d491c150b9b20127dec64e1c743f86077",
    "TEST_HUB_p2030_h2/manifest.json": "eec78b0473a97579bc745b7cb6eaf40359566da1c467685075eac3960edfdcc9",
    "TEST_HUB_p2030_h2/psse_v35/README.md": "6d671c9f573efbb3938ba2ed47c50e8f008268ca3dce52874fc8c7e643c2408e",
    "TEST_HUB_p2030_h2/psse_v35/TEST_HUB_p2030_h2.con": "4f0eb08ab7f472a9b4bb2606fb6aa2de0f4f3179019c1bde332e714c80cd5dc7",
    "TEST_HUB_p2030_h2/psse_v35/TEST_HUB_p2030_h2.conmap.csv": "6ee3d7f208adb5eb9ca99a909be4fcd03ccff4851fb194c8143689945eb49a3d",
    "TEST_HUB_p2030_h2/psse_v35/TEST_HUB_p2030_h2.dyr": "034372b8b55df6846798a8796c1e91b990a41bdd4527f5442aa327bc1d88aa37",
    "TEST_HUB_p2030_h2/psse_v35/TEST_HUB_p2030_h2.mon": "919bd3668f0ae9dad850c9ffe65d3d901f8eb256abd78b4240533187276322d2",
    "TEST_HUB_p2030_h2/psse_v35/TEST_HUB_p2030_h2.raw": "35381d8cfeed9b18716debd6d40cdd6eb364e958b5479f585856c066a24e5641",
    "TEST_HUB_p2030_h2/psse_v35/TEST_HUB_p2030_h2.seq": "e92ca7eac5e470b7080a4995ed37f1231f96abc11251b62b84ddd7e164f057b0",
    "TEST_HUB_p2030_h2/psse_v35/TEST_HUB_p2030_h2.sub": "723fb87c92a186e6a0e78dd08f54e44e41f01f2a446eb54161cc8d3b595139b4",
    "TEST_HUB_p2030_h2/psse_v35/manifest.json": "7aab21e6e2a7495ee66dba9389aef99d3fdedb16950af06ece100ab92b895298",
}


def _run(tmp_path):
    return write_run(tmp_path / "run", campus_spec(), selected=THREE)


def _model_set(s=None):
    import datetime

    return new_model_set(
        campus_spec() if s is None else s,
        {"study": "GC-04d"},
        now=datetime.datetime(2026, 11, 24, tzinfo=datetime.UTC),
    )


def _digests(out):
    return {
        p.relative_to(out).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(out.rglob("*"))
        if p.is_file()
    }


def _psse_entries(run):
    """``psse/`` and every hidden ``.psse*`` sibling in the run directory (GK A2 K5)."""
    return sorted(
        p.name
        for p in run.iterdir()
        if p.name.startswith((D.PSSE_DIR, f".{D.PSSE_DIR}"))
    )


def test_without_a_plant_or_model_set_every_file_matches_master(tmp_path):
    run = _run(tmp_path)
    D.psse_campus(run)
    assert (
        _digests(run / D.PSSE_DIR) == MASTER_SHA256
    )  # the whole set: no new file escapes
    assert _psse_entries(run) == ["psse"]  # no staging left behind


def test_every_island_hour_carries_the_plant_the_scripts_and_the_citation(tmp_path):
    from gridspine.handoff.psse_pack import write_psse_pack
    from tests.gridspine.test_psse_pack import _hour_campus

    run, ms = _run(tmp_path), _model_set()
    bundles = D.psse_campus(run, plant=PLANT, model_set=ms, variant="detailed")
    assert [b.path.name for b in bundles] == ["TEST_HUB_p2030_h0", "TEST_HUB_p2030_h2"]
    hc, case, lines, grid = _hour_campus(tmp_path / "direct")
    direct = write_psse_pack(
        tmp_path / "pack",
        hc,
        case,
        lines,
        grid,
        plant=PLANT,
        model_set=ms,
        variant="detailed",
    )
    assert (
        direct["model_set"]["variant"] == "detailed"
        and direct["model_set"]["model_set_id"] == ms.model_set_id
    )
    for b in bundles:
        assert b.path.parent == run / D.PSSE_DIR and b.path.is_dir()
        pack = b.path / SUBDIR
        m = json.loads((pack / "manifest.json").read_text())
        dyr = (pack / f"{b.path.name}.dyr").read_text().splitlines()
        # PV1 on MV1 (bus 2), one REPCA1 measuring TR1 (bus 2 -> PCC, bus 1)
        assert [ln for ln in dyr if "'REPCA1'" in ln] == [
            "     2 'REPCA1' '2 '     1     2     1  '1 '     0     1     1"
        ]
        assert sorted(p.name for p in pack.glob("run_*.py")) == SCRIPTS
        assert sorted(f for f in m["files"] if f.startswith("run_")) == SCRIPTS
        assert m["model_set"] == direct["model_set"]
        assert (
            m["plant_controller_not_written"] is None
            and m["scripts_not_written"] is None
        )


def test_a_model_set_of_another_campus_is_refused_before_anything_is_written(tmp_path):
    other = campus_spec()
    other["campus"]["name"] = "OTHER_HUB"
    run, ms = _run(tmp_path), _model_set(other)
    with pytest.raises(
        ContractError,
        match=rf"psse: model set {ms.model_set_id} detailed does not describe "
        r"this run's campus \(model hash [0-9a-f]{12}, the model set's",
    ):
        D.psse_campus(run, plant=PLANT, model_set=ms, variant="detailed")
    assert _psse_entries(run) == []


def test_the_check_reads_the_variant_given_not_another(tmp_path):
    """The run's campus is the model set's detailed variant only: citing it as the aggregated one is refused."""
    run, s = _run(tmp_path), campus_spec()
    ms = _model_set_with_aggregated(s)
    D.psse_campus(run, model_set=ms, variant="detailed")
    with pytest.raises(
        ContractError,
        match=rf"{ms.model_set_id} aggregated does not describe this run's campus",
    ):
        D.psse_campus(_run(tmp_path / "b"), model_set=ms, variant="aggregated")
    assert _psse_entries(tmp_path / "b" / "run") == []


def _model_set_with_aggregated(s):
    import datetime

    agg = campus_spec()
    agg["campus"]["name"] = "TEST_HUB_EQ"
    return new_model_set(
        s,
        {"study": "GC-04d"},
        aggregated=agg,
        now=datetime.datetime(2026, 11, 24, tzinfo=datetime.UTC),
    )


def test_a_variant_not_frozen_is_refused_naming_the_model_set(tmp_path):
    run, ms = _run(tmp_path), _model_set()
    with pytest.raises(
        ContractError,
        match=rf"model set {ms.model_set_id}: the aggregated variant was not frozen",
    ):
        D.psse_campus(run, model_set=ms, variant="aggregated")
    with pytest.raises(
        ContractError, match=rf"model set {ms.model_set_id}: unknown variant 'both'"
    ):
        D.psse_campus(run, model_set=ms, variant="both")
    assert _psse_entries(run) == []


@pytest.mark.parametrize("campus_yaml", [None, "campus: [unclosed\n", b"\xff\xfe\x00"])
def test_a_run_whose_campus_cannot_be_read_is_refused_naming_the_model_set(
    tmp_path, campus_yaml
):
    run, ms = _run(tmp_path), _model_set()
    path = run / D.CAMPUS_YAML
    if campus_yaml is None:
        path.unlink()
    elif isinstance(campus_yaml, bytes):
        path.write_bytes(campus_yaml)
    else:
        path.write_text(campus_yaml)
    with pytest.raises(
        ContractError,
        match=rf"psse: model set {ms.model_set_id} detailed: cannot read this "
        r"run's campus",
    ):
        D.psse_campus(run, model_set=ms, variant="detailed")
    assert _psse_entries(run) == []


def test_a_model_set_without_its_variant_is_refused_by_the_pack_leaving_no_tree(
    tmp_path,
):
    run = _run(tmp_path)
    with pytest.raises(
        ContractError, match="give the GC-01 model_set and its variant together"
    ):
        D.psse_campus(run, model_set=_model_set())
    with pytest.raises(
        ContractError, match="give the GC-01 model_set and its variant together"
    ):
        D.psse_campus(run, variant="detailed")
    assert _psse_entries(run) == []


def test_a_plant_that_is_not_a_converter_is_refused_by_the_pack_leaving_no_tree(
    tmp_path,
):
    """psse_pack's own rule, met after the first bundle's files: the staging tree goes with it (GK A2 Q3)."""
    run = _run(tmp_path)
    with pytest.raises(
        ContractError, match="plant unit 'GEN1' is not a grid-following converter"
    ):
        D.psse_campus(run, plant=Plant("GEN1", PocBranch("trafo", 0, 0)))
    assert _psse_entries(run) == []


def test_a_refusal_keeps_the_earlier_tree_and_a_new_call_replaces_it_whole(tmp_path):
    run = _run(tmp_path)
    D.psse_campus(run, hours=[(2030, 1)])
    before = _digests(run / D.PSSE_DIR)
    with pytest.raises(ContractError, match="no hour 7"):
        D.psse_campus(
            run, hours=[(2030, 0), (2030, 7)]
        )  # hour 0 is written before hour 7 is refused
    assert _digests(run / D.PSSE_DIR) == before
    assert _psse_entries(run) == ["psse"]
    D.psse_campus(run)
    assert (
        _digests(run / D.PSSE_DIR) == MASTER_SHA256
    )  # hour 1's bundle is gone, not mixed in


def test_the_check_hashes_the_campus_yaml_as_stored(tmp_path):
    """The hash is the run's stored spec, read back: a run written from the same campus matches."""
    run, ms = _run(tmp_path), _model_set()
    assert yaml.safe_load((run / D.CAMPUS_YAML).read_text()) == campus_spec()
    assert D._cited_spec(run, ms, "detailed") == campus_spec()


def test_a_run_of_the_aggregated_campus_cites_the_aggregated_variant(tmp_path):
    """The variant given reaches every pack: a run whose campus is the aggregated spec cites that variant."""
    s = campus_spec()
    ms = _model_set_with_aggregated(s)
    agg = ms.spec("aggregated")
    run = write_run(tmp_path / "run", agg, selected=THREE)
    bundles = D.psse_campus(run, model_set=ms, variant="aggregated")
    assert [b.path.name for b in bundles] == [
        "TEST_HUB_EQ_p2030_h0",
        "TEST_HUB_EQ_p2030_h2",
    ]
    for b in bundles:
        m = json.loads((b.path / SUBDIR / "manifest.json").read_text())
        assert m["model_set"] == {
            "model_set_id": ms.model_set_id,
            "data_hash": ms.data_hash,
            "variant": "aggregated",
            "model_hash": ms.model_hashes["aggregated"],
        }
        assert ms.model_hashes["aggregated"] != ms.model_hashes["detailed"]
    with pytest.raises(
        ContractError,
        match=rf"{ms.model_set_id} detailed does not describe this run's campus",
    ):
        D.psse_campus(run, model_set=ms, variant="detailed")


def test_no_hours_write_no_tree_and_leave_an_earlier_one_alone(tmp_path):
    """As on master (GK A2 K4): an empty hour list writes nothing and replaces nothing."""
    run = _run(tmp_path)
    assert D.psse_campus(run, hours=[]) == []
    assert _psse_entries(run) == []
    D.psse_campus(run)
    assert D.psse_campus(run, hours=[]) == []
    assert _digests(run / D.PSSE_DIR) == MASTER_SHA256 and _psse_entries(run) == [
        "psse"
    ]


def test_a_stale_stage_of_a_killed_call_is_neither_read_nor_cleared(tmp_path):
    """
    Each call stages in its own fresh ``.psse.partial-<hex>`` (GK A2 K3): a stage a killed process left is
    never written into or read, and is not cleared either, since it may be a running call's.
    """
    run = _run(tmp_path)
    for stale in (".psse.partial", ".psse.partial-dead", ".psse.old-dead"):
        (run / stale / "TEST_HUB_p2030_h0").mkdir(parents=True)
        (run / stale / "TEST_HUB_p2030_h0" / "junk.txt").write_text("stale")
    D.psse_campus(run)
    assert _digests(run / D.PSSE_DIR) == MASTER_SHA256
    assert _psse_entries(run) == [
        ".psse.old-dead",
        ".psse.partial",
        ".psse.partial-dead",
        "psse",
    ]
    assert (
        run / ".psse.partial-dead" / "TEST_HUB_p2030_h0" / "junk.txt"
    ).read_text() == "stale"


def test_a_call_interleaved_with_another_keeps_its_own_hours(tmp_path, monkeypatch):
    """
    Call B runs whole while call A is between its hours (GK A2 K1): B's tree is whole when B returns, A's
    stage is untouched by B, and A's tree replaces B's when A returns (last writer wins).
    """
    from gridspine.handoff import campus_bundle as CB

    run, real, seen = _run(tmp_path), CB.export_campus_bundle, {}

    def export(outdir, *a, **kw):
        b = real(outdir, *a, **kw)
        if not seen:
            seen["started"] = True  # B's own exports pass straight through
            seen["b"] = D.psse_campus(run, hours=[(2030, 1)])
            seen["b_tree"] = _digests(run / D.PSSE_DIR)
            assert all(x.path.is_dir() for x in seen["b"])
        return b

    monkeypatch.setattr(CB, "export_campus_bundle", export)
    a = D.psse_campus(run)
    assert sorted(seen["b_tree"]) and all(
        k.startswith("TEST_HUB_p2030_h1/") for k in seen["b_tree"]
    )
    assert all(x.path.is_dir() for x in a)
    assert _digests(run / D.PSSE_DIR) == MASTER_SHA256 and _psse_entries(run) == [
        "psse"
    ]


def test_the_old_tree_is_put_aside_before_the_new_one_lands(tmp_path, monkeypatch):
    """A delete of the old tree that fails leaves the new tree whole and the old one hidden aside (GK A2 K2)."""
    run = _run(tmp_path)
    D.psse_campus(run, hours=[(2030, 1)])
    real = D.shutil.rmtree

    def rmtree(path, *a, **kw):
        if Path(path).name.startswith(".psse.old-"):
            raise OSError("cannot delete")
        return real(path, *a, **kw)

    monkeypatch.setattr(D.shutil, "rmtree", rmtree)
    D.psse_campus(run)
    assert _digests(run / D.PSSE_DIR) == MASTER_SHA256
    (old,) = [p for p in run.iterdir() if p.name.startswith(".psse.old-")]
    assert sorted(p.name for p in old.iterdir()) == ["TEST_HUB_p2030_h1"]
    assert [p for p in _psse_entries(run) if p.startswith(".psse.partial")] == []


def test_a_failed_swap_puts_the_old_tree_back(tmp_path, monkeypatch):
    """When the stage cannot be renamed in, the earlier tree is restored and the error is raised."""
    run = _run(tmp_path)
    D.psse_campus(run, hours=[(2030, 1)])
    before, real = _digests(run / D.PSSE_DIR), Path.rename

    def rename(self, target):
        if self.name.startswith(".psse.partial-"):
            raise PermissionError("rename refused")
        return real(self, target)

    monkeypatch.setattr(Path, "rename", rename)
    with pytest.raises(PermissionError, match="rename refused"):
        D.psse_campus(run)
    assert _digests(run / D.PSSE_DIR) == before and _psse_entries(run) == ["psse"]


def test_a_tree_landing_between_the_renames_is_replaced_not_mixed(
    tmp_path, monkeypatch
):
    """Another call's tree landing between this call's two renames is put aside in turn: last writer wins."""
    run = _run(tmp_path)
    D.psse_campus(run, hours=[(2030, 1)])
    real, landed = Path.rename, []

    def rename(self, target):
        if self.name.startswith(".psse.partial-") and not landed:
            landed.append(True)
            (run / D.PSSE_DIR / "OTHER").mkdir(parents=True)
            (run / D.PSSE_DIR / "OTHER" / "x.txt").write_text("other call")
        return real(self, target)

    monkeypatch.setattr(Path, "rename", rename)
    D.psse_campus(run)
    assert (
        landed
        and _digests(run / D.PSSE_DIR) == MASTER_SHA256
        and _psse_entries(run) == ["psse"]
    )


def test_a_swap_that_never_settles_is_refused_leaving_no_stage(tmp_path, monkeypatch):
    run = _run(tmp_path)
    real = Path.rename

    def rename(self, target):
        if self.name.startswith(".psse.partial-"):
            (run / D.PSSE_DIR / "OTHER").mkdir(parents=True, exist_ok=True)
            (run / D.PSSE_DIR / "OTHER" / "x.txt").write_text("other call")
        return real(self, target)

    monkeypatch.setattr(Path, "rename", rename)
    with pytest.raises(
        ContractError,
        match=rf"kept changing under concurrent calls; tried {D.SWAP_TRIES} times",
    ):
        D.psse_campus(run)
    assert [p for p in _psse_entries(run) if p.startswith(".psse.partial")] == []
