"""Save As, Save a Copy and a new scenario carry the grid study (engine check E7-05).

One data-centre project is solved and its grid run buys equipment, once for the module's long test; the folder
tests need no solve."""

from __future__ import annotations

import io
import contextlib
import json
import os
import shutil
import time

import openpyxl
import pytest

from services import campus_copy as CC
from services import campus_electrical_service as ce
from services import project_contents as PC
from tests.test_campus_electrical_milp_job import FakeEngine

pytestmark = pytest.mark.skipif(
    not ce.CAMPUS_AVAILABLE, reason="gridspine is not in this build"
)

FILES = {
    "campus_input.yaml": "campus: {}\n",
    "campus_assets.yaml": "a: 1\n",
    "settings.json": '{"margin": 0.3, "profile": "my_code"}',
    "draft_notes.json": "[]",
    "grid_code.json": '{"profile": "my_code"}',
    "background/measurement.csv": "order\n5\n",
    "run/campus_investment.csv": "need\nx\n",
    "run/campus_hourly.csv": "a\n1\n",
    "run/island_unit_hourly.csv": "a\n1\n",
    "run_milp/campus_investment.csv": "need\ny\n",
}
LEFT = {
    "grid_codes/my_code.yaml": "title: Mine\n",
    "grid_codes/documents/x.pdf": "%PDF",
    "run/psse/DC_p2030_h1/case.raw": "raw",
    "run/powerfactory/DC_p2030_h1/x.dgs": "dgs",
    "run/compliance/judgment.json": "{}",
    "run/judgment_source.json": "{}",
}


def _write(root, files, network=b"net"):
    root.mkdir(parents=True, exist_ok=True)
    (root / "network.nc").write_bytes(network)
    for rel, text in files.items():
        path = root / "campus_electrical" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


def _tree(root) -> dict:
    d = root / "campus_electrical"
    return {
        str(p.relative_to(d)): p.read_text()
        for p in sorted(d.rglob("*"))
        if p.is_file()
    }


def _no_leftovers(root):
    assert not [p.name for p in root.iterdir() if p.name.startswith(".")]


@pytest.mark.parametrize("op", [PC.SAVE_AS, PC.FORK])
def test_the_copy_holds_the_study_and_not_the_licensed_or_hand_off_files(tmp_path, op):
    a, b = tmp_path / "a", tmp_path / "b"
    _write(a, {**FILES, **LEFT})
    _write(b, {})
    CC.copy_grid_study(a, b, op=op)
    assert _tree(b) == FILES
    _no_leftovers(b)


def test_a_snapshot_carries_none_of_it():
    assert PC.entries(PC.SNAPSHOT, group=PC.CAMPUS) == ()


@pytest.mark.parametrize("source", [{}, {"campus_input.yaml": "new"}])
def test_a_project_copied_over_keeps_nothing_of_its_own_study_but_its_licensed_files(
    tmp_path, source
):
    a, b = tmp_path / "a", tmp_path / "b"
    _write(a, source)
    _write(b, {**FILES, **LEFT})
    CC.copy_grid_study(a, b, op=PC.SAVE_AS)
    kept = {k: v for k, v in LEFT.items() if k.startswith("grid_codes/")}
    assert _tree(b) == {**source, **kept}


@pytest.mark.parametrize("busy", ["a", "b"])
def test_nothing_is_copied_while_a_grid_run_holds_either_project(tmp_path, busy):
    a, b = tmp_path / "a", tmp_path / "b"
    _write(a, FILES)
    _write(b, {"run/campus_investment.csv": "own"})
    with ce._lock(tmp_path / busy / "campus_electrical" / "run"):
        with pytest.raises(CC.GridStudyNotCopied) as exc:
            CC.copy_grid_study(a, b, op=PC.SAVE_AS)
    assert exc.value.busy
    # The source's run: the copy holds neither study. The destination's own: it is left to finish.
    assert _tree(b) == ({} if busy == "a" else {"run/campus_investment.csv": "own"})
    for root in (a, b):
        assert not ce._lock(root / "campus_electrical" / "run").locked()
    _no_leftovers(b)


def test_nothing_is_copied_while_a_joint_optimisation_runs(tmp_path, monkeypatch):
    a, b = tmp_path / "a", tmp_path / "b"
    _write(a, FILES)
    _write(b, {})
    monkeypatch.setitem(
        ce._MILP_JOBS,
        str(a / "campus_electrical"),
        {"state": "running", "thread": None},
    )
    with pytest.raises(CC.GridStudyNotCopied):
        CC.copy_grid_study(a, b, op=PC.SAVE_AS)
    assert _tree(b) == {}


