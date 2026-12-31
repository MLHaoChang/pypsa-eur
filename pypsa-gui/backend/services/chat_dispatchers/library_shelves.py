"""Read-only assistant access to the Library shelves."""
from __future__ import annotations

import json

from fastapi import HTTPException

_PAGE = 50
_TEXT_LIMIT = 100
_SOURCE_LIMIT = 120


def _invalid(message="action-specific arguments or values are invalid"):
    raise HTTPException(422, detail={"error_kind": "invalid_tool_args", "message": message})


def _clean_text(value, limit=_TEXT_LIMIT):
    if not isinstance(value, str):
        return ""
    value = value[:limit]
    # Keep ASCII JSON representation below _paginate's one-row escape hatch.
    while len(json.dumps(value, ensure_ascii=True)) > 420:
        value = value[:-1]
    return value


def _row(entry):
    source = entry.get("source")
    source_cut = isinstance(source, str) and (len(source) > _SOURCE_LIMIT or len(json.dumps(source[:_SOURCE_LIMIT], ensure_ascii=True)) > 500)
    return {
        "id": _clean_text(entry.get("id")),
        "name": _clean_text(entry.get("name")),
        "kind": _clean_text(entry.get("kind")),
        "shelf": entry.get("shelf"),
        "size": entry.get("size"),
        "mark": entry.get("mark"),
        "source": _clean_text(source, _SOURCE_LIMIT) if source else None,
        "source_year": entry.get("source_year"),
        "figure_count": len(entry.get("figures", ())),
        **({"source_truncated": True} if source_cut else {}),
    }


def _figure(value):
    mark = "missing" if value.get("value") is None else "assumed" if value.get("assumed") else "yours" if value.get("mark") == "yours" else "sourced"
    figure_value = value.get("value")
    if isinstance(figure_value, str):
        figure_value = _clean_text(figure_value)
    elif not isinstance(figure_value, (int, float)) or isinstance(figure_value, bool):
        figure_value = None
    return {
        "label": _clean_text(value.get("label")), "value": figure_value,
        "unit": _clean_text(value.get("unit")), "money_year": value.get("money_year"),
        "range": [value.get("low"), value.get("high")] if value.get("low") is not None or value.get("high") is not None else None,
        "source": _clean_text(value.get("source"), _SOURCE_LIMIT) if value.get("source") else ("no source given" if value.get("value") is not None else None),
        "mark": mark,
    }


def _envelope(rows, offset, total, *, cap=None):
    from services.chat_tools import _paginate
    if cap is not None:
        rows = rows[:max(0, cap - offset)]
    page = _paginate(rows, 0, len(rows) or 1)
    items = page["items"]
    returned = len(items)
    result = {"items": items, "total": total, "returned": returned, "left_out": max(0, total - offset - returned)}
    if offset + returned < total and returned:
        result["next_offset"] = offset + returned
    return result


def read_library_shelves(action: str, shelf: str | None = None, text: str | None = None,
                         entry: str | None = None, offset: int = 0) -> dict:
    from routers.library_shelves import fit_shelves as _fit, read_shelves as _list, search_shelves as _search
    from services.chat_tools import _route, _paginate

    if (not isinstance(action, str) or action not in ("list", "search", "fit")
            or isinstance(offset, bool) or not isinstance(offset, int) or offset < 0
            or (shelf is not None and shelf not in ("equipment", "prices", "series", "rules"))
            or (text is not None and (not isinstance(text, str) or len(text) > 200))
            or (entry is not None and (not isinstance(entry, str) or len(entry) > 200))):
        _invalid("action, shelf, text, entry or offset is invalid")
    if (action == "list" and text is not None) or (action == "search" and (shelf is not None or entry is not None)) or (action == "fit" and (shelf is not None or text is not None)):
        _invalid("an argument does not belong to this action")
    if action == "search" and (not text or not text.strip()):
        _invalid("search text must not be empty")
    if action == "list" and entry is None:
        page_no = offset // _PAGE
        response = _route(_list, page=page_no + 1, shelf=shelf)
        total = response["total"]
        if offset > total: _invalid("offset is past the end")
        rows = [_row(x) for x in response["entries"]][offset % _PAGE:]
        return _envelope(rows, offset, total)
    if action == "search":
        response = _route(_search, q=text.strip())
        hits = response.get("hits", [])
        total = response.get("total", len(hits))
        if offset > min(total, 50): _invalid("offset is past the search result cap")
        rows = [_row(hit.get("entry", hit)) for hit in hits][offset:50]
        result = _envelope(rows, offset, total, cap=50)
        if total > 50:
            result["use_more_words"] = True
            result["refine_search"] = "Use more words to narrow these results; the search is capped at 50 hits."
        return result
    if action == "fit":
        from services.study_chain.chat_scope import active_project
        project = active_project()
        page_no = offset // _PAGE + 1
        response = _route(_fit, project_id=str(project.id), page=page_no)
        if entry is not None:
            name = response.get("names", {}).get(entry)
            fit = response.get("fits", {}).get(entry)
            while name is None and page_no * _PAGE < response.get("total", page_no * _PAGE):
                page_no += 1
                response = _route(_fit, project_id=str(project.id), page=page_no)
                name = response.get("names", {}).get(entry)
                fit = response.get("fits", {}).get(entry)
            if name is None: raise HTTPException(404, "Library entry not found.")
            if offset not in (0,): _invalid("fit with entry has only offset 0")
            return {"items": [{"id": _clean_text(entry), "name": _clean_text(name), "fit": fit if fit in ("yes", "no") else "unknown", "reason": _clean_text(response.get("why", {}).get(entry), 300)}], "total": 1, "returned": 1, "left_out": 0}
        ids = response.get("fits", {})
        total = response.get("total", len(ids))
        if offset > total: _invalid("offset is past the end")
        rows = [{"id": _clean_text(k), "name": _clean_text(response.get("names", {}).get(k, "")), "fit": (v if v in ("yes", "no") else "unknown"), "reason": _clean_text(response.get("why", {}).get(k, ""), 300)} for k,v in ids.items()]
        rows = rows[offset % _PAGE:]
        return _envelope(rows, offset, total)
    # Entry detail is resolved by walking only cached native route pages.
    wanted = entry
    page_no = 1
    found = None
    while True:
        response = _route(_list, page=page_no, shelf=shelf)
        for item in response.get("entries", []):
            if item.get("id") == wanted: found = item; break
        if found is not None or page_no * _PAGE >= response.get("total", 0): break
        page_no += 1
    if found is None or found.get("unreadable"):
        raise HTTPException(404, "Library entry not found.")
    figures = [_figure({**f, "mark": found.get("mark")}) for f in found.get("figures", [])]
    if offset > len(figures): _invalid("offset is past the end")
    packed = _paginate(figures[offset:], 0, len(figures[offset:]) or 1)
    result = {"id": wanted, "name": _clean_text(found.get("name")), "figures": packed["items"], "total": len(figures), "returned": packed["returned"], "left_out": max(0, len(figures)-offset-packed["returned"])}
    if offset + packed["returned"] < len(figures) and packed["returned"]: result["next_offset"] = offset + packed["returned"]
    return result


DISPATCHERS = {"read_library_shelves": read_library_shelves}
