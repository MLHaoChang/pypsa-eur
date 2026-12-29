"""The before-and-after comparison of every energy-hub template (``smoke/template_numbers.py``, G0).

The first tests hold the comparison itself to account: what it must call different, and what it must
not hide. ``test_collect`` writes one template's figures. It is skipped unless
``smoke.template_numbers.COLLECT_ENV`` names the folder to write to; the tool sets it.
"""

from __future__ import annotations

import json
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


@pytest.mark.parametrize(
    "a, b",
    [
        (0.1 + 0.2, 0.3),
        (1.0, 1),
        (1, True),
        (1, "1"),
        (None, "None"),
        (0.0, -0.0),
        (float("inf"), float("-inf")),
        ({}, []),
        ({}, None),
        ({"a": []}, {"a": {}}),
        ([1, 2], [2, 1]),
        ({"a": 1}, {"a": 1, "b": None}),
    ],
)
def test_two_values_that_are_not_the_same_read_differently(a, b):
    assert not _same({"v": a}, {"v": b})


@pytest.mark.parametrize(
    "a, b",
    [
        (float("nan"), float("nan")),
        ({"a": 1, "b": 2}, {"b": 2, "a": 1}),
        ((1, 2), [1, 2]),
        (
            "run 0f8fad5b-d9cb-469f-a165-70867728950e",
            "run 7c9e6679-7425-40de-944b-e07fc1f90ae7",
        ),
    ],
)
def test_the_same_result_reads_the_same(a, b):
    assert _same({"v": a}, {"v": b})


def test_a_key_that_says_when_it_ran_is_left_out_and_only_that_key():
    assert TN.flatten(
        {"run_at": "x", "eue": 1.5, "solve": {"wall_time_s": 3.0, "duration_s": 2.0}}
    ) == {"eue": "1.5", "solve.duration_s": "2.0"}


def test_a_csv_is_read_cell_by_cell_and_a_binary_by_its_hash():
    a, b = (
        TN.file_values("t.csv", f"unit,p\nG1,{p}\n".encode()) for p in ("1.0", "1.5")
    )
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
    assert (
        "| eh_x | finance | 1 | 0 | 0 |" in text
        and "| eh_x | solve | 2 | 0 | 0 |" in text
    )


@pytest.mark.parametrize(
    "after",
    [
        {"solve": {"a": "1.0000000000000002"}},
        {"solve": {}},
        {"solve": {"a": "1.0", "b": "1.0"}},
        {},
        {"solve": {"a": "1.0"}, "finance": {"npv": "3.0"}},
    ],
)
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
    done = subprocess.run(
        [
            sys.executable,
            str(pathlib.Path(TN.__file__)),
            "compare",
            str(tmp_path / "a"),
            str(tmp_path / "b"),
        ],
        capture_output=True,
        text=True,
    )
    assert done.returncode == code, done.stderr


def test_a_failed_collection_never_leaves_an_earlier_result_behind(
    tmp_path, monkeypatch
):
    _write(tmp_path, solve={"a": "1.0"})
    monkeypatch.setattr(
        TN, "_collect_one", lambda backend, out, tid: (tid, 1, 0.0, "boom")
    )
    assert TN.collect(TN.BACKEND, tmp_path, ["eh_x"], 1) is False
    assert TN.read(tmp_path / "eh_x.json.gz")["stages"] == {
        "all": {"collection": "NOT COMPARED: exit code 1"}
    }


def test_what_both_sides_could_not_produce_is_not_the_same(tmp_path):
    failed = TN.flatten({"x": TN.NotCompared("HTTP 500"), "y": 1.0})
    for side in ("before", "after"):
        TN.write(
            tmp_path / side,
            "eh_x",
            {"finance": failed},
            {},
            {"a[0].run_at[1]": "1"},
            ["the searches"],
        )
    text, same = TN.compare(tmp_path / "before", tmp_path / "after")
    assert not same
    assert "| eh_x | finance | 1 | 0 | 1 |" in text and "| all | | 1 | 0 | 1 |" in text
    assert (
        "eh_x: 1 not compared\n  finance  x: NOT COMPARED: HTTP 500 -> NOT COMPARED: HTTP 500"
        in text
    )
    assert "Left out: 1 values\n  run_at: 1, the time of day it ran" in text
    assert "Not covered:\n  the searches: eh_x" in text