@pytest.mark.parametrize("step", ["copytree", "place", "staging folder"])
def test_a_copy_that_fails_part_way_leaves_nothing_of_either_study(
    tmp_path, monkeypatch, step
):
    a, b = tmp_path / "a", tmp_path / "b"
    _write(a, FILES)
    _write(b, {"run/campus_investment.csv": "old", "campus_input.yaml": "old"})
    if step == "copytree":
        real = shutil.copytree

        def fail(src, *args, **kw):
            if src.name == "run_milp":
                raise OSError("disk full")
            return real(src, *args, **kw)

        monkeypatch.setattr(CC.shutil, "copytree", fail)
    elif step == "staging folder":
        real_mkdir = CC.Path.mkdir

        def fail(self, *args, **kw):
            if ".new-" in self.name:
                raise OSError("disk full")
            return real_mkdir(self, *args, **kw)

        monkeypatch.setattr(CC.Path, "mkdir", fail)
    else:
        real_replace = CC.os.replace

        def fail(src, dst):
            if ".new-" in str(src) and str(src).endswith("run_milp"):
                raise OSError("disk full")
            return real_replace(src, dst)

        monkeypatch.setattr(CC.os, "replace", fail)
    with pytest.raises(CC.GridStudyNotCopied) as exc:
        CC.copy_grid_study(a, b, op=PC.SAVE_AS)
    assert not exc.value.busy and _tree(b) == {}
    monkeypatch.undo()
    _no_leftovers(b)


def _net(path, name="one", load=10.0, objective=1.0):
    import pypsa

    n = pypsa.Network(name=name)
    n.add("Bus", "b")
    n.add("Load", "l", bus="b", p_set=load)
    n.meta["objective"] = objective
    path.parent.mkdir(parents=True, exist_ok=True)
    n.export_to_netcdf(str(path))
    return ce._sha256_file(path)


@pytest.mark.parametrize(
    "other, same",
    [({"name": "two"}, True), ({"load": 11.0}, False), ({"objective": 2.0}, False)],
)
def test_two_network_files_are_the_same_when_only_the_name_differs(
    tmp_path, other, same
):
    a, b = tmp_path / "a.nc", tmp_path / "b.nc"
    assert _net(a) != _net(b, **other)
    assert CC.same_network(a, b) is same
    shutil.copy(a, b)
    assert CC.same_network(a, b) is True


def test_a_network_file_with_a_damaged_block_keeps_the_copy_going(
    tmp_path, monkeypatch
):
    import xarray

    a, b = tmp_path / "a.nc", tmp_path / "b.nc"
    _net(a)
    _net(b, name="two")

    def damaged(self, other):
        raise RuntimeError("NetCDF: HDF error")

    monkeypatch.setattr(xarray.Dataset, "identical", damaged)
    assert CC.same_network(a, b) is False


def test_a_project_copied_onto_itself_keeps_its_grid_study(tmp_path):
    a = tmp_path / "a"
    _write(a, FILES)
    CC.copy_grid_study(a, tmp_path / "x" / ".." / "a", op=PC.SAVE_AS)
    assert _tree(a) == FILES


def test_a_build_without_the_grid_engine_leaves_the_folders_alone(
    tmp_path, monkeypatch
):
    a, b = tmp_path / "a", tmp_path / "b"
    _write(a, FILES)
    _write(b, {"campus_input.yaml": "own"})
    monkeypatch.setattr(ce, "CAMPUS_AVAILABLE", False)
    CC.copy_grid_study(a, b, op=PC.SAVE_AS)
    assert _tree(b) == {"campus_input.yaml": "own"}


@pytest.mark.parametrize("link", ["settings.json", "run"])
def test_a_link_inside_the_study_is_not_followed(tmp_path, link):
    a, b, c = tmp_path / "a", tmp_path / "b", tmp_path / "c"
    _write(a, {"campus_input.yaml": "x"})
    _write(b, {})
    _write(c, FILES)
    (a / "campus_electrical" / link).symlink_to(c / "campus_electrical" / link)
    CC.copy_grid_study(a, b, op=PC.SAVE_AS)
    assert _tree(b) == {"campus_input.yaml": "x"}


def test_a_run_folder_is_copied_without_links_and_keeps_nested_names(tmp_path):
    """Only a hand-off folder at the top of the run stays behind; a link is left out at any depth."""
    a, b, c = tmp_path / "a", tmp_path / "b", tmp_path / "c"
    _write(a, {"run/charts/psse": "kept", "run/psse/case.raw": "left"})
    _write(b, {})
    _write(c, {"x.csv": "elsewhere"})
    link = a / "campus_electrical/run/charts/link.csv"
    link.symlink_to(c / "campus_electrical/x.csv")
    CC.copy_grid_study(a, b, op=PC.SAVE_AS)
    assert _tree(b) == {"run/charts/psse": "kept"}


@pytest.mark.parametrize(
    "ran_on, name",
    [
        ("study_solve.nc", "study_solve.nc"),
        ("network.nc", "network.nc"),
        (None, "network.nc"),
    ],
)
def test_the_copied_run_names_its_own_projects_file(tmp_path, ran_on, name):
    """A run on the Guided study's solve must not read as one on the project's network."""
    a, b = tmp_path / "a", tmp_path / "b"
    path = ran_on and str(a / ran_on)
    manifest = json.dumps({"network_path": path, "network_sha256": "0" * 64})
    _write(a, {"run/campus_manifest.json": manifest})
    _write(b, {})
    CC.copy_grid_study(a, b, op=PC.SAVE_AS)
    got = json.loads(_tree(b)["run/campus_manifest.json"])
    assert got == {"network_path": str(b / name), "network_sha256": "0" * 64}


