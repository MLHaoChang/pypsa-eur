"""The before-and-after comparison of every energy-hub template (``smoke/template_numbers.py``, G0).

The first tests hold the comparison itself to account: what it must call different, and what it must
not hide. ``test_collect`` writes one template's figures. It is skipped unless
``smoke.template_numbers.COLLECT_ENV`` names the folder to write to; the tool sets it.
"""
from __future__ import annotations

import os
import pathlib
import subprocess
import sys
import time

import pytest

from smoke import template_numbers as TN

sys.path.insert(0, str(TN.BACKEND / "project_templates"))
import eh_templates as T  # noqa: E402

OUT = os.environ.get(TN.COLLECT_ENV)


# -- the comparison -----------------------------------------------------------------------------

def _write(folder, template="eh_x", **stages):
    return TN.write(folder, template, stages, {})


def _same(a, b):
    return TN.flatten(a) == TN.flatten(b)


@pytest.mark.parametrize("a, b", [
    (0.1 + 0.2, 0.3), (1.0, 1), (1, True), (1, "1"), (None, "None"), (0.0, -0.0), (float("inf"), float("-inf")),
    ({}, []), ({}, None), ({"a": []}, {"a": {}}), ([1, 2], [2, 1]), ({"a": 1}, {"a": 1, "b": None}),
])
def test_two_values_that_are_not_the_same_read_differently(a, b):
    assert not _same({"v": a}, {"v": b})


@pytest.mark.parametrize("a, b", [
    (float("nan"), float("nan")), ({"a": 1, "b": 2}, {"b": 2, "a": 1}), ((1, 2), [1, 2]),
    ("run 0f8fad5b-d9cb-469f-a165-70867728950e", "run 7c9e6679-7425-40de-944b-e07fc1f90ae7"),
])
def test_the_same_result_reads_the_same(a, b):
    assert _same({"v": a}, {"v": b})


def test_a_key_that_says_when_it_ran_is_left_out_and_only_that_key():
    assert TN.flatten({"run_at": "x", "eue": 1.5, "solve": {"elapsed_s": 3.0, "objective": 2.0}}) == {
        "eue": "1.5", "solve.objective": "2.0"}


def test_a_csv_is_read_cell_by_cell_and_a_binary_by_its_hash():
    a, b = (TN.file_values("t.csv", f"unit,p\nG1,{p}\n".encode()) for p in ("1.0", "1.5"))
    assert [k for k in a if a[k] != b[k]] == ["t.csv[1][1]"]
    assert a["t.csv#rows"] == "2"
    assert TN.file_values("a.raw", b"x") != TN.file_values("a.raw", b"y")
    assert TN.file_values("a.json", b'{"q": 1.0}') == {"a.json:q": "1.0"}
    assert TN.file_values("a.json", b"not json")["a.json"].startswith("sha256 ")


def test_two_equal_folders_are_the_same_and_every_stage_is_counted(tmp_path):
    for side in ("before", "after"):
        _write(tmp_path / side, solve={"a": "1.0", "b": "2.0"}, finance={"npv": "3.0"})
    text, same = TN.compare(tmp_path / "before", tmp_path / "after")
    assert same
    assert "| eh_x | finance | 1 | 0 |" in text and "| eh_x | solve | 2 | 0 |" in text


@pytest.mark.parametrize("after", [
    {"solve": {"a": "1.0000000000000002"}}, {"solve": {}}, {"solve": {"a": "1.0", "b": "1.0"}},
    {}, {"solve": {"a": "1.0"}, "finance": {"npv": "3.0"}},
])
def test_a_changed_a_missing_and_a_new_value_or_stage_are_differences(tmp_path, after):
    _write(tmp_path / "before", solve={"a": "1.0"})
    _write(tmp_path / "after", **after)
    text, same = TN.compare(tmp_path / "before", tmp_path / "after")
    assert not same and "eh_x: 1 different" in text