def test_a_refusal_is_a_result_and_an_error_is_not():
    class Answer:
        headers = {"content-type": "application/json"}
        content = b"{}"

        def __init__(self, code):
            self.status_code = code

        def json(self):
            return {"detail": "why"}

    assert TN.flatten(_answer(Answer(422))) == {"body.detail": '"why"', "http": "422"}
    assert list(TN.flatten({"x": _answer(Answer(503))}).values()) == [
        'NOT COMPARED: HTTP 503 {"detail": "why"}'
    ]


def test_what_is_left_out_is_kept_aside():
    aside = {}
    assert TN.flatten({"a": [{"run_id": "r", "v": 1}]}, "", aside) == {"a[0].v": "1"}
    assert aside == {"a[0].run_id": '"r"'}
    assert TN.file_values("t.json", b'{"run_at": 3, "v": 2}', aside) == {
        "t.json:v": "2"
    }
    assert aside["t.json:run_at"] == "3" and all(TN.VOLATILE_KEYS.values())


def test_an_empty_list_and_an_empty_mapping_are_values():
    assert TN.flatten({"a": {}, "b": []}) == {"a": "{}", "b": "[]"}


def test_a_later_template_that_is_the_same_hides_no_earlier_difference(tmp_path):
    for side, x in (("before", "1.0"), ("after", "2.0")):
        _write(tmp_path / side, "eh_a", solve={"x": x})
        _write(tmp_path / side, "eh_b", solve={"x": "1.0"})
    text, same = TN.compare(tmp_path / "before", tmp_path / "after", limit=1)
    assert not same and "more" not in text


@pytest.mark.parametrize(
    "code, writes, ok", [(0, True, True), (1, True, False), (0, False, False)]
)
def test_a_collection_is_ok_only_when_it_ended_well_and_wrote_its_file(
    tmp_path, monkeypatch, capsys, code, writes, ok
):
    def run(*args, **kwargs):
        if writes:
            _write(tmp_path, solve={"a": "1.0"})
        return subprocess.CompletedProcess(args, code, "", "")

    monkeypatch.setattr(TN.subprocess, "run", run)
    assert TN.collect(TN.BACKEND, tmp_path, ["eh_x"], 1) is ok
    assert ("eh_x: ok" in capsys.readouterr().out) is ok


@pytest.mark.parametrize(
    "values, collected, code",
    [(("1.0", "1.0"), True, 0), (("1.0", "2.0"), True, 1), (("1.0", "1.0"), False, 1)],
)
def test_against_is_the_same_only_when_both_sides_ran_and_agree(
    tmp_path, monkeypatch, values, collected, code
):
    asked = []

    def collect(backend, out, tids, jobs):
        asked.append((out.name, tids, jobs))
        _write(
            out,
            solve={"x": dict(zip(("before", "after"), values, strict=True))[out.name]},
        )
        return collected or out.name == "after"

    monkeypatch.setattr(TN.subprocess, "run", lambda *a, **kw: None)
    monkeypatch.setattr(TN.shutil, "copy2", lambda *a: None)
    monkeypatch.setattr(TN, "templates", lambda backend=None: ["all"])
    monkeypatch.setattr(TN, "collect", collect)
    assert (
        TN.main(["against", "some-ref", "--out", str(tmp_path), "--jobs", "2"]) == code
    )
    assert asked == [("before", ["all"], 2), ("after", ["all"], 2)]
    TN.main(["against", "some-ref", "--out", str(tmp_path), "--templates", "eh_x"])
    assert [a[1] for a in asked[2:]] == [["eh_x"], ["eh_x"]]
    asked.clear()
    assert TN.main(["collect", "--out", str(tmp_path / "after")]) == 0
    assert (
        TN.main(["collect", "--out", str(tmp_path / "after"), "--templates", "eh_x"])
        == 0
    )
    assert asked == [("after", ["all"], 3), ("after", ["eh_x"], 3)]