@pytest.mark.parametrize("folder", ["psse", "powerfactory"])
@pytest.mark.parametrize(
    "files, status, copied",
    [
        (True, '{"bundles": 1, "plant": "x"}', {"skipped": CC.BUNDLES_LEFT}),
        (False, '{"skipped": "no island critical hours in this run"}', None),
        (
            False,
            '{"error": "the export failed", "plant": "x"}',
            {"error": "the export failed"},
        ),
        (False, "not json", {}),
        (False, "[]", {}),
        (False, "", {}),
    ],
)
def test_hand_off_files_are_said_to_stay_behind_only_when_there_were_some(
    tmp_path, folder, files, status, copied
):
    a, b, c = tmp_path / "a", tmp_path / "b", tmp_path / "c"
    run = {"run/campus_manifest.json": "{}", f"run/{folder}_status.json": status}
    if files:
        run[f"run/{folder}/DC_p2030_h1/case.txt"] = "x"
    _write(a, run)
    _write(b, {})
    _write(c, {})
    CC.copy_grid_study(a, b, op=PC.SAVE_AS)
    CC.copy_grid_study(b, c, op=PC.SAVE_AS)  # a copy of the copy says the same
    want = json.loads(status) if copied is None else copied
    for root in (b, c):
        got = root / "campus_electrical/run" / f"{folder}_status.json"
        assert (json.loads(got.read_text()) if got.is_file() else {}) == want


@pytest.mark.parametrize("missing", ["a", "b"])
def test_a_run_without_its_network_file_is_copied_as_out_of_date(tmp_path, missing):
    from services.adequacy.island_config import SIDECAR_NAME

    a, b = tmp_path / "a", tmp_path / "b"
    sha = _net(a / "network.nc")
    shutil.copytree(a, b)
    (a / "campus_electrical" / "run").mkdir(parents=True)
    manifest = {"network_path": "network.nc", "network_sha256": sha}
    (a / "campus_electrical/run/campus_manifest.json").write_text(json.dumps(manifest))
    (tmp_path / missing / "network.nc").unlink()
    (tmp_path / ("b" if missing == "a" else "a") / SIDECAR_NAME).write_text("{}")
    CC.copy_grid_study(a, b, op=PC.SAVE_AS)
    got = json.loads((b / "campus_electrical/run/campus_manifest.json").read_text())
    assert got["network_sha256"] == sha


@pytest.mark.parametrize("source", [None, "empty"])
def test_a_project_saved_over_leaves_no_run_to_be_put_back(tmp_path, source):
    a, b = tmp_path / "a", tmp_path / "b"
    _write(a, {})
    _write(b, {**FILES, f"{ce._RUN_BACKUP}/campus_investment.csv": "older"})
    if source:
        CC.copy_grid_study(a, b, op=PC.SAVE_AS)
    else:
        CC.clear_grid_study(b, op=PC.SAVE_AS)
    assert _tree(b) == {}


@pytest.mark.parametrize("stuck", ["campus_input.yaml", "run", "run_milp", "run.bak"])
@pytest.mark.parametrize("source", ["none", "no study", "a study", "failing"])
def test_an_old_study_that_cannot_be_moved_stays_whole(
    tmp_path, monkeypatch, stuck, source
):
    """Half of it would count: a run without its campus file reads current."""
    a, b = tmp_path / "a", tmp_path / "b"
    old = {**FILES, "run.bak/campus_investment.csv": "older"}
    _write(
        a,
        {}
        if source == "no study"
        else {"campus_input.yaml": "new", "run/x.csv": "new"},
    )
    _write(b, old)
    real = os.replace

    def locked(src, dst):
        if src == b / "campus_electrical" / stuck or (
            source == "failing" and ".new-" in str(src)
        ):
            raise OSError("in use")
        real(src, dst)

    monkeypatch.setattr(CC.os, "replace", locked)
    with pytest.raises(CC.GridStudyNotCopied) as exc:
        CC.copy_grid_study(None if source == "none" else a, b, op=PC.SAVE_AS)
    assert exc.value.kept and str(exc.value) == CC.NOT_COPIED_OLD_KEPT
    assert _tree(b) == old
    _no_leftovers(b)


def test_no_run_is_ever_there_without_its_campus_file(tmp_path, monkeypatch):
    """A process that ends between two moves must not leave a run without the campus file: it reads current."""
    a, b = tmp_path / "a", tmp_path / "b"
    _write(a, FILES)
    _write(b, {**FILES, "run.bak/campus_investment.csv": "older"})
    d, seen, real = b / "campus_electrical", [], os.replace

    def watched(src, dst):
        real(src, dst)
        runs = [n for n in ("run", "run_milp", "run.bak") if (d / n).exists()]
        seen.append((bool(runs), (d / "campus_input.yaml").exists()))

    monkeypatch.setattr(CC.os, "replace", watched)
    CC.copy_grid_study(a, b, op=PC.SAVE_AS)
    assert _tree(b) == FILES
    assert (False, True) in seen and (False, False) in seen
    assert (True, False) not in seen


def test_a_run_folder_that_is_a_link_is_removed_as_a_link(tmp_path):
    b, c = tmp_path / "b", tmp_path / "c"
    _write(b, {"campus_input.yaml": "own"})
    _write(c, FILES)
    (b / "campus_electrical/run").symlink_to(c / "campus_electrical/run")
    CC.clear_grid_study(b, op=PC.SAVE_AS)
    assert _tree(b) == {} and _tree(c) == FILES
    assert not (b / "campus_electrical/run").is_symlink()


