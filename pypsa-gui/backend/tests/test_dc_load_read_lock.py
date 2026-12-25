# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""GET dc-load builds the templates before it takes the project's lock, so the
reads the app sends beside it are not refused as ``network_busy``."""

from concurrent.futures import ThreadPoolExecutor

from routers import campus_electrical
from services import study_chain
from tests.test_dc_load_update import _make


def test_the_templates_are_built_without_the_project_lock(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "read_lock")
    ctx = session_ctx(client)
    real, seen = campus_electrical._eh_templates, []

    def templates():
        with ThreadPoolExecutor(1) as other:
            seen.append(other.submit(study_chain._quiet, ctx).result())
        return real()

    monkeypatch.setattr(campus_electrical, "_eh_templates", templates)
    r = client.get(f"/api/campus-electrical/{name}/dc-load")
    assert r.status_code == 200, r.text
    assert seen == [ctx.write_epoch.value]  # None while anyone holds the lock


def test_the_inputs_are_still_read_under_the_project_lock(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    from services import dc_load_inputs

    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "read_lock_held")
    ctx = session_ctx(client)
    real, seen = dc_load_inputs.read_inputs, []

    def read_inputs(*args, **kwargs):
        with ThreadPoolExecutor(1) as other:
            seen.append(other.submit(study_chain._quiet, ctx).result())
        return real(*args, **kwargs)

    monkeypatch.setattr(dc_load_inputs, "read_inputs", read_inputs)
    r = client.get(f"/api/campus-electrical/{name}/dc-load")
    assert r.status_code == 200, r.text
    assert seen == [None]
