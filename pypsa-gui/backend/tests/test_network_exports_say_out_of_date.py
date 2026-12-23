"""A network file exported after an edit says that its results are the earlier run's
(microgrid walkthrough issue 14)."""

from __future__ import annotations

import dataclasses
import io
import json
import pathlib
import zipfile

import openpyxl
import pypsa
import pytest

from routers.io import OUT_OF_DATE_KEY, OUT_OF_DATE_TEXT, RULES_OUT_OF_DATE_TEXT
from tests.test_pg13_edit_keeps_run import _solved_site
from tests.test_project_flow import site  # noqa: F401


def _edit(client, cost):
    r = client.patch(
        "/api/network/_bulk",
        json={
            "component_class": "Generator",
            "names": ["g"],
            "updates": {"marginal_cost": cost},
        },
    )
    assert r.status_code == 200, r.text


FORMATS = ("csv", "excel", "netcdf")


def _said(client, tmp_path, fmt) -> str | None:
    """The sentence one format's file holds, None without one."""
    r = client.get(f"/api/io/export/{fmt}")
    assert r.status_code == 200
    if fmt == "csv":
        meta = json.loads(zipfile.ZipFile(io.BytesIO(r.content)).read("meta.json"))
    elif fmt == "excel":
        sheet = openpyxl.load_workbook(io.BytesIO(r.content))["meta"]
        meta = dict(row[:2] for row in sheet.iter_rows(values_only=True))
    else:
        path = tmp_path / "network.nc"
        path.write_bytes(r.content)
        meta = pypsa.Network(path).meta
    return meta.get(OUT_OF_DATE_KEY)


def test_a_corrected_solve_rule_is_not_called_a_changed_input(
    client,
    site,  # noqa: F811
    session_ctx,
    tmp_path,
    monkeypatch,
):
    from services.results.headline_kpis import RULES_CHANGED
    from services.solver import solve_rules

    _solved_site(client, site, "exports_solve_rule")
    cost = float(session_ctx(client).network.generators.at["g", "marginal_cost"])
    monkeypatch.setitem(solve_rules.RULES, "a rule", (1, lambda n, cfg: True))
    assert _said(client, tmp_path, "csv") == RULES_OUT_OF_DATE_TEXT
    assert (
        RULES_CHANGED[1].split(".")[0][1:] in RULES_OUT_OF_DATE_TEXT
    )  # the page's words
    _edit(client, cost + 900.0)  # with an edit too, the inputs did change
    assert _said(client, tmp_path, "csv") == OUT_OF_DATE_TEXT


def _settings(client, **change):
    held = client.get("/api/simulation/solver_config").json()
    r = client.put("/api/simulation/solver_config", json={**held, **change})
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("fmt", FORMATS)
def test_a_file_says_it_while_the_run_is_out_of_date(
    client,
    site,  # noqa: F811
    session_ctx,
    tmp_path,
    fmt,
):
    _solved_site(client, site, f"exports_out_of_date_{fmt}")
    cost = float(session_ctx(client).network.generators.at["g", "marginal_cost"])
    assert _said(client, tmp_path, fmt) is None
    _edit(client, cost + 900.0)
    assert _said(client, tmp_path, fmt) == OUT_OF_DATE_TEXT
    # The project's own network never holds the sentence.
    assert OUT_OF_DATE_KEY not in session_ctx(client).network.meta
    _edit(client, cost)  # undone: the results match the inputs again
    assert _said(client, tmp_path, fmt) is None


@pytest.mark.parametrize("fmt", FORMATS)
def test_a_changed_setting_counts_as_an_asset_edit_does(
    client,
    site,  # noqa: F811
    session_ctx,
    tmp_path,
    fmt,
):
    _solved_site(client, site, f"exports_setting_{fmt}")
    state = session_ctx(client).solver_state
    solved_with = state["solver_config"]
    _settings(client, voll=solved_with.voll + 1000.0)
    assert _said(client, tmp_path, fmt) == OUT_OF_DATE_TEXT
    state["solver_config"] = solved_with
    assert _said(client, tmp_path, fmt) is None