def test_a_route_that_gives_no_figure_is_listed_as_not_covered(tmp_path):
    answers = {
        "empty": {"http": 204, "body": "0 bytes of "},
        "refused": {"http": 422, "body": {"limit": 3}},
        "words": {"http": 200, "body": {"status": "not_established", "ok": True}},
        "nested": {"http": 200, "body": {"rows": [{"name": "a", "mw": 0.0}]}},
        "crash": TN.NotCompared("boom"),
    }
    bare = TN.without_figure(answers)
    assert bare == ["empty", "refused", "words"]
    for side in ("before", "after"):
        TN.write(
            tmp_path / side, "eh_x", {"results": {"a": "1.0"}}, {}, not_covered=bare
        )
    text, same = TN.compare(tmp_path / "before", tmp_path / "after")
    assert same and "Not covered:\n  empty: eh_x\n" in text


def test_every_shipped_template_is_covered():
    assert TN.templates() == sorted(T.BUILDERS)


def test_the_result_routes_are_found():
    """An empty list would compare nothing and read as "the same"."""
    results, campus = (
        _get_paths("/api/results/"),
        _get_paths("/api/campus-electrical/{name}"),
    )
    assert {"/api/results/headline_kpis", "/api/results/adequacy"} <= set(results)
    assert {
        "/api/campus-electrical/{name}",
        "/api/campus-electrical/{name}/grid-readiness",
    } <= set(campus)


# -- the collection -----------------------------------------------------------------------------

#: The Monte-Carlo run of every template: fixed, so both sides draw the same outages.
MC = {"draws": 2000, "seed": 1}
#: 2,000 draws are the engine's cap, and a small change of an outage rate may move no hour that matters in them:
#: 0.1 % on the time between failures left every figure of one seed as it was. The last one is ``MC``'s, for the
#: result routes.
SEEDS = range(10, 0, -1)
#: The load a data centre is created with, as a user's own does: without it the project has no backup setting, and
#: the screens in ``POSTS`` refuse it. The other templates take no such body.
DC_LOAD = {"backup": {"mode": "hybrid"}}
#: The data-centre screens that G4 and G5 make generic, run on every template: a refusal is a result too.
POSTS = {
    "dc-backup/assess [bess]": ("dc-backup/assess", {"mode": "bess"}),
    "dc-backup/assess [hybrid]": ("dc-backup/assess", {"mode": "hybrid"}),
    "dc-backup/assess [genset]": ("dc-backup/assess", {"mode": "genset"}),
    "dc-architecture/compare": ("dc-architecture/compare", {}),
}
#: The searches that solve again and again, on one small template each that they do not refuse.
SEARCHES = {
    "margin_loop": ("eh_datacenter", {"target_lole_h": 1.0, **MC}),
    "coupling_loop": ("eh_microgrid", {"target_lole_h": 1.0, **MC}),
    "frontier": ("eh_microgrid", {"targets_permyriad": [10.0, 100.0]}),
}
WAIT_S = 3600


def _answer(r) -> dict | TN.NotCompared:
    """A response as values: its status code beside its body, so a refusal is kept as written. An answer in
    the 500s is no result."""
    kind = r.headers.get("content-type", "")
    body = (
        r.json()
        if "json" in kind and r.content
        else f"{len(r.content)} bytes of {kind}"
    )
    if r.status_code >= 500:
        return TN.NotCompared(f"HTTP {r.status_code} {json.dumps(body)}")
    return {"http": r.status_code, "body": body}


def _ask(client, method: str, url: str, **kw) -> dict | TN.NotCompared:
    """``_answer``, or the crash behind it: the test client raises what a server would answer with 500."""
    try:
        return _answer(client.request(method, url, **kw))
    except Exception as exc:  # noqa: BLE001
        return TN.NotCompared(repr(exc))


