"""The project's model-set store (GC-04e): what ``save`` writes, ``read`` and
``matching`` read back (writer -> reader contract), and every file that must
never be cited: edited after its freeze, filed under another id, unreadable,
not a fresh freeze, or of another campus."""

import datetime
import json

import pytest
import yaml

from gridspine.ingest.aggregate import freeze
from gridspine.schema.contracts import ContractError
from gridspine.schema.model_set import manifest
from services.grid_compliance import model_sets as store
from tests.test_grid_compliance import CAMPUS

T0 = datetime.datetime(2026, 12, 3, 9, 0, tzinfo=datetime.UTC)


def _spec(name="x"):
    return yaml.safe_load(CAMPUS.format(name=name))


def _ms(name="x", network="n1", now=T0):
    return freeze(_spec(name), {"network": network}, aggregated=False, now=now)


def test_what_save_writes_read_and_matching_read_back(tmp_path):
    ms = _ms()
    path = store.save(tmp_path, ms)
    assert path == tmp_path / f"{ms.model_set_id}.json"
    back = store.read(path)
    assert manifest(back, "detailed") == manifest(ms, "detailed")
    assert (
        back.specs == ms.specs
        and back.params == {"network": "n1"}
        and back.created_utc == "2026-12-03T09:00:00+00:00"
    )
    found, variant = store.matching(tmp_path, _spec(), {ms.model_set_id})
    assert (found.model_set_id, variant) == (ms.model_set_id, "detailed")


def test_the_store_takes_its_folder_as_a_string_too(tmp_path):
    ms = _ms()
    path = store.save(str(tmp_path / "new"), ms)
    assert path == tmp_path / "new" / f"{ms.model_set_id}.json"
    assert (
        store.matching(str(tmp_path / "new"), _spec(), {ms.model_set_id})[
            0
        ].model_set_id
        == ms.model_set_id
    )


def test_nothing_matches_another_campus_an_empty_store_or_a_freeze_that_is_not_fresh(
    tmp_path,
):
    ms = _ms()
    assert store.matching(tmp_path / "none", _spec(), {ms.model_set_id}) is None
    store.save(tmp_path, ms)
    assert store.matching(tmp_path, _spec("y"), {ms.model_set_id}) is None
    assert store.matching(tmp_path, _spec(), frozenset()) is None
    assert store.matching(tmp_path, _spec(), {"ms-000000000000"}) is None


def test_of_several_citable_freezes_the_latest_then_the_greatest_id_is_cited(tmp_path):
    early, late = (
        _ms(network="n1"),
        _ms(network="n2", now=T0 + datetime.timedelta(minutes=1)),
    )
    tie = _ms(network="n3", now=T0 + datetime.timedelta(minutes=1))
    for ms in (early, late, tie):
        store.save(tmp_path, ms)
    ids = {early.model_set_id, late.model_set_id, tie.model_set_id}
    assert store.matching(tmp_path, _spec(), ids)[0].model_set_id == max(
        late.model_set_id, tie.model_set_id
    )
    assert (
        store.matching(tmp_path, _spec(), {early.model_set_id, late.model_set_id})[
            0
        ].model_set_id
        == late.model_set_id
    )
    assert (
        store.matching(tmp_path, _spec(), {early.model_set_id})[0].model_set_id
        == early.model_set_id
    )


def test_a_file_edited_after_the_freeze_is_never_cited(tmp_path, caplog):
    ms = _ms()
    path = store.save(tmp_path, ms)
    d = json.loads(path.read_text())
    d["params"]["network"] = "n2"
    path.write_text(json.dumps(d))
    with pytest.raises(
        ContractError,
        match=rf"stored model set '{ms.model_set_id}' does not match its frozen data",
    ):
        store.read(path)
    assert store.matching(tmp_path, _spec(), {ms.model_set_id}) is None
    assert f"model set {ms.model_set_id}.json not read, so never cited" in caplog.text


def test_a_file_filed_under_another_id_is_never_cited(tmp_path):
    ms = _ms()
    other = tmp_path / "ms-0123456789ab.json"
    store.save(tmp_path, ms).rename(other)
    with pytest.raises(
        ContractError,
        match=rf"^stored model set {ms.model_set_id} is filed as ms-0123456789ab\.json$",
    ):
        store.read(other)
    assert (
        store.matching(tmp_path, _spec(), {"ms-0123456789ab", ms.model_set_id}) is None
    )


@pytest.mark.parametrize("text", ["{not json", "[]", '{"model_set_id": "x"}', "\udcff"])
def test_an_unreadable_file_is_skipped_and_a_good_one_still_cited(tmp_path, text):
    ms = _ms()
    store.save(tmp_path, ms)
    (tmp_path / "ms-bad000000000.json").write_bytes(
        text.encode("utf-8", "surrogateescape")
    )
    found, _ = store.matching(tmp_path, _spec(), {ms.model_set_id, "ms-bad000000000"})
    assert found.model_set_id == ms.model_set_id