def test_a_linked_campus_folder_is_not_followed_and_the_user_is_told(tmp_path):
    a, b, c = tmp_path / "a", tmp_path / "b", tmp_path / "c"
    _write(a, {})
    _write(b, {})
    _write(c, FILES)
    (a / "campus_electrical").symlink_to(c / "campus_electrical")
    with pytest.raises(CC.GridStudyNotCopied) as exc:
        CC.copy_grid_study(a, b, op=PC.SAVE_AS)
    assert str(exc.value) == CC.FAILED and _tree(b) == {} and _tree(c) == FILES


def test_two_network_files_with_other_tables_are_not_the_same(tmp_path):
    import pypsa

    a, b = tmp_path / "a.nc", tmp_path / "b.nc"
    _net(a)
    n = pypsa.Network(str(a))
    n.add("Generator", "g", bus="b")
    n.export_to_netcdf(str(b))
    assert CC.same_network(a, b) is False and CC.same_network(b, a) is False


@pytest.mark.parametrize(
    "ran_on, copied, current",
    [
        ("source", {"name": "two"}, True),  # a Save As
        (
            "source",
            {"load": 11.0},
            False,
        ),  # a Save As with an edit the source was not saved with
        ("older", {"name": "two"}, False),  # a study already out of date in the source
    ],
)
def test_the_copied_run_is_current_only_when_it_was_and_the_network_is_the_same(
    tmp_path, ran_on, copied, current
):
    a, b = tmp_path / "a", tmp_path / "b"
    source = _net(a / "network.nc")
    now = _net(b / "network.nc", **copied)
    ran = source if ran_on == "source" else "0" * 64
    manifest = json.dumps(
        {"network_path": str(a / "network.nc"), "network_sha256": ran, "units": 3}
    )
    own = json.dumps(
        {"network_path": str(a / "network.nc"), "network_sha256": "1" * 64}
    )
    for rel, text in {
        "run/campus_manifest.json": manifest,
        "run_milp/campus_manifest.json": manifest,
    }.items():
        (a / "campus_electrical" / rel).parent.mkdir(parents=True)
        (a / "campus_electrical" / rel).write_text(text)
    was = ce._sha256_file(a / "campus_electrical/run/campus_manifest.json")
    basis = a / "campus_electrical/run_milp" / ce.MILP_BASIS_FILE
    basis.write_text(
        json.dumps(
            {"settings": {}, "inputs": {ce.cs.CAMPUS_MANIFEST: was, "campus.yaml": "x"}}
        )
    )

    CC.copy_grid_study(a, b, op=PC.SAVE_AS)
    d = b / "campus_electrical"
    for run in ("run", "run_milp"):
        got = json.loads((d / run / "campus_manifest.json").read_text())
        assert got == {
            "network_path": str(b / "network.nc"),
            "network_sha256": now if current else ran,
            "units": 3,
        }
    inputs = json.loads((d / "run_milp" / ce.MILP_BASIS_FILE).read_text())["inputs"]
    assert inputs == {
        ce.cs.CAMPUS_MANIFEST: ce._sha256_file(d / "run/campus_manifest.json"),
        "campus.yaml": "x",
    }
    assert not (d / "run" / "psse_status.json").exists()

    # A joint optimisation made from another run stays out of date; one of another network keeps its record.
    (a / "campus_electrical/run_milp/campus_manifest.json").write_text(own)
    basis.write_text(
        json.dumps({"settings": {}, "inputs": {ce.cs.CAMPUS_MANIFEST: "other"}})
    )
    CC.copy_grid_study(a, b, op=PC.SAVE_AS)
    assert json.loads((d / "run_milp" / ce.MILP_BASIS_FILE).read_text())["inputs"] == {
        ce.cs.CAMPUS_MANIFEST: "other"
    }
    assert (
        json.loads((d / "run_milp/campus_manifest.json").read_text())["network_sha256"]
        == "1" * 64
    )


def _times(root, **ages):
    """Give each named file a time that many seconds before now."""
    now = time.time()
    for key, age in ages.items():
        os.utime(root / key, (now - age, now - age))


@pytest.mark.parametrize("op", [PC.SAVE_AS, PC.FORK])
def test_every_copied_file_keeps_its_time(tmp_path, op):
    """Some checks tell an old result by its file time, and the page shows the manifest's as "run at"."""
    a, b = tmp_path / "a", tmp_path / "b"
    manifest = json.dumps({"network_path": "network.nc", "network_sha256": "0"})
    run = {
        **FILES,
        "run/campus_manifest.json": manifest,
        "run_milp/campus_manifest.json": manifest,
    }
    run[f"run_milp/{ce.MILP_BASIS_FILE}"] = json.dumps(
        {"settings": {}, "inputs": {ce.cs.CAMPUS_MANIFEST: "x"}}
    )
    _write(a, run)
    _write(b, {})
    d = a / "campus_electrical"
    for i, rel in enumerate(run):
        os.utime(d / rel, (1_700_000_000 + i, 1_700_000_000 + i))
    was = ce._sha256_file(d / "run/campus_manifest.json")
    (d / "run_milp" / ce.MILP_BASIS_FILE).write_text(
        json.dumps({"settings": {}, "inputs": {ce.cs.CAMPUS_MANIFEST: was}})
    )
    os.utime(d / "run_milp" / ce.MILP_BASIS_FILE, (1_700_000_500, 1_700_000_500))
    CC.copy_grid_study(a, b, op=op)
    for rel in run:
        copy = b / "campus_electrical" / rel
        assert copy.stat().st_mtime_ns == (d / rel).stat().st_mtime_ns, rel