@pytest.mark.parametrize("fmt", FORMATS)
def test_an_edit_counts_where_the_solve_recorded_nothing(
    client,
    site,  # noqa: F811
    session_ctx,
    tmp_path,
    fmt,
):
    """Without a recorded fingerprint nothing can be compared, but an edit made here is known."""
    from services.provenance_graph import runs

    _solved_site(client, site, f"exports_no_record_{fmt}")
    n = session_ctx(client).network
    for key in (runs._SOLVED, runs._SOLVED_EXACT):
        n.meta.pop(key, None)
    assert _said(client, tmp_path, fmt) is None
    _edit(client, float(n.generators.at["g", "marginal_cost"]) + 900.0)
    assert _said(client, tmp_path, fmt) == OUT_OF_DATE_TEXT


def test_a_file_that_came_with_the_sentence_loses_it_once_it_is_not_true(
    client,
    site,  # noqa: F811
    session_ctx,
    tmp_path,
):
    _solved_site(client, site, "exports_came_with_it")
    session_ctx(client).network.meta[OUT_OF_DATE_KEY] = OUT_OF_DATE_TEXT
    assert _said(client, tmp_path, "netcdf") is None


def test_a_run_from_before_the_island_record_gives_that_reason_everywhere(
    client,
    site,  # noqa: F811
    session_ctx,
    tmp_path,
):
    """Such a run is not shown as current, and no page says that the user changed something."""
    from services import workflow_tools
    from services.provenance_graph import runs
    from tests.test_pg13_edit_keeps_run import _flow

    project = _solved_site(client, site, "exports_old_island_run")
    ctx = session_ctx(client)
    ctx.solver_state["solver_config"] = dataclasses.replace(
        ctx.solver_state["solver_config"], island_constraints=True
    )
    old = workflow_tools._walk_digests(ctx, (False, True), island=False)
    ctx.network.meta[runs._SOLVED] = old[False]
    ctx.network.meta[runs._SOLVED_EXACT] = old[True]

    (results,) = [
        s for s in _flow(client, project)["sections"] if s["section"] == "results"
    ]
    assert results["freshness_by_kind"]["optimisation"] == "uncompared"
    assert results["unchecked_reason"] == runs.ISLAND_UNRECORDED
    refused = client.get("/api/results/workbook.xlsx")
    assert refused.status_code == 409, refused.text
    assert refused.json()["detail"]["message"].startswith(
        f"Out of date: {runs.ISLAND_UNRECORDED}. Run again"
    )
    assert (
        _said(client, tmp_path, "netcdf") == f"Out of date: {runs.ISLAND_UNRECORDED}."
    )


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("island_config.json", '{"requirements": {"genset_redundancy_n": 2}}'),
        (
            "island_cuts.json",
            '{"cuts": [{"period": 2027, "hour": 5, "kind": "headroom_up", "required": 0.02}], "trials": []}',
        ),
        ("campus_electrical/campus_input.yaml", "campus: {f_hz: 60.0}"),
    ],
)
def test_page_and_file_see_an_edit_of_each_island_input(
    client,
    site,  # noqa: F811
    session_ctx,
    tmp_path,
    name,
    text,
):
    """The page polls a cached fingerprint, so each file the island rows read must move its key."""
    from services import workflow_tools
    from services.provenance_graph import runs
    from tests.test_pg13_edit_keeps_run import _flow

    project = _solved_site(client, site, "exports_island_edit")
    ctx = session_ctx(client)
    ctx.solver_state["solver_config"] = dataclasses.replace(
        ctx.solver_state["solver_config"], island_constraints=True
    )
    solved = workflow_tools._walk_digests(ctx, (False, True))
    ctx.network.meta[runs._SOLVED] = solved[False]
    ctx.network.meta[runs._SOLVED_EXACT] = solved[True]

    def seen():
        results = next(
            s for s in _flow(client, project)["sections"] if s["section"] == "results"
        )
        return results["freshness_by_kind"]["optimisation"], _said(
            client, tmp_path, "netcdf"
        )

    assert seen() == ("fresh", None)
    path = pathlib.Path(ctx.storage_dir) / name
    path.parent.mkdir(exist_ok=True)
    path.write_text(text)
    assert seen() == ("stale", OUT_OF_DATE_TEXT)
