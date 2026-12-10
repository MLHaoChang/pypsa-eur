"""Read-back for the tools that write the network's user series (AA 42, slice 1).

`upload_timeseries`, `upload_load_profile`, `upload_generator_profile`,
`upload_link_profile`, `generate_exemplary_timeseries` and `delete_timeseries`
write (or drop) one series per named asset in the active context's user-series
store (`services.user_timeseries._user_ts`, keyed ``(list, attribute, name)``)
and reapply it to ``n.<list>_t``. Their return value never reaches the verdict
(GK B W1-W7): `note` records what the call asked for and the whole state
before it; `read` reads the store and the network's own table back, between two
reads of the edit counter; `classify` compares the two.

Requested values come from the call's own arguments, parsed here
(`_expected_frame`), never from the handler's result. A generated profile has no
file to parse, so its series reads back as present, finite, covering every
snapshot and, for ``constant``, equal to ``peak``; the day shapes are not
recomputed (that would copy the generator).

The extra-edit rule is narrow on purpose: an upload grows ``n.snapshots``,
backs the network's own series up into the user-series store and reapplies
every series, so snapshots, weightings, series tables, the user-series store and
its provenance may move. A changed static cell is an extra edit.
"""

from __future__ import annotations

import base64
import io

# tool -> (list name, attribute) of the multi-column uploads.
_MULTI = {
    "upload_load_profile": ("loads", "p_set"),
    "upload_generator_profile": ("generators", "p_max_pu"),
    "upload_link_profile": ("links", "p_max_pu"),
}
_RTOL = 1e-9
_MAX_PATHS = 5


def _uncomparable():
    from harness import outcomes

    return outcomes.UNCOMPARABLE


def _expected_frame(tool: str, args: dict):
    """The uploaded file's columns as floats on a datetime index, or None when
    the call carries no file (a generated profile)."""
    import pandas as pd

    if tool == "upload_timeseries":
        raw = (args.get("csv_content") or "").encode("utf-8")
    elif tool in _MULTI:
        raw = base64.b64decode(args.get("csv_content_b64") or "")
    else:
        return None
    if tool in _MULTI and str(args.get("filename") or "").lower().endswith(
        (".xlsx", ".xls")
    ):
        df = pd.read_excel(io.BytesIO(raw), index_col=0)
    else:
        df = pd.read_csv(io.BytesIO(raw), index_col=0)
    index = pd.to_datetime(df.index, format="mixed")
    df.index = index.tz_localize(None) if index.tz is not None else index
    return df.apply(pd.to_numeric, errors="coerce")


def _targets(tool: str, args: dict, n) -> list[dict]:
    """What the call names: one entry per series it must write or drop."""
    if tool in ("delete_timeseries", "generate_exemplary_timeseries"):
        list_name = (args.get("component") or "").strip().lower()
        attr = (args.get("attribute") or "").strip()
        name = (args.get("name") or "").strip()
        if not (list_name and attr and name):
            return []  # nothing named: no verdict can be read
        item = {"list": list_name, "attr": attr, "name": name}
        if tool == "delete_timeseries":
            return [{**item, "kind": "drop"}]
        item["kind"] = "set"
        item["profile"] = (args.get("profile") or "load_daily").strip().lower()
        item["peak"] = float(args.get("peak", 1.0))
        return [item]
    df = _expected_frame(tool, args)
    if tool == "upload_timeseries":
        list_name, attr = args["component"], args["attribute"]
        # The route stores every column that names an asset, not only `name`.
        known = set(getattr(n, list_name).index)
        names = [c for c in df.columns if str(c) in known] or [args["name"]]
    else:
        list_name, attr = _MULTI[tool]
        if tool != "upload_load_profile":
            attr = args.get("attribute") or attr
        static = getattr(n, list_name)
        names = [c for c in df.columns if str(c) in set(static.index)]
    return [
        {
            "kind": "set",
            "list": list_name,
            "attr": attr,
            "name": str(name),
            "expected": df[name].dropna() if name in df.columns else _uncomparable(),
        }
        for name in names
    ]


def note(tool: str, args: dict) -> dict:
    """The call's request and the state before it, before the handler runs."""
    from harness import outcomes
    from services import dirty_state
    from services.pypsa_service import PyPSAService

    try:
        with PyPSAService.get_lock():
            ctx = PyPSAService.get_active_context()
            items = _targets(tool, args or {}, ctx.network)
            user_ts = PyPSAService.get_user_ts()
            for item in items:
                item["before_present"] = (
                    item["list"],
                    item["attr"],
                    item["name"],
                ) in user_ts
            revision = dirty_state.revision(ctx)
            state = outcomes._live_state(ctx)
    except Exception:  # noqa: BLE001 - no note reads uncertain later
        return {"tool": tool, "error": True}
    return {
        "tool": tool,
        "ctx": ctx,
        "items": items,
        "revision": revision,
        "state": state,
    }