def test_a_template_only_one_side_has_and_two_empty_folders_are_not_the_same(tmp_path):
    before, after = tmp_path / "before", tmp_path / "after"
    before.mkdir(), after.mkdir()
    assert TN.compare(before, after)[1] is False
    _write(before, solve={"a": "1.0"})
    text, same = TN.compare(before, after)
    assert not same and f"no result in {after}" in text


def test_the_list_of_differences_says_how_many_it_leaves_out(tmp_path):
    _write(tmp_path / "before", solve={f"k{i}": "1" for i in range(5)})
    _write(tmp_path / "after", solve={f"k{i}": "2" for i in range(5)})
    text, _ = TN.compare(tmp_path / "before", tmp_path / "after", limit=2)
    assert "eh_x: 5 different" in text and "... and 3 more" in text and "k2" not in text


@pytest.mark.parametrize("value, code", [("1.0", 0), ("2.0", 1)])
def test_the_exit_code_says_whether_the_folders_are_the_same(tmp_path, value, code):
    _write(tmp_path / "a", solve={"x": "1.0"})
    _write(tmp_path / "b", solve={"x": value})
    done = subprocess.run([sys.executable, str(pathlib.Path(TN.__file__)), "compare", str(tmp_path / "a"),
                           str(tmp_path / "b")], capture_output=True, text=True)
    assert done.returncode == code, done.stderr


def test_a_failed_collection_never_leaves_an_earlier_result_behind(tmp_path, monkeypatch):
    _write(tmp_path, solve={"a": "1.0"})
    monkeypatch.setattr(TN, "_collect_one", lambda backend, out, tid: (tid, 1, 0.0, "boom"))
    assert TN.collect(TN.BACKEND, tmp_path, ["eh_x"], 1) is False
    assert not (tmp_path / "eh_x.json.gz").exists()


def test_every_shipped_template_is_covered():
    assert TN.templates() == sorted(T.BUILDERS)


def test_the_result_routes_are_found():
    """An empty list would compare nothing and read as "the same"."""
    results, campus = _get_paths("/api/results/"), _get_paths("/api/campus-electrical/{name}")
    assert {"/api/results/headline_kpis", "/api/results/adequacy"} <= set(results)
    assert {"/api/campus-electrical/{name}", "/api/campus-electrical/{name}/grid-readiness"} <= set(campus)


# -- the collection -----------------------------------------------------------------------------

#: The Monte-Carlo run of every template: fixed, so both sides draw the same outages.
MC = {"draws": 2000, "seed": 1}
STUDY = {"budget_solves": 12}
#: The data-centre screens that G4 and G5 make generic, run on every template: a refusal is a result too.
POSTS = {
    "dc-backup/assess [bess]": ("dc-backup/assess", {"mode": "bess"}),
    "dc-backup/assess [genset]": ("dc-backup/assess", {"mode": "genset"}),
    "dc-architecture/compare": ("dc-architecture/compare", {}),
}
WAIT_S = 3000


def _answer(r) -> dict:
    """A response as values: its status code beside its body, so a refusal is kept as written."""
    kind = r.headers.get("content-type", "")
    body = r.json() if "json" in kind and r.content else f"{len(r.content)} bytes of {kind}"
    return {"http": r.status_code, "body": body}


def _wait(client, url: str) -> dict:
    end = time.time() + WAIT_S
    while time.time() < end:
        r = client.get(url)
        if r.status_code == 200 and r.json().get("status") != "running":
            return _answer(r)
        time.sleep(0.2)
    raise AssertionError(f"{url} did not finish in {WAIT_S} s")


def _get_paths(prefix: str) -> list[str]:
    """Every plain JSON GET under ``prefix`` with no further path parameter, read from the app, so a new
    result route is covered without a change here."""
    import main
    paths = [p for p, ops in main.app.openapi()["paths"].items() if "get" in ops and p.startswith(prefix)]
    return sorted(p for p in paths if "{" not in p[len(prefix):] and not p.endswith((".xlsx", ".csv")))


