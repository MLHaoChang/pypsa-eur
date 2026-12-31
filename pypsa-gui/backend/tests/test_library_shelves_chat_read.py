"""Assistant read contract for the Library shelves."""
import pytest
from fastapi import HTTPException

from harness.catalogue_tools import library_shelves as spec
from services.chat_dispatchers import library_shelves as dispatch


def test_tool_is_registered_with_read_only_actions_and_routes():
    tool = spec.TOOLS[0]
    assert tool["name"] == "read_library_shelves"
    assert set(tool["input_schema"]["properties"]) == {"action", "shelf", "text", "entry", "offset"}
    assert set(spec.ROUTES[tool["name"]]) == {
        ("GET", "/api/library/shelves"),
        ("GET", "/api/library/shelves/search"),
        ("GET", "/api/library/shelves/fit/{project_id}"),
    }
    assert spec.ORDER == 2026123102


def test_list_and_search_use_user_org_and_fit_uses_open_project(monkeypatch):
    calls = []
    project = type("Project", (), {"id": "project-uuid"})()
    import services.chat_tools as chat_tools
    monkeypatch.setattr(chat_tools, "_route", lambda handler, *a, **kw: calls.append((handler.__name__, kw)) or {"total": 0, "entries": [], "fits": {}, "names": {}, "why": {}})
    import services.study_chain.chat_scope as chat_scope
    monkeypatch.setattr(chat_scope, "active_project", lambda: project)
    dispatch.read_library_shelves("list", shelf="equipment", offset=0)
    dispatch.read_library_shelves("search", text="steel", offset=0)
    dispatch.read_library_shelves("fit", entry="pack:sofc", offset=0)
    assert calls[0][1]["shelf"] == "equipment"
    assert calls[1][1]["q"] == "steel"
    assert calls[2][1]["project_id"] == "project-uuid"


def test_action_specific_arguments_are_rejected():
    for kwargs in ({"action": "list", "text": "x"}, {"action": "search", "shelf": "prices"},
                   {"action": "fit", "text": "x"}, {"action": "bogus"}):
        with pytest.raises(HTTPException) as caught:
            dispatch.read_library_shelves(**kwargs)
        assert caught.value.status_code == 422


def test_offset_rejects_bool_negative_and_non_integer():
    for offset in (True, -1, "2"):
        with pytest.raises(HTTPException) as caught:
            dispatch.read_library_shelves("list", offset=offset)
        assert caught.value.status_code == 422


def test_search_cap_and_page_envelope(monkeypatch):
    hits = [{"id": f"entry:{i}", "name": "x" * 20, "kind": "equipment", "shelf": "equipment",
             "size": None, "mark": "sourced", "source": None, "source_year": None} for i in range(55)]
    import services.chat_tools as chat_tools
    monkeypatch.setattr(chat_tools, "_route", lambda *a, **kw: {"hits": hits, "total": 55, "left_out": 5})
    result = dispatch.read_library_shelves("search", text="x", offset=0)
    assert result["total"] == 55 and result["returned"] <= 50
    assert result["left_out"] == 55 - result["returned"]
    assert result["next_offset"] == result["returned"] and result["use_more_words"] is True
    assert len(str(result)) < 4000


def test_fit_unknown_stays_unknown_and_entry_figure_zero_is_not_missing(monkeypatch):
    import services.chat_tools as chat_tools
    import services.study_chain.chat_scope as chat_scope
    monkeypatch.setattr(chat_scope, "active_project", lambda: type("P", (), {"id": "p"})())
    monkeypatch.setattr(chat_tools, "_route", lambda *a, **kw: {
        "fits": {"zero": None, "unknown": None}, "why": {"zero": "No data", "unknown": "Unknown voltage"},
        "names": {"zero": "Zero", "unknown": "Unknown"},
    })
    result = dispatch.read_library_shelves("fit", entry="zero")
    assert result["items"][0]["fit"] == "unknown"
    monkeypatch.setattr(chat_tools, "_route", lambda handler, *a, **kw: {"total": 1, "entries": [{
        "id": "zero", "name": "Zero", "kind": "tariff", "shelf": "prices", "mark": "sourced",
        "source": None, "source_year": None, "figures": [{"label": "rate", "value": 0, "unit": "EUR/MWh"}],
    }]})
    figures = dispatch.read_library_shelves("list", entry="zero")["figures"]
    assert figures[0]["value"] == 0 and figures[0]["mark"] == "sourced"
