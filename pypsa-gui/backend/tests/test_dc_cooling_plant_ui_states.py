"""DC 13 S2b (UX 45): what the cooling plant's results block can tell after a plant-only edit.

A plant change on PUT .../dc-load rewrites the cooling series and clears the solve
(`clear_dispatch`), so the read route goes back to no run state and the flow reads the
optimisation as not run, not stale: the project's stale flag does not flip, and the block shows
the not-run line rather than "Out of date". Follow-up 13c adds a marker for this case.
"""

from __future__ import annotations

from tests.test_dc_cooling_plant import SINGLE, STORED
from tests.test_dc_load_update import _make


def _get(client, name):
    return client.get(f"/api/campus-electrical/{name}/dc-cooling-plant")


def test_a_plant_only_edit_clears_the_solve_and_reads_not_run(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    from services.flow_service import _run_states
    from services.pypsa_service import PyPSAService
    from services.workflow_tools import _record_solve_inputs

    name = _make(
        client, tmp_path, monkeypatch, SINGLE, "dc13ui_edit", {"cooling": STORED}
    )
    ctx = session_ctx(client)
    status, _ = ctx.network.optimize(solver_name="highs", log_to_console=False)
    assert status == "ok"
    # As the app does: the fingerprint reads the project's island settings.
    with PyPSAService.solving_context(ctx):
        _record_solve_inputs(ctx.network, ctx.solver_state["solver_config"])
    assert _get(client, name).json()["run_state"] == "fresh"

    r = client.put(
        f"/api/campus-electrical/{name}/dc-load",
        json={"cooling": {**STORED, "storage_mwh_th": 40}},
    )
    assert r.status_code == 200, r.text
    assert r.json()["series_changed"] is True

    body = _get(client, name).json()
    assert body["run_state"] is None
    assert body["basis"] == "unsolved (storage not dispatched)"
    assert _run_states(solving=False)["optimisation"] == "not_run"


#: Spec fields the catalogue does not show (none today): a new spec field must get a row or a place here.
NOT_SHOWN: tuple[str, ...] = ()


def test_the_dc_cooling_rows_are_the_cooling_plant_spec():
    """GK A S2b-1: the catalogue rows the UI reads (labels, assumed defaults, the type's options)
    stay in step with `CoolingPlantSpec`, so the UI's "assumed" default cannot drift from the engine's."""
    import typing

    from models.flex_archetypes import CoolingPlantSpec
    from services.asset_schema import settings as S

    rows = {s.spec.key: s for s in S.SETTINGS if s.scope == "dc_cooling"}
    fields = CoolingPlantSpec.model_fields
    assert set(rows) <= set(fields), sorted(set(rows) - set(fields))
    assert set(rows) | set(NOT_SHOWN) == set(fields), sorted(
        set(fields) - set(rows) - set(NOT_SHOWN)
    )
    assert not set(rows) & set(NOT_SHOWN)
    for key, row in rows.items():
        assert row.default == fields[key].default, (
            key,
            row.default,
            fields[key].default,
        )
    allowed = typing.get_args(fields["type"].annotation)
    assert rows["type"].spec.options == allowed
    assert len(rows["type"].spec.options_plain) == len(allowed)