def _wait(client, url: str) -> dict | TN.NotCompared:
    """The result of a job once it has ended. A job that ended in an error, or not in time, is no result."""
    end = time.time() + WAIT_S
    while time.time() < end:
        r = client.get(url)
        if r.status_code == 200 and (status := r.json().get("status")) != "running":
            return (
                TN.NotCompared(f"ended as {r.text}")
                if status in ("error", "failed", "aborted")
                else _answer(r)
            )
        time.sleep(0.2)
    return TN.NotCompared(f"{url} did not finish in {WAIT_S} s")


def _get_paths(prefix: str, with_period: bool = False) -> list[str]:
    """Every plain JSON GET under ``prefix`` with no further path parameter, read from the app, so a new
    result route is covered without a change here; ``with_period``: only those that take a period."""
    import main

    paths = [
        p
        for p, ops in main.app.openapi()["paths"].items()
        if "get" in ops
        and p.startswith(prefix)
        and (
            not with_period
            or any(x["name"] == "period" for x in ops["get"].get("parameters", []))
        )
    ]
    return sorted(
        p
        for p in paths
        if "{" not in p[len(prefix) :] and not p.endswith((".xlsx", ".csv"))
    )


def _run_files(run: pathlib.Path, left_out: dict) -> dict[str, str]:
    out: dict[str, str] = {}
    for f in sorted(p for p in run.rglob("*") if p.is_file()):
        out.update(
            TN.file_values(f.relative_to(run).as_posix(), f.read_bytes(), left_out)
        )
    return out


