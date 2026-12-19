"""DC chain 51: the PDF export refuses a report that holds code or a formula, naming the section."""

from __future__ import annotations

import json

from tests.test_chat_report_roundtrip_tools import project  # noqa: F401, F811


def test_the_pdf_export_refuses_a_seeded_report_naming_the_section(
    client, api_project, session_state, project_storage_dir, monkeypatch
):
    from services.reports import pdf, store
    from tests.test_report_roundtrip_routes import _fake_soffice, _report

    name = api_project("dc51-pdf")
    rid = _report(client, name, session_state)
    monkeypatch.setattr(pdf.shutil, "which", lambda cmd: "/usr/bin/soffice")
    run = _fake_soffice()
    monkeypatch.setattr(pdf.subprocess, "run", run)
    assert (
        client.post(
            f"/api/projects/{name}/reports/{rid}/export", json={"format": "pdf"}
        ).status_code
        == 200
    )
    path = store._version_file(store.report_dir(project_storage_dir(name), rid), 1)
    raw = json.loads(path.read_text())
    raw["sections"].append(
        {
            "section_id": "seeded",
            "heading": "Seeded chapter",
            "source": "code",
            "status": "ok",
            "blocks": [{"type": "paragraph", "md": "```\nrm -rf x\n```"}],
        }
    )
    path.write_text(json.dumps(raw))
    run.calls.clear()
    r = client.post(
        f"/api/projects/{name}/reports/{rid}/export",
        json={"format": "pdf", "filename": "again"},
    )
    assert r.status_code == 422, r.text[:300]
    d = r.json()["detail"]
    assert (
        d["error_kind"] == "report_not_deliverable_safe"
        and "Seeded chapter" in d["message"]
    )
    assert not run.calls
    assert (
        client.post(
            f"/api/projects/{name}/reports/{rid}/export", json={"format": "docx"}
        ).status_code
        == 200
    )


def test_the_chat_export_report_pdf_tool_answers_the_422(project, monkeypatch):  # noqa: F811
    import pytest
    from fastapi import HTTPException

    from services import chat_tools as T
    from services.reports import pdf, store
    from tests.test_chat_report_roundtrip_tools import _evidence_report

    rid = _evidence_report()
    monkeypatch.setattr(pdf.shutil, "which", lambda cmd: "/usr/bin/soffice")
    path = store._version_file(store.report_dir(project, rid), 1)
    raw = json.loads(path.read_text())
    raw["sections"].append(
        {
            "section_id": "seeded",
            "heading": "Seeded chapter",
            "source": "code",
            "status": "ok",
            "blocks": [{"type": "paragraph", "md": "x = y * z + 2"}],
        }
    )
    path.write_text(json.dumps(raw))
    with pytest.raises(HTTPException) as exc:
        T.export_report_pdf(rid)
    assert exc.value.status_code == 422
    assert exc.value.detail["error_kind"] == "report_not_deliverable_safe"
    assert "Seeded chapter" in exc.value.detail["message"]
