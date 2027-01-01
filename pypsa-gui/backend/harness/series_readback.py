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

The extra-edit rule: a changed static cell, any stored series nobody named
(changed or deleted), and any series table nobody named is an extra edit, with
two exceptions that the app does on its own when an upload grows the snapshots:
a NEW store entry equal to the network series it backs up, and a same-length
store series re-based onto the new index (values unchanged). After a snapshot
change every series table is re-indexed, so tables are not compared then.
"""

from __future__ import annotations

import base64
import io
import logging

logger = logging.getLogger(__name__)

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
        from gridspine.ingest.xlsx_safe import check_excel

        check_excel(raw)
        df = pd.read_excel(io.BytesIO(raw), index_col=0)
    else:
        df = pd.read_csv(io.BytesIO(raw), index_col=0)
    index = pd.to_datetime(df.index, format="mixed")
    df.index = index.tz_localize(None) if index.tz is not None else index
    return df.apply(pd.to_numeric, errors="coerce")


# AA 42 slice 2 (group A): tools that move a pending profile (or only its
# provenance stamp) onto the network's series.
APPLY_TOOLS = frozenset(
    {"apply_generated_profile", "apply_generated_profiles", "apply_default_series"}
)
_SHAPE_TOL = 1e-6  # of the profile's own peak
_SHAPE_MISS = 0.001  # share of hours a DST gap or clip may move
_UNIT_ATTRS = ("p_max_pu", "p_min_pu")


def _shape(values):
    """A profile over its own peak, in clock order; None for a flat-zero one."""
    import numpy as np

    v = np.asarray(values, dtype=float)
    peak = float(np.nanmax(np.abs(v))) if v.size else 0.0
    return (v / peak, peak) if peak > 0 and np.isfinite(peak) else None


def _apply_args(tool: str, args: dict) -> list[dict]:
    """One argument set per series the apply tool writes, read from the job's
    own files (never from the handler's result)."""
    from services.profile_gen import card

    if tool == "apply_default_series":
        return [one for _job, one in card._batch(args)]
    if tool == "apply_generated_profiles":
        return card._members(args)
    return [dict(args)]


def _apply_items(tool: str, args: dict) -> list[dict]:
    from services.profile_gen import card
    from services.profile_gen.families import default_target

    project = str(args.get("project_id") or "")
    items = []
    for one in _apply_args(tool, args):
        job = str(one.get("job_id") or "")
        meta = card._job_meta(project, job)
        series, _ = card._artifact({**one, "project_id": project, "job_id": job})
        list_name, attr = default_target(
            meta,
            one.get("component_type") if tool == "apply_generated_profile" else None,
            one.get("attribute") if tool == "apply_generated_profile" else None,
        )
        name = str(one.get("component") or "")
        items.append(
            {
                "kind": "set",
                "list": list_name,
                "attr": attr,
                "name": name,
                "applied": {
                    "job_id": job,
                    "shape": _shape(series),
                    # A time basis may move hours: then only the sorted shape holds.
                    "ordered": not one.get("time_basis"),
                },
                # An availability profile on a link also sets its reverse bound.
                "also": [("links", "p_min_pu", name)]
                if (list_name, attr) == ("links", "p_max_pu")
                else [],
            }
        )
    return items


def _confirm_items(args: dict) -> list[dict]:
    """The series a confirm stamps: generators' p_max_pu, one per item."""
    from services.profile_gen import unrecorded

    return [
        {
            "kind": "stamp",
            "list": unrecorded.KEY[0],
            "attr": unrecorded.KEY[1],
            "name": str(
                item.get("component") if isinstance(item, dict) else item.component
            ),
        }
        for item in args.get("items") or []
    ]


def _targets(tool: str, args: dict, n) -> list[dict]:
    """What the call names: one entry per series it must write or drop."""
    if tool == "confirm_unrecorded_series":
        return _confirm_items(args)
    if tool in APPLY_TOOLS:
        try:
            return _apply_items(tool, args)
        except Exception:  # noqa: BLE001 - a job nobody can read names nothing
            logger.warning(
                "series read-back: job of %s unreadable", tool, exc_info=True
            )
            return []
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


def _digest(series) -> str:
    """Labels and values, one canonical NaN: a shifted index changes the digest."""
    import hashlib

    import numpy as np

    values = series.to_numpy(dtype=float) + 0.0
    values[np.isnan(values)] = np.nan
    h = hashlib.blake2b(np.ascontiguousarray(values).tobytes(), digest_size=16)
    h.update("|".join(map(str, series.index)).encode())
    return h.hexdigest()


def _same(before, after, moved: bool, snapshots=None) -> bool:
    """Whether a series is unchanged. With the snapshots moved, the old labels
    must still hold their values and any new rows must be blank or one fill
    value; a same-length re-base onto exactly the new snapshots keeps its values;
    anything else, including a series that lost its labels, is a change."""
    import numpy as np

    if before is None or after is None:
        return before is None and after is None
    b = before.to_numpy(dtype=float)
    if not moved:
        return bool(
            before.index.equals(after.index)
            and np.array_equal(b, after.to_numpy(dtype=float), equal_nan=True)
        )
    if before.index.isin(after.index).all():
        kept = after.reindex(before.index).to_numpy(dtype=float)
        new = after.drop(before.index, errors="ignore").dropna()
        return bool(
            np.array_equal(b, kept, equal_nan=True)
            and (new.empty or new.nunique() == 1)
        )
    if len(before) == len(after) and snapshots is not None:
        return bool(
            after.index.equals(snapshots)
            and np.array_equal(b, after.to_numpy(dtype=float), equal_nan=True)
        )
    return False


def _frames_tables(n) -> dict:
    from harness import outcomes
    from services.dispatch_status import is_dispatch_output

    out = {}
    for cls in sorted(set(n.all_components) - outcomes.DERIVED_CLASSES):
        list_name = n.components[cls].list_name
        for attr, df in n.dynamic(cls).items():
            if df.empty or is_dispatch_output(cls, attr):
                continue
            for name in df.columns:
                out[(list_name, attr, str(name))] = df[name].copy()
    return out


def _frames_store(user_ts) -> dict:
    return {
        (k[0], k[1], str(k[2])): v.copy()
        for k, v in list(user_ts.items())
        if not hasattr(v.index, "levels")
    }


def _tables(n) -> dict[tuple[str, str, str], str]:
    """Digest of every column of the network's series tables."""
    from harness import outcomes
    from services.dispatch_status import is_dispatch_output

    out: dict[tuple[str, str, str], str] = {}
    for cls in sorted(set(n.all_components) - outcomes.DERIVED_CLASSES):
        list_name = n.components[cls].list_name
        for attr, df in n.dynamic(cls).items():
            # Solver outputs are judged by the state diff (clearing the run
            # empties them), not here.
            if df.empty or is_dispatch_output(cls, attr):
                continue
            for name in df.columns:
                out[(list_name, attr, str(name))] = _digest(df[name])
    return out


def _store(user_ts) -> dict[tuple[str, str, str], str]:
    return {
        (k[0], k[1], str(k[2])): _digest(v)
        for k, v in list(user_ts.items())
        if not hasattr(v.index, "levels")
    }


def _meta(ctx) -> dict:
    return {
        (k[0], k[1], str(k[2])): repr(sorted((str(a), repr(b)) for a, b in v.items()))
        for k, v in list(ctx.user_ts_meta.items())
        if isinstance(v, dict)
    }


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
                item["before_meta"] = dict(
                    ctx.user_ts_meta.get((item["list"], item["attr"], item["name"]))
                    or {}
                )
            revision = dirty_state.revision(ctx)
            state = outcomes._live_state(ctx)
            store_before = _store(user_ts)
            meta_before = _meta(ctx)
            tables_before = _tables(ctx.network)
            frames_before = {
                "store": _frames_store(user_ts),
                "tables": _frames_tables(ctx.network),
            }
    except Exception:  # noqa: BLE001 - no note reads uncertain later
        return {"tool": tool, "error": True}
    return {
        "tool": tool,
        "ctx": ctx,
        "items": items,
        "revision": revision,
        "state": state,
        "store_before": store_before,
        "meta_before": meta_before,
        "tables_before": tables_before,
        "frames_before": frames_before,
    }


def _also_read(n, user_ts, key) -> dict:
    stored = user_ts.get(tuple(key))
    table = getattr(n, f"{key[0]}_t", None)
    frame = getattr(table, key[1], None) if table is not None else None
    in_table = frame is not None and key[2] in frame.columns
    return {
        "stored": None if stored is None else stored.copy(),
        "table": frame[key[2]].copy() if in_table else None,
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
                    "meta": dict(ctx.user_ts_meta.get(key) or {}),
                    "also": [
                        _also_read(n, user_ts, key_) for key_ in item.get("also", [])
                    ],
                    "store_digest": None if stored is None else _digest(stored),
                    "table_digest": _digest(frame[item["name"]]) if in_table else None,
                    "table": frame[item["name"]].copy() if in_table else None,
                    "snapshots": len(n.snapshots),
                }
            state = outcomes._live_state(ctx)
            store_after = _store(user_ts)
            meta_after = _meta(ctx)
            tables_after = _tables(n)
            frames_after = {
                "store": _frames_store(user_ts),
                "tables": _frames_tables(n),
            }
            snapshots_after = n.snapshots.copy()
            end = dirty_state.revision(ctx)
    except Exception:  # noqa: BLE001 - an unreadable network reads uncertain
        return {"error": "readback_failed"}
    return {
        "revision_start": start,
        "revision_end": end,
        "rows": rows,
        "state": state,
        "store_after": store_after,
        "meta_after": meta_after,
        "tables_after": tables_after,
        "frames_after": frames_after,
        "snapshots_after": snapshots_after,
    }


def _close(expected, actual) -> bool | None:
    """Whether `actual` holds the requested values on the labels both carry;
    None when they share none or the index is not comparable."""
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


def _generated_ok(item: dict, row: dict) -> bool:
    """A generated profile: stored, finite, one value per snapshot, inside
    0..peak, near the peak for the day shape, and at the level for `constant`.
    The shapes themselves are not recomputed (that would copy the generator)."""
    import numpy as np

    stored = row["stored"]
    if stored is None:
        return False
    values = stored.to_numpy(dtype=float)
    if len(values) != row["snapshots"] or not np.isfinite(values).all():
        return False
    peak = item["peak"]
    if item.get("profile") == "constant":
        return bool(np.allclose(values, peak, rtol=_RTOL, atol=1e-12))
    ceiling = max(peak, 0.0) * (1 + 1e-9) + 1e-12
    if values.min() < 0 or values.max() > ceiling:
        return False
    # load_daily never sinks below about 0.5 of its peak; pv_solar is 0 at night.
    return not (
        item.get("profile") == "load_daily" and peak > 0 and values.max() < 0.5 * peak
    )


def _applied_ok(item: dict, row: dict) -> bool | None:
    """A pending profile applied: stored under the job's id, finite, one value
    per snapshot, the same series in the network's table, and the job's own
    shape (sorted, over the peak). The aligned values are not recomputed (that
    would copy the apply); a differing share above `_SHAPE_MISS` of the hours is not as requested."""
    import numpy as np

    stored = row["stored"]
    if stored is None or not row["in_table"]:
        return False
    values = stored.to_numpy(dtype=float)
    if len(values) != row["snapshots"] or not np.isfinite(values).all():
        return False
    if row["meta"].get("job_id") != item["applied"]["job_id"]:
        return False
    if not _close(stored, row["table"]) or not _also_ok(row):
        return False
    want, mine = item["applied"]["shape"], _shape(values)
    if want is None:
        return True
    if mine is None:
        return False  # the job has a peak; the stored series is flat zero
    if len(want[0]) != len(mine[0]):
        return True  # tiled, sliced or upsampled: the length is the app's own
    a, b = want[0], mine[0]
    if not item["applied"]["ordered"]:
        a, b = np.sort(a), np.sort(b)
    elif item["attr"] in _UNIT_ATTRS and abs(mine[1] - want[1]) > 1e-6 * want[1]:
        return False  # a per-unit profile is stored at the job's own level
    miss = np.abs(a - b) > _SHAPE_TOL
    return bool(miss.mean() <= _SHAPE_MISS)


def _also_ok(row: dict) -> bool:
    """The reverse bound an availability profile on a link also writes: where it
    exists it is finite, one value per snapshot and the same in store and table."""
    import numpy as np

    for other in row.get("also") or []:
        if other["stored"] is None and other["table"] is None:
            continue
        if other["stored"] is None or other["table"] is None:
            return False
        v = other["stored"].to_numpy(dtype=float)
        if len(v) != row["snapshots"] or not np.isfinite(v).all():
            return False
        if not _close(other["stored"], other["table"]):
            return False
    return True


def _stamped_ok(item: dict, row: dict, note_: dict) -> bool:
    """A confirm: the series was there without a record, now carries the
    network-native stamp, and its values (store and table) did not move."""
    from services.user_timeseries import NETWORK_NATIVE_META

    key = (item["list"], item["attr"], item["name"])
    return bool(
        item["before_present"]
        and item["before_meta"] != NETWORK_NATIVE_META
        and row["meta"] == NETWORK_NATIVE_META
        and row["store_digest"] == note_["store_before"].get(key)
        and row["table_digest"] == note_["tables_before"].get(key)
    )


def _extra(note_: dict, read_: dict, diff: list[str]) -> list[str]:
    """What the call changed without naming it, by path.

    A static cell, or any other stored series, is an extra edit. Two things move
    on their own and are allowed: growing the snapshots backs the network's own
    series up into the store (a NEW entry equal to the table it came from) and
    re-bases same-length series onto the new index (values unchanged); and a
    snapshot change re-indexes every series table."""
    from harness import outcomes

    named = {(i["list"], i["attr"], i["name"]) for i in note_["items"]}
    named |= {tuple(k) for i in note_["items"] for k in i.get("also", [])}
    out = []
    before_s, after_s = note_["store_before"], read_["store_after"]
    tables_b, tables_a = note_["tables_before"], read_["tables_after"]
    fb, fa = note_.get("frames_before") or {}, read_.get("frames_after") or {}
    moved_snapshots = "/snapshots" in diff
    snaps = read_.get("snapshots_after")

    def unchanged(kind, digests_b, digests_a, key):
        b, a = fb.get(kind, {}).get(key), fa.get(kind, {}).get(key)
        if (b is None) != (key not in digests_b) or (a is None) != (
            key not in digests_a
        ):
            # No frames to compare: digests only; a moved table is not judged.
            return digests_b.get(key) == digests_a.get(key) or (
                moved_snapshots and kind == "tables"
            )
        return _same(b, a, moved_snapshots, snaps)

    for key in sorted(set(before_s) | set(after_s)):
        if key in named or unchanged("store", before_s, after_s, key):
            continue
        a = fa.get("store", {}).get(key)
        t = fb.get("tables", {}).get(key)
        backed_up = key not in before_s and (
            _same(t, a, moved_snapshots, snaps)
            if t is not None and a is not None
            else after_s.get(key) == tables_b.get(key)
        )
        if not backed_up:
            out.append("/user_ts/" + "/".join(key))
    meta_b, meta_a = note_.get("meta_before") or {}, read_.get("meta_after") or {}
    for key in sorted(set(meta_b) | set(meta_a)):
        if key not in named and meta_b.get(key) != meta_a.get(key):
            if key in meta_b or key in before_s:
                out.append("/user_ts_meta/" + "/".join(key))
    for key in sorted(set(tables_b) | set(tables_a)):
        if key in named or unchanged("tables", tables_b, tables_a, key):
            continue
        out.append("/".join(("", key[0], key[1], key[2])) + "@table")
    before, after = note_["state"], read_["state"]
    for path in diff:
        if path.endswith("@series") and outcomes._is_output_path(path):
            # A solver output: only what clearing the run empties may go.
            if not moved_snapshots and not outcomes._output_emptied(
                path, before, after
            ):
                out.append(path)
            continue
        if path.endswith("@series") or path.startswith("/user_ts/"):
            continue  # judged above, by entry
        if path in (
            "/snapshots",
            "/snapshot_weightings",
            "/investment_period_weightings",
        ):
            continue
        if path.startswith("/meta"):
            continue
        out.append(path)  # a static cell
    return out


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
        elif item["kind"] == "stamp":
            ok = _stamped_ok(item, row, note_)
            (done if ok else not_done).append(item)
        elif "applied" in item:
            ok = _applied_ok(item, row)
            (unknown if ok is None else done if ok else not_done).append(item)
        elif "expected" in item:
            stored = (
                _close(item["expected"], row["stored"])
                if row["stored"] is not None
                else False
            )
            table = _close(item["expected"], row["table"]) if row["in_table"] else False
            verdict = (
                False
                if stored is False or table is False
                else (None if stored is None or table is None else True)
            )
            (unknown if verdict is None else done if verdict else not_done).append(item)
        else:
            verdict = _generated_ok(item, row) and row["in_table"]
            if verdict:
                verdict = _close(row["stored"], row["table"])
            (unknown if verdict is None else done if verdict else not_done).append(item)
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
    extra = _extra(note_, read_, diff)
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