@pytest.mark.live_solve
@pytest.mark.skipif(
    not OUT, reason="a tool, not a check: run smoke/template_numbers.py"
)
@pytest.mark.parametrize("tid", TN.templates(), ids=lambda t: f"{t}-end")
def test_collect(
    tid, client, _auth_db, session_ctx, tmp_path, monkeypatch, tmp_projects_dir
):
    import uuid

    from db.models import Project
    from models.energy_hub import EH_PIPELINE_STAGES, MAX_EH_BUDGET_SOLVES
    from routers import projects as P
    from services import campus_electrical_service as ce
    from services import project_registry

    stages: dict[str, dict] = {}
    seconds: dict[str, float] = {}
    left_out: dict[str, str] = {}
    not_covered = ["the Guided study"]

    def values(x) -> dict:
        return TN.flatten(x, "", left_out)

    def answers(x) -> dict:
        not_covered.extend(f"no figure from {k}" for k in TN.without_figure(x))
        return values(x)

    def stage(name, fn):
        t = time.time()
        try:
            stages[name] = fn()
        except Exception as exc:  # noqa: BLE001 -- written down, and the later stages still run
            stages[name] = values({"stage": TN.NotCompared(repr(exc))})
        seconds[name] = round(time.time() - t, 1)
        print(
            f"{tid} {name}: {len(stages[name])} values in {seconds[name]} s", flush=True
        )

    src = tmp_path / tid
    src.mkdir()
    network = T.BUILDERS[tid]()
    network.export_to_netcdf(str(src / "network.nc"))
    T.write_sidecars(src, tid)
    name = f"numbers_{tid}"
    create = f"/api/projects/from_template/{tid}"
    if tid.startswith("eh_datacenter"):  # built by the route itself, from its body
        r = client.post(create, params={"name": name}, json={"dc_load": DC_LOAD})
    else:
        # Only here: the routes below read the shipped folder.
        with monkeypatch.context() as only_here:
            only_here.setattr(P, "_PROJECT_TEMPLATES_DIR", tmp_path)
            r = client.post(create, params={"name": name})
    assert r.status_code == 200, r.text

    def save():
        r = client.post(f"/api/projects/{name}", params={"force": True, "rebind": True})
        assert r.status_code == 200, r.text

    def solve():
        r = client.post("/api/simulation/run")
        assert r.status_code == 200, r.text
        status = _wait(client, "/api/simulation/status")
        assert not isinstance(status, TN.NotCompared), status.why
        assert status["body"]["condition"] == "optimal", status
        save()
        n = session_ctx(client).network
        tables = {}
        for c in n.components:
            if (
                c.name == "SubNetwork"
            ):  # derived from the buses and lines; its cells are objects
                continue
            tables[c.name] = {
                "static": c.static.to_dict("index"),
                "series": {
                    a: df.to_dict("list")
                    for a, df in c.dynamic.items()
                    if len(df.columns)
                },
            }
        return values({"objective": float(n.objective), "tables": tables})

    def results():
        marker = json.loads((src / "eh_template.json").read_text())
        asked = {
            "/api/results/eh_readiness": {
                "archetype": marker.get("recommended_archetype") or "strong_grid"
            },
        }
        out = {
            p: _ask(client, "GET", p, params=asked.get(p))
            for p in _get_paths("/api/results/")
        }
        for p in _get_paths("/api/results/", with_period=True):
            out |= {
                f"{p}?period={y}": _ask(client, "GET", p, params={"period": int(y)})
                for y in network.investment_periods
            }
        return answers(out)

    def posted(url, body):
        try:
            r = client.post(url, json=body)
        except Exception as exc:  # noqa: BLE001
            return TN.NotCompared(repr(exc))
        return _wait(client, url) if r.status_code in (200, 202) else _answer(r)

    def row(fn):
        _engine, session_local = _auth_db
        with session_local() as db:
            return fn(db.get(Project, uuid.UUID(session_ctx(client).project_uuid)))

    def campus():
        url = f"/api/campus-electrical/{name}"
        out = {"draft": _ask(client, "POST", f"{url}/draft", json={"overwrite": True})}
        if isinstance(out["draft"], TN.NotCompared) or out["draft"]["http"] != 200:
            return values(out)
        try:  # the queued job's own body, in this process
            row(lambda p: ce.run(p, {}))
            out["run"] = "done"
        except ce.HTTPException as exc:
            refused = {"http": exc.status_code, "body": exc.detail}
            out["run"] = TN.NotCompared(refused) if exc.status_code >= 500 else refused
        except Exception as exc:  # noqa: BLE001
            out["run"] = TN.NotCompared(repr(exc))
        out["get"] = {
            p: _ask(client, "GET", p.replace("{name}", name))
            for p in _get_paths("/api/campus-electrical/{name}")
        }
        out["post"] = {
            k: _ask(client, "POST", f"{url}/{p}", json=b) for k, (p, b) in POSTS.items()
        }
        run = row(lambda p: project_registry.project_dir(p) / ce.SUBDIR / "run")
        for asked in (out["get"], out["post"]):
            answers(asked)  # for the list of what gave no figure; the values follow
        return values(out) | (_run_files(run, left_out) if run.is_dir() else {})

    stage("solve", solve)
    stage(
        "reliability",
        lambda: answers(
            {f"seed {s}": posted("/api/results/mc", MC | {"seed": s}) for s in SEEDS}
        ),
    )
    stage(
        "contingencies",
        lambda: answers({"fmea_sweep": posted("/api/results/fmea_sweep", {})}),
    )
    marker = json.loads((src / "eh_template.json").read_text())
    study = {
        "archetype": marker["recommended_archetype"],
        "stages": list(EH_PIPELINE_STAGES),  # by default it leaves half of them out
        "budget_solves": MAX_EH_BUDGET_SOLVES,
        "pack_overrides": marker["pack_overrides"],
        "dtc_attribution": marker["dtc_attribution"],
        "mc": MC,
    }
    stage(
        "hub study",
        lambda: answers({"eh_study": posted("/api/results/eh_study", study)}),
    )
    stage("campus", campus)
    stage(
        "finance",
        lambda: answers(
            {
                "run": posted("/api/results/investment_case", {}),
                "report": _ask(client, "GET", "/api/results/investment_case/report"),
            }
        ),
    )
    stage("results", results)
    for search, (
        where,
        body,
    ) in SEARCHES.items():  # last: a search may leave its answer in the settings
        if tid == where:
            stage(
                search,
                lambda s=search, b=body: answers({s: posted(f"/api/results/{s}", b)}),
            )
    TN.write(pathlib.Path(OUT), tid, stages, seconds, left_out, not_covered)