def read(note_: dict | None) -> dict:
    """An independent read of the series store and the network's table."""
    from harness import outcomes
    from services import dirty_state
    from services.pypsa_service import PyPSAService

    if not note_ or note_.get("error"):
        return {"error": "no_note"}
    try:
        ctx = PyPSAService.get_active_context()
        if ctx is not note_["ctx"]:
            return {"error": "other_context"}
        with PyPSAService.get_lock():
            start = dirty_state.revision(ctx)
            n = ctx.network
            user_ts = PyPSAService.get_user_ts()
            rows = {}
            for item in note_["items"]:
                key = (item["list"], item["attr"], item["name"])
                stored = user_ts.get(key)
                table = getattr(n, f"{item['list']}_t", None)
                frame = (
                    getattr(table, item["attr"], None) if table is not None else None
                )
                in_table = frame is not None and item["name"] in frame.columns
                rows["/".join(key)] = {
                    "stored": None if stored is None else stored.copy(),
                    "in_table": bool(in_table),
                    "table": frame[item["name"]].copy() if in_table else None,
                    "snapshots": len(n.snapshots),
                }
            state = outcomes._live_state(ctx)
            end = dirty_state.revision(ctx)
    except Exception:  # noqa: BLE001 - an unreadable network reads uncertain
        return {"error": "readback_failed"}
    return {"revision_start": start, "revision_end": end, "rows": rows, "state": state}


def _close(expected, actual) -> bool | None:
    """Whether the stored series holds the requested values on the labels both
    carry; None when they share none or the index is not comparable."""
    import numpy as np
    import pandas as pd

    from harness import outcomes

    if isinstance(expected, outcomes._Uncomparable) or actual is None:
        return None
    if isinstance(actual.index, pd.MultiIndex):
        return None
    shared = expected.index.intersection(actual.index)
    if len(shared) == 0:
        return None
    return bool(
        np.allclose(
            expected.loc[shared].to_numpy(dtype=float),
            actual.loc[shared].to_numpy(dtype=float),
            rtol=_RTOL,
            atol=1e-12,
            equal_nan=True,
        )
    )


def _generated_ok(item: dict, row: dict) -> bool | None:
    """A generated profile: stored, finite, one value per snapshot, and the
    requested level for `constant`."""
    import numpy as np

    stored = row["stored"]
    if stored is None:
        return False
    values = stored.to_numpy(dtype=float)
    if len(values) != row["snapshots"] or not np.isfinite(values).all():
        return False
    if item.get("profile") == "constant":
        return bool(np.allclose(values, item["peak"], rtol=_RTOL, atol=1e-12))
    return True


def _allowed(path: str) -> bool:
    """Paths a series write may move besides its own: snapshot growth, the
    series tables it reapplies, provenance, and the user-series store itself
    (growing the snapshots backs the network's own series up into it and
    rebases the others, so a series nobody named can move there)."""
    if path in ("/snapshots", "/snapshot_weightings", "/investment_period_weightings"):
        return True
    return (
        path.endswith("@series")
        or path.startswith("/user_ts/")
        or path.startswith("/meta")
    )


def classify(note_: dict | None, read_: dict | None) -> dict:
    """Pure: completed / partial / failed / uncertain for one series call."""
    from harness import outcomes

    def out(outcome, reason=None, **extra):
        return {"outcome": outcome, "reason": reason, **extra}

    if not note_ or note_.get("error"):
        return out("uncertain", "no_submission")
    if not isinstance(read_, dict) or "error" in read_:
        return out("uncertain", "readback_failed")
    if (
        read_.get("revision_start") != note_["revision"]
        or read_.get("revision_end") != note_["revision"]
    ):
        return out("uncertain", "revision_moved")
    items = note_["items"]
    if not items:
        return out("uncertain", "not_comparable", counts={"requested": 0})
    done, not_done, unknown = [], [], []
    for item in items:
        row = read_["rows"].get("/".join((item["list"], item["attr"], item["name"])))
        if row is None:
            unknown.append(item)
        elif item["kind"] == "drop":
            gone = row["stored"] is None and not row["in_table"]
            # As a row delete: it must have been there to be deleted.
            (done if gone and item["before_present"] else not_done).append(item)
        elif "expected" in item:
            verdict = (
                _close(item["expected"], row["stored"])
                if row["stored"] is not None
                else False
            )
            if verdict and not row["in_table"]:
                verdict = False  # stored but never reapplied to the network
            (unknown if verdict is None else done if verdict else not_done).append(item)
        else:
            verdict = _generated_ok(item, row)
            (done if verdict and row["in_table"] else not_done).append(item)
    counts = {
        "requested": len(items),
        "done": len(done),
        "not_done": len(not_done),
        "unknown": len(unknown),
    }
    paths = ["/".join((i["list"], i["attr"], i["name"])) for i in not_done[:_MAX_PATHS]]
    diff = outcomes.changed_paths(note_["state"], read_["state"])
    if unknown or isinstance(diff, outcomes._Uncomparable):
        return out("uncertain", "not_comparable", counts=counts, paths_not_done=paths)
    if not done and not_done:
        if diff:
            return out(
                "uncertain", "not_as_requested", counts=counts, paths_not_done=paths
            )
        return out("failed", counts=counts, paths_not_done=paths)
    extra = [p for p in diff if not _allowed(p)]
    if extra:
        return out(
            "partial",
            "extra_edits",
            counts={**counts, "extra": len(extra)},
            paths_not_done=paths,
            paths_extra=extra[:_MAX_PATHS],
        )
    if not_done:
        return out("partial", counts=counts, paths_not_done=paths)
    return out("completed", counts=counts, paths_not_done=[])


def project(note_: dict | None) -> dict:
    return classify(note_, read(note_))


def project_raised(note_: dict | None) -> dict:
    """A call whose handler raised: failed only when the state is unchanged."""
    from harness import outcomes

    return outcomes.classify_raised(note_, outcomes.read_state(note_))