@pytest.mark.parametrize("newer", ["settings", "run"])
def test_island_settings_changed_after_the_run_stay_newer_in_the_copy(tmp_path, newer):
    from services.adequacy.island_config import SIDECAR_NAME
    from services.run_actions import _island_newer

    a, b = tmp_path / "a", tmp_path / "b"
    _write(a, FILES)
    (a / SIDECAR_NAME).write_text("{}")
    ran = "campus_electrical/run/campus_hourly.csv"
    old, new = (ran, SIDECAR_NAME) if newer == "settings" else (SIDECAR_NAME, ran)
    _times(a, **{old: 200, new: 100})
    _write(b, {})
    (b / SIDECAR_NAME).write_text(
        "{}"
    )  # a scenario writes the settings again, at the time of the copy
    CC.copy_grid_study(a, b, op=PC.FORK)
    assert (
        _island_newer(a, a / ran) is _island_newer(b, b / ran) is (newer == "settings")
    )


def test_other_island_settings_in_the_copy_keep_their_own_time(tmp_path):
    from services.adequacy.island_config import SIDECAR_NAME

    a, b = tmp_path / "a", tmp_path / "b"
    for root, text in ((a, "{}"), (b, '{"x": 1}')):
        _write(root, FILES)
        (root / SIDECAR_NAME).write_text(text)
    _times(a, **{SIDECAR_NAME: 500})
    own = (b / SIDECAR_NAME).stat().st_mtime_ns
    CC.copy_grid_study(a, b, op=PC.SAVE_AS)
    assert (b / SIDECAR_NAME).stat().st_mtime_ns == own