def _run_files(run: pathlib.Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for f in sorted(p for p in run.rglob("*") if p.is_file()):
        out.update(TN.file_values(f.relative_to(run).as_posix(), f.read_bytes()))
    return out


@pytest.mark.live_solve
@pytest.mark.skipif(not OUT, reason="a tool, not a check: run smoke/template_numbers.py")
@pytest.mark.parametrize("tid", TN.templates(), ids=lambda t: f"{t}-end")
def test_collect(tid, client, _auth_db, session_ctx, tmp_path, monkeypatch, tmp_projects_dir):
    import uuid

    from db.models import Project
    from routers import projects as P
    from services import campus_electrical_service as ce
    from services import project_registry
    from tests._year_base import build_for_solve

    stages: dict[str, dict] = {}
    seconds: dict[str, float] = {}

    def stage(name, fn):
        t = time.time()
        stages[name] = fn()
        seconds[name] = round(time.time() - t, 1)
        print(f"{tid} {name}: {len(stages[name])} values in {seconds[name]} s", flush=True)

    src = tmp_path / tid
    src.mkdir()
    build_for_solve(T, tid).export_to_netcdf(str(src / "network.nc"))   # a year-base template: its first period
    T.write_sidecars(src, tid)
    monkeypatch.setattr(P, "_PROJECT_TEMPLATES_DIR", tmp_path)
    name = f"numbers_{tid}"
    r = client.post(f"/api/projects/from_template/{tid}", params={"name": name})
    assert r.status_code == 200, r.text

    def save():
        r = client.post(f"/api/projects/{name}", params={"force": True, "rebind": True})
        assert r.status_code == 200, r.text

    def solve():
        r = client.post("/api/simulation/run")
        assert r.status_code == 200, r.text
        status = _wait(client, "/api/simulation/status")
        assert status["body"]["condition"] == "optimal", status
        save()
        n = session_ctx(client).network
        tables = {}
        for c in n.components:
            if c.name == "SubNetwork":            # derived from the buses and lines; its cells are objects
                continue
            tables[c.name] = {"static": c.static.to_dict("index"),
                              "series": {a: df.to_dict("list") for a, df in c.dynamic.items() if len(df.columns)}}
        return TN.flatten({"objective": float(n.objective), "tables": tables})

    def results():
        return TN.flatten({p: _answer(client.get(p)) for p in _get_paths("/api/results/")})

    def posted(url, body):
        r = client.post(url, json=body)
        return _wait(client, url) if r.status_code == 200 else _answer(r)

    def row(fn):
        _engine, session_local = _auth_db
        with session_local() as db:
            return fn(db.get(Project, uuid.UUID(session_ctx(client).project_uuid)))

    def campus():
        url = f"/api/campus-electrical/{name}"
        out = {"draft": _answer(client.post(f"{url}/draft", json={"overwrite": True}))}
        if out["draft"]["http"] != 200:
            return TN.flatten(out)
        try:                                      # the queued job's own body, in this process
            row(lambda p: ce.run(p, {}))
            out["run"] = "done"
        except ce.HTTPException as exc:
            out["run"] = {"http": exc.status_code, "body": exc.detail}
        out["get"] = {p: _answer(client.get(p.replace("{name}", name)))
                      for p in _get_paths("/api/campus-electrical/{name}")}
        out["post"] = {k: _answer(client.post(f"{url}/{p}", json=b)) for k, (p, b) in POSTS.items()}
        run = row(lambda p: project_registry.project_dir(p) / ce.SUBDIR / "run")
        return TN.flatten(out) | (_run_files(run) if run.is_dir() else {})

    stage("solve", solve)
    stage("reliability", lambda: TN.flatten(posted("/api/results/mc", MC)))
    stage("campus", campus)
    stage("finance", lambda: TN.flatten({"run": posted("/api/results/investment_case", {}),
                                         "report": _answer(client.get("/api/results/investment_case/report"))}))
    stage("results", results)
    TN.write(pathlib.Path(OUT), tid, stages, seconds)