def test_a_run_folder_still_being_written_is_not_copied(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    _write(a, {**FILES, "run.partial/campus_investment.csv": "half"})
    _write(b, {})
    CC.copy_grid_study(a, b, op=PC.SAVE_AS)
    assert _tree(b) == FILES


def test_a_network_file_that_cannot_be_read_is_no_proof_that_the_run_is_current(
    tmp_path,
):
    a, b = tmp_path / "a.nc", tmp_path / "b.nc"
    _net(a)
    b.write_bytes(b"not a network")
    assert CC.same_network(a, b) is CC.same_network(b, a) is False


@pytest.mark.parametrize("solved", [False, True])
def test_converter_settings_waiting_for_a_solve_travel_and_solved_ones_do_not(
    tmp_path, monkeypatch, solved
):
    from services import campus_island_tuning as cit
    from services import project_registry

    a, b = tmp_path / "a", tmp_path / "b"
    record = json.dumps({"at": 1.0, "changes": [], "recommendation_mtime": 5.0})
    _write(a, {**FILES, cit.APPLIED_FILE: record})
    _write(b, {})
    monkeypatch.setattr(project_registry, "project_dir", lambda project: a)
    monkeypatch.setattr(cit, "_hub_solved_since", lambda project, at: solved)
    CC.copy_grid_study(a, b, op=PC.SAVE_AS, source=object())
    assert _tree(b) == {**FILES, **({} if solved else {cit.APPLIED_FILE: record})}


# ── through the app ──────────────────────────────────────────────────────────


@pytest.fixture
def studied(client, api_project, project_storage_dir):
    """A saved project, open, with a grid study's files in its folder."""
    name = api_project("grid study base")
    _ok(client.get(f"/api/projects/{name}"))
    nc = (project_storage_dir(name) / "network.nc").read_bytes()
    _write(project_storage_dir(name), {**FILES, **LEFT}, network=nc)
    return name


def test_save_as_says_when_a_running_grid_study_was_not_copied(
    client, studied, project_storage_dir
):
    d = project_storage_dir(studied) / "campus_electrical"
    with ce._lock(d / "run"):
        got = _save(client, "grid study copy", rebind=False)
    assert got["grid_study_warning"] == CC.BUSY
    assert not _tree(project_storage_dir("grid study copy"))
    assert "grid_study_warning" not in _save(client, "grid study copy", rebind=False)
    assert _tree(project_storage_dir("grid study copy")) == FILES


def test_save_as_over_a_project_with_a_running_grid_study_says_that_one_is_still_there(
    client, studied, api_project, project_storage_dir
):
    other = api_project("grid study replaced")
    _write(project_storage_dir(other), FILES)
    _ok(client.get(f"/api/projects/{studied}"))
    with ce._lock(project_storage_dir(other) / "campus_electrical" / "run"):
        got = _save(client, other, rebind=False)
    assert got["grid_study_warning"] == CC.NOT_COPIED_OLD_KEPT
    assert _tree(project_storage_dir(other)) == FILES


@pytest.mark.parametrize("running", [False, True])
def test_a_save_whose_source_is_gone_takes_the_replaced_projects_grid_study_out(
    client, studied, api_project, project_storage_dir, monkeypatch, running
):
    """The two reasons reach the user side by side: one never takes the place of the other."""
    from fastapi import HTTPException
    from routers import projects

    other = api_project("grid study replaced")
    _write(project_storage_dir(other), FILES)
    _ok(client.get(f"/api/projects/{studied}"))
    find, ended = projects._source_project, []

    def refused_after_the_save(*args):
        if ended:
            raise HTTPException(404, "gone")
        return find(*args)

    carry = projects._carry_sidecars_on_move

    def access_ends_first(*args, **kwargs):
        ended.append(True)
        return carry(*args, **kwargs)

    monkeypatch.setattr(projects, "_source_project", refused_after_the_save)
    monkeypatch.setattr(projects, "_carry_sidecars_on_move", access_ends_first)
    lock = ce._lock(project_storage_dir(other) / "campus_electrical" / "run")
    with lock if running else contextlib.nullcontext():
        got = _save(client, other, rebind=False)
    assert "was saved, but without the chat" in got["side_files_warning"]
    assert got.get("grid_study_warning") == (CC.NOT_REMOVED if running else None)
    assert _tree(project_storage_dir(other)) == (FILES if running else {})


def test_the_grid_study_comes_from_the_bound_project_not_from_its_name(
    studied, api_project, project_row, _auth_db, seeded_identity, tmp_path, monkeypatch
):
    """As the other side files: the binding decides, also when another project has that name by now."""
    from db.models import User
    from routers import projects
    from services import campus_island_tuning as cit

    api_project("another project")
    row = project_row(studied)
    (tmp_path / "copy").mkdir()
    read = []  # the record of applied converter settings, which a solve made since then ends
    monkeypatch.setattr(cit, "applied_record", lambda project: read.append(project.id))
    with _auth_db[1]() as db:
        user = db.get(User, seeded_identity["user_id"])
        why = projects._carry_grid_study(
            loaded="another project",
            name="copy",
            dest=tmp_path / "copy",
            db=db,
            user=user,
            source_uuid=str(row.id),
        )
    assert why is None and _tree(tmp_path / "copy") == FILES
    assert read == [row.id]


@pytest.mark.parametrize("how", ["replaced", "own", "unforced", "busy"])
def test_a_network_of_no_project_saved_over_one_takes_its_grid_study_out(
    client, studied, project_storage_dir, how
):
    d = project_storage_dir(studied) / "campus_electrical"
    kept = {k: v for k, v in LEFT.items() if k.startswith("grid_codes/")}
    _ok(client.post("/api/network/reset"))
    _ok(client.post("/api/network/buses", json={"name": "other"}))
    if how == "own":  # the caller has this project open: its own save after a reset
        assert "grid_study_warning" not in _save(client, studied, expect=studied)
        assert _tree(project_storage_dir(studied)) == {**FILES, **LEFT}
    elif how == "unforced":  # may be the project's own save too
        client.post(f"/api/projects/{studied}")
        assert _tree(project_storage_dir(studied)) == {**FILES, **LEFT}
    elif how == "busy":
        with ce._lock(d / "run"):
            assert _save(client, studied)["grid_study_warning"] == CC.NOT_REMOVED
        assert _tree(project_storage_dir(studied)) == {**FILES, **LEFT}
    else:
        assert "grid_study_warning" not in _save(client, studied)
        assert _tree(project_storage_dir(studied)) == kept


DAMAGED = [
    b"",
    b'{"netw',
    b"[1]",
    b"null",
    b'"x"',
    b"\xff\xfe{",
    b'{"inputs": [1]}',
    b'{"inputs": null}',
]


@pytest.mark.parametrize("shape", DAMAGED)
@pytest.mark.parametrize("which", ["run", "run_milp", "basis", "applied"])
def test_a_damaged_run_record_does_not_keep_a_scenario_from_being_made(
    client, studied, project_storage_dir, which, shape
):
    from services import campus_island_tuning as cit

    d = project_storage_dir(studied) / "campus_electrical"
    sound = json.dumps({"network_path": "network.nc", "network_sha256": "0"})
    for run in ("run", "run_milp"):
        (d / run / "campus_manifest.json").write_text(sound)
    path = {
        "run": d / "run/campus_manifest.json",
        "run_milp": d / "run_milp/campus_manifest.json",
        "basis": d / "run_milp" / ce.MILP_BASIS_FILE,
        "applied": d / cit.APPLIED_FILE,
    }[which]
    path.write_bytes(shape)
    r = client.post(f"/api/projects/{studied}/scenarios", json={"name": "child"})
    assert r.status_code == 201, r.text
    copy = project_storage_dir("child") / "campus_electrical"
    assert (copy / "campus_input.yaml").read_text() == FILES["campus_input.yaml"]
    # An object is a record, whatever is in it: it names no network, so the run reads out of date.
    lost = which in ("run", "run_milp") and not shape.startswith(b'{"inputs"')
    assert (copy / "run").is_dir() is not (lost and which == "run")
    assert (copy / "run_milp").is_dir() is not lost
    if which in ("basis", "applied"):
        assert (copy / path.relative_to(d)).read_bytes() == shape


def test_a_kept_old_study_reads_out_of_date_beside_the_new_network(
    client, studied, project_storage_dir, project_row, monkeypatch
):
    root = project_storage_dir(studied)
    d = root / "campus_electrical"
    text = ce.yaml.safe_dump({"campus": {}}, sort_keys=False)
    manifest = {
        "campus_sha256": ce.hashlib.sha256(text.encode()).hexdigest(),
        "network_path": str(root / "network.nc"),
        "network_sha256": ce._sha256_file(root / "network.nc"),
    }
    (d / "run/campus_manifest.json").write_text(json.dumps(manifest))
    assert ce._stale(project_row(studied), d) is False
    _ok(client.post("/api/network/reset"))
    _ok(client.post("/api/network/buses", json={"name": "other"}))
    real = os.replace

    def locked(src, dst):
        if src == d / "run":
            raise OSError("in use")
        real(src, dst)

    with monkeypatch.context() as m:
        m.setattr(CC.os, "replace", locked)
        assert _save(client, studied)["grid_study_warning"] == CC.NOT_REMOVED
    assert ce._stale(project_row(studied), d) is True


@pytest.mark.parametrize("why", ["busy", "failed"])
def test_a_scenario_is_refused_whole_when_the_grid_study_cannot_be_copied(
    client, studied, project_storage_dir, monkeypatch, why
):
    lock = ce._lock(project_storage_dir(studied) / "campus_electrical" / "run")
    if why == "busy":
        lock.acquire()
    else:
        monkeypatch.setattr(
            CC, "_bind", lambda *a: (_ for _ in ()).throw(OSError("disk full"))
        )
    try:
        r = client.post(
            f"/api/projects/{studied}/scenarios", json={"name": "grid study scenario"}
        )
    finally:
        if why == "busy":
            lock.release()
    assert (
        r.status_code == 409
        and r.json()["detail"]["error_kind"] == "grid_study_not_copied"
    )
    assert ("is running" in r.json()["detail"]["message"]) is (why == "busy")
    assert "grid study scenario" not in [
        p["name"] for p in _ok(client.get("/api/projects/"))
    ]


def test_a_copy_names_the_uploaded_grid_code_it_does_not_have(
    client, studied, project_storage_dir
):
    """The document stays with its licensee: the copy says which code is missing and never takes the default."""
    from services import grid_code_setting as gcs

    _ok(client.post(f"/api/projects/{studied}/scenarios", json={"name": "set"}))
    child = project_storage_dir("set")
    got = gcs.resolve_dir(child)
    assert (got["id"], got["source"], got["missing"]) == ("my_code", "set", True)
    # The code only the last run was held to is missing the same way.
    (child / "campus_electrical" / "grid_code.json").unlink()
    got = gcs.resolve_dir(child)
    assert (got["id"], got["source"], got["missing"]) == ("my_code", "last_run", True)


def test_a_decision_studys_options_take_no_grid_study(tmp_path):
    """They write another network or other assumptions, so the base's equipment is not theirs."""
    from services.study import forks

    a, b = tmp_path / "a", tmp_path / "b"
    _write(a, FILES)
    b.mkdir()
    forks._copy_walk(a, b)
    assert (b / "network.nc").is_file() and not (b / "campus_electrical").exists()


# ── a real grid run ──────────────────────────────────────────────────────────


def _ok(r):
    assert r.status_code < 300, r.text[:400]
    return r.json()


def _until(read, done, timeout=600.0):
    end = time.time() + timeout
    while time.time() < end:
        if done(got := read()):
            return got
        time.sleep(0.3)
    raise AssertionError(f"timed out on {got}")


def _job(client, job):
    got = _until(
        lambda: next(
            j
            for j in _ok(client.get("/api/simulation/queue"))["jobs"]
            if j["id"] == job["id"]
        ),
        lambda j: j["status"] in ("completed", "failed", "aborted", "interrupted"),
    )
    assert got["status"] == "completed", got


def _save(client, name, **params):
    return _ok(
        client.post(
            f"/api/projects/{name}", params={"force": True, "rebind": True, **params}
        )
    )


def _assets(client, name):
    got = _ok(client.get(f"/api/campus-electrical/{name}/owner-assets"))
    return {k: got[k] for k in ("assets", "source_hash", "stale", "study_method")}


def _state(client, name):
    got = _ok(client.get(f"/api/campus-electrical/{name}"))
    for key in ("run_job", "hub_cost_reason"):
        got.pop(key)
    got["milp"].pop("status")
    return got


def _case(client):
    _ok(client.post("/api/results/investment_case", json={}))
    got = _until(
        lambda: client.get("/api/results/investment_case").json(),
        lambda b: b.get("status") != "running",
    )
    assert got["status"] == "done", got
    book = openpyxl.load_workbook(
        io.BytesIO(client.get("/api/results/investment_case/export.xlsx").content),
        data_only=True,
    )
    head, *rows = book["CashflowLines"].iter_rows(values_only=True)
    return sorted(
        (
            r[head.index("year")],
            r[head.index("value_stream")],
            round(r[head.index("amount")], 2),
        )
        for r in rows
    )


def _solve_edit(client, name):
    row = next(
        x for x in _ok(client.get("/api/network/loads")) if x["name"] == "it_load"
    )
    _ok(
        client.put(
            "/api/network/loads/it_load",
            json={**row, "p_set": float(row["p_set"]) * 1.1},
        )
    )


@pytest.mark.live_solve
@pytest.mark.slow
def test_a_copy_counts_the_same_equipment_and_knows_when_it_is_out_of_date(
    client, project_storage_dir, monkeypatch
):
    base = "Copied data centre"
    _ok(client.post("/api/projects/from_template/eh_datacenter", params={"name": base}))
    _ok(
        client.put(
            f"/api/projects/{base}/site-anchor",
            json={
                "anchor": {
                    "lat": 52.0,
                    "lng": 8.0,
                    "confirmed": True,
                    "source": "manual",
                },
                "expected_revision": client.get(
                    f"/api/projects/{base}/site-anchor"
                ).json()["revision"],
            },
        )
    )
    _save(client, base)
    before = _ok(
        client.post(
            f"/api/projects/{base}/snapshots", json={"label": "before the solve"}
        )
    )
    _job(client, _ok(client.post("/api/simulation/queue", json={"project_id": base})))
    _save(client, base)
    api = f"/api/campus-electrical/{base}"
    _ok(client.post(f"{api}/draft", json={"overwrite": True}))
    # The run takes the user's measurement and the grid operator's outage list; both travel with it.
    _ok(
        client.put(
            f"{api}/background-harmonics",
            files={"file": ("bg.csv", b"order,u_h_pct_p95\n5,2.0\n7,1.1\n")},
            data={"source": "Utility", "measured_on": "2026-10-03"},
        )
    )
    outage = b"CONTINGENCY A\n OPEN BRANCH FROM BUS 1 TO BUS 2 CKT 1\nEND\nEND\n"
    _ok(client.put(f"{api}/contingency-list", files={"file": ("tso.con", outage)}))
    _job(
        client,
        _ok(client.post(f"{api}/run", json={"k": 1, "invest": True, "margin": 0.25})),
    )

    def scenario(name):
        _ok(client.post(f"/api/projects/{base}/scenarios", json={"name": name}))

    def open_(name):
        _ok(client.get(f"/api/projects/{name}"))

    def check(tag, method):
        """Both copies, unchanged: the whole state of the study is the original's."""
        original, state = _assets(client, base), _state(client, base)
        case = _case(client)
        _save(client, base)
        assert (
            original["assets"]
            and original["stale"] is False
            and original["study_method"] == method
        )
        assert "grid_study_warning" not in _save(client, f"{tag} save as")
        open_(base)
        scenario(f"{tag} scenario")
        for copy in (f"{tag} save as", f"{tag} scenario"):
            assert _assets(client, copy) == original, copy
            assert _state(client, copy) == state, copy
            assert state["settings"]["margin"] == 0.25
            tuning = f"/api/campus-electrical/{copy}/island/gfm-settings"
            assert _ok(client.get(tuning))["state"] == "stale", copy
            # What was written for PSS/E and PowerFactory stays behind; the copy offers none and says so.
            for kind in ("psse", "powerfactory"):
                packs = _ok(client.get(f"/api/campus-electrical/{copy}/{kind}"))
                had = _ok(client.get(f"{api}/{kind}"))
                left = CC.BUNDLES_LEFT if had["bundles"] else had["skipped"]
                assert left and packs["bundles"] == [], copy
                assert (packs["skipped"], packs["error"]) == (left, had["error"]), copy
            # The kept report is current, and the case made again in the copy has the same cash flows.
            open_(copy)
            assert (
                _ok(client.get("/api/results/investment_case"))["report"]["stale"]
                is False
            ), copy
            assert _case(client) == case, copy

    # Converter settings recommended before the run's frequency check was made again: out of date, here and in
    # the copies (`check` compares them).
    run = project_storage_dir(base) / "campus_electrical" / "run"
    events, settings = run / ce.cs.FREQ_EVENTS_CSV, run / ce.cs.GFM_SETTINGS_JSON
    if not events.is_file():
        events.write_text("period,hour,event\n")
    settings.write_text('{"ledger": []}')
    now = time.time()
    os.utime(settings, (now - 100, now - 100))
    os.utime(events, (now - 50, now - 50))
    assert _ok(client.get(f"{api}/island/gfm-settings"))["state"] == "stale"

    check("least", "least_cost")

    # The network changed in the copy: the study reads out of date there, and still current in the original.
    open_("least save as")
    _solve_edit(client, "least save as")
    _save(client, "least save as")
    assert _assets(client, "least save as")["stale"] is True
    assert _assets(client, base)["stale"] is False

    # Save As with an edit the original was never saved with: out of date from the start.
    open_(base)
    _solve_edit(client, base)
    _save(client, "unsaved edit")
    assert _assets(client, "unsaved edit")["stale"] is True

    # The campus file changed in the scenario: out of date.
    d = project_storage_dir("least scenario") / "campus_electrical" / ce.CAMPUS_FILE
    d.write_text(d.read_text().replace("f_hz: 50", "f_hz: 60"))
    assert _assets(client, "least scenario")["stale"] is True

    # With a joint optimisation of its own, the copy counts that one.
    open_(base)
    engine = FakeEngine(
        iterations=2
    )  # a point of its own, one euro cheaper; the real MILP takes minutes
    engine.step.release()
    monkeypatch.setattr(ce, "_milp_engine", engine)
    _ok(client.post(f"{api}/milp", json={"k": 1, "invest": True, "margin": 0.25}))
    done = _until(
        lambda: _ok(client.get(api))["milp"]["status"],
        lambda s: s and s["state"] != "running",
    )
    assert done["state"] == "done", done
    check("joint", "milp")

    # A snapshot carries no grid study: an older version restored has another network than the study read, so the
    # study is out of date. One that is out of date in the original is so in its copies.
    open_(base)
    _ok(client.post(f"/api/projects/{base}/snapshots/{before['id']}/restore"))
    open_(base)
    assert _assets(client, base)["stale"] is True
    _save(client, "late save as")
    open_(base)
    scenario("late scenario")
    for copy in ("late save as", "late scenario"):
        assert _assets(client, copy)["stale"] is True, copy
