# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""A3.6 (AA 43, slice c): nine network-edit tools, read back from the live
PyPSA network, never from the tool's return. Same pattern as
``solve_queue_readback`` and ``gridspine_readback``: ``note(tool, args)`` before
the call, ``read(note)`` after it, ``classify`` -> ``{outcome, reason, ...}``,
``project(note)`` and ``project_raised(note)``.

One store (the live network of the context the call started in, read under the
PyPSA lock between two reads of the edit counter, as ``outcomes.read_write``
does) and one comparator (``outcomes._same``, ``_coerce``, ``_static``, imported,
not copied). Every expectation is derived from the REQUEST and bound to it: the
component class and name the model gave, the snapshot range, period list or
snapshot key it gave. A look-alike (the same name in another class, the next
name, a neighbouring snapshot) is not it.

- ``create_component``, ``create_carrier``: the row of that class and name is
  absent before and present after, and every requested attribute reads as
  requested (coerced by the bulk path's own column rules, as batch create is).
  A row already there before the call reads ``failed`` (``already_present``).
- ``update_component``: each requested attribute reads as requested on the
  target row; a rename (``new_name`` or ``attrs.name``) also needs the old name
  gone and the new one present. A target absent before, a new name already taken,
  or a request with nothing to write reads ``failed`` (``not_present_before``,
  ``name_taken``, ``nothing_requested``).
- ``cascade_delete_bus``: the bus and every Line, Link and Transformer on it
  (bus0 or bus1) and every Generator, Load, StorageUnit and Store on it (bus), as
  listed before the call, are gone. A bus absent before reads ``failed``
  (``not_present_before``).
- ``set_snapshots``: the snapshot axis is flat and equals the date range the
  request gives, and the weightings span each step's hours, lowest to highest,
  as the route defines them (``snapshot_axis``).
- ``set_multi_period_snapshots``: the axis is a (period, time) index with one
  block per requested period, each the requested range, and the investment
  periods and the rows of ``investment_period_weightings`` are the requested ones.
- ``set_investment_periods``: ``n.investment_periods`` (the axis's first level)
  and the rows of ``investment_period_weightings`` are the requested periods,
  sorted and de-duplicated (for an empty list only the first: PyPSA keeps the old
  weighting rows).
- ``set_snapshot_weightings`` and ``set_investment_period_weightings``: each cell
  the request names (snapshot key and column, period and column) reads as
  requested. A key that two entries resolve to the same cell is judged by the
  later entry, as the route applies them. Columns the frame does not have are
  skipped, as the route skips them; nothing left reads ``failed``
  (``nothing_requested``).

A request this module cannot turn into an expectation (an unknown class, a bad
date range, a bare ISO key on a multi-period axis, a weight that is not a finite
number of zero or more, an unknown period) reads ``uncertain`` (``no_submission``).
An unreadable value (a non-finite weighting, an axis that is not a time index,
two rows under one label) reads ``uncertain`` (``readback_failed``). Only the
frame's own missing label means "absent".

Left unverified, and why (later slices):

- ``cluster_network``: the result depends on the clustering algorithm; there is
  no second renderer to compare it with.
- ``reset_network``: the unbinding of the chat session is session-only, and an
  emptied network has no request to bind the read to.
- ``upload_snapshot_weightings_csv``, ``sample_representative_weeks``: the
  first needs its own CSV parser as an expectation, the second draws random
  weeks; neither has an independent expected value.
- ``derive_lengths_from_geometry``, ``recalculate_line_lengths``,
  ``rescale_line_impedances``: the expected lengths come from the geometry
  service, which is also what the tool calls.
- ``set_project_sites``, ``set_site_anchor``, ``set_site_connection``,
  ``set_energization_period``: project files, not the network; a separate store.
- ``set_vintage_bounds``, ``delete_vintage_bounds``, ``cleanup_orphan_vintages``,
  ``apply_equipment_mapping``, ``create_chart``, ``create_scenario``: each has
  its own store and reader.

Limits: only the cells and rows of the request are compared. There is no
whole-state diff here (``bulk_update_components`` and the other row tools have one,
with the write gate), so another cell the call changed too (a bus move that
recomputes its lines' lengths, a rename that re-points dependent rows, the
carrier a new row adds, shunts on a deleted bus) is not seen. A value equal to
the old one cannot show the call ran. ``set_snapshots`` and
``set_multi_period_snapshots`` do not compare time series, and
``set_multi_period_snapshots`` does not compare weightings. The step length is
the route's own helper (``snapshot_axis``), not an independent one. Snapshot
times are compared in nanoseconds, so a time zone offset is not told apart from
the same instant. A call that raised reads ``failed`` only when every judged
fact equals what it was before; otherwise ``uncertain``.
"""

from __future__ import annotations

import hashlib
import logging

from harness import outcomes
from harness.campus_file_readback import _held, _Unreadable
from harness.upload_export_readback import _MAX_PATHS

logger = logging.getLogger(__name__)

CREATE_COMPONENT = "create_component"
CREATE_CARRIER = "create_carrier"
UPDATE_COMPONENT = "update_component"
CASCADE_DELETE_BUS = "cascade_delete_bus"
SET_SNAPSHOTS = "set_snapshots"
SET_MULTI_PERIOD = "set_multi_period_snapshots"
SET_INVESTMENT_PERIODS = "set_investment_periods"
SET_SNAPSHOT_WEIGHTINGS = "set_snapshot_weightings"
SET_PERIOD_WEIGHTINGS = "set_investment_period_weightings"

TOOLS = frozenset(
    {
        CREATE_COMPONENT,
        CREATE_CARRIER,
        UPDATE_COMPONENT,
        CASCADE_DELETE_BUS,
        SET_SNAPSHOTS,
        SET_MULTI_PERIOD,
        SET_INVESTMENT_PERIODS,
        SET_SNAPSHOT_WEIGHTINGS,
        SET_PERIOD_WEIGHTINGS,
    }
)

# What a cascade delete removes with its bus (services.network_buses).
_ON_TWO_BUSES = (("Line", ("bus0", "bus1")), ("Link", ("bus0", "bus1")))
_ON_TWO_BUSES += (("Transformer", ("bus0", "bus1")),)
_ON_ONE_BUS = ("Generator", "Load", "StorageUnit", "Store")


class _Unusable(Exception):
    """The request cannot be turned into an expectation."""


class _Absent:
    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return "ABSENT"


_ABSENT = _Absent()
UNCOMPARABLE = outcomes.UNCOMPARABLE


# ── helpers ──────────────────────────────────────────────────────────────────


def _sha(times) -> str:
    import pandas as pd

    try:
        index = pd.DatetimeIndex(times).as_unit("ns")
    except (TypeError, ValueError) as exc:
        raise _Unreadable("snapshot times") from exc
    return hashlib.sha256(index.asi8.tobytes()).hexdigest()


def _axis(snapshots) -> tuple:
    """("flat", count, hash) or ("multi", ((period, count, hash), ...)) in the
    order the index holds them."""
    import numpy as np
    import pandas as pd

    if not isinstance(snapshots, pd.MultiIndex):
        return ("flat", len(snapshots), _sha(snapshots))
    if len(snapshots) == 0:
        return ("multi", ())
    try:
        periods = np.asarray(snapshots.get_level_values(0), dtype=np.int64)
    except (TypeError, ValueError) as exc:
        raise _Unreadable("periods") from exc
    times = snapshots.get_level_values(1)
    cuts = [0, *(np.flatnonzero(np.diff(periods)) + 1).tolist(), len(periods)]
    return (
        "multi",
        tuple(
            (int(periods[a]), b - a, _sha(times[a:b])) for a, b in zip(cuts, cuts[1:])
        ),
    )


def _period_list(raw) -> list[int]:
    if not isinstance(raw, list):
        raise _Unusable("periods")
    try:
        return [int(p) for p in raw]
    except (TypeError, ValueError) as exc:
        raise _Unusable("periods") from exc


def _requested_axis(start, end, freq):
    """The route's own axis and step hours (`snapshot_axis`)."""
    from services.snapshot_index import snapshot_axis

    try:
        return snapshot_axis(start, end, freq)
    except (TypeError, ValueError) as exc:
        raise _Unusable("date range") from exc


def _weight(raw) -> float:
    """A weighting as the route accepts one: finite, zero or more."""
    import math

    try:
        value = float(raw)
    except (TypeError, ValueError) as exc:
        raise _Unusable("weight") from exc
    if not math.isfinite(value) or value < 0.0:
        raise _Unusable("weight")
    return value


def _num(value) -> float:
    import math

    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise _Unreadable("weight") from exc
    if not math.isfinite(number):
        raise _Unreadable("weight")
    return number


def _weights(df) -> tuple:
    """((column, lowest, highest), ...) of a weightings frame."""
    return tuple(
        (str(col), _num(df[col].min()), _num(df[col].max())) for col in sorted(df)
    )


def _weighted_periods(n) -> tuple:
    """The periods `n.investment_period_weightings` has a row for."""
    try:
        return tuple(int(p) for p in n.investment_period_weightings.index)
    except (TypeError, ValueError) as exc:
        raise _Unreadable("period weightings") from exc


def _periods(n) -> tuple:
    try:
        return tuple(int(p) for p in n.investment_periods)
    except (TypeError, ValueError) as exc:
        raise _Unreadable("investment periods") from exc


# ── the facts: what is read from the network, by path ───────────────────────


def _row_facts(n, probe: dict) -> dict:
    facts: dict = {}
    for cls, name in probe["present"]:
        facts[f"/{cls}/{name}"] = name in outcomes._static(n, cls).index
    for cls, name, attr in probe["cells"]:
        df = outcomes._static(n, cls)
        if name not in df.index:
            facts[f"/{cls}/{name}/{attr}"] = _ABSENT
        elif attr not in df.columns:
            facts[f"/{cls}/{name}/{attr}"] = UNCOMPARABLE
        else:
            facts[f"/{cls}/{name}/{attr}"] = df.at[name, attr]
    return facts


def _axis_facts(n, probe: dict) -> dict:
    out = {
        "/snapshots": lambda: _axis(n.snapshots),
        "/snapshot_weightings": lambda: _weights(n.snapshot_weightings),
        "/investment_periods": lambda: _periods(n),
        "/investment_period_weightings": lambda: _weighted_periods(n),
    }
    return {path: out[path]() for path in probe["keys"]}


def _weight_facts(n, probe: dict) -> dict:
    df = getattr(n, probe["frame"])
    facts: dict = {}
    for path, label, col in probe["cells"]:
        try:
            value = df.at[label, col]
        except KeyError:  # the frame's own "no such label"
            facts[path] = _ABSENT
        else:
            facts[path] = _num(value)
    return facts


_FACTS = {"rows": _row_facts, "axis": _axis_facts, "weights": _weight_facts}


# ── the plans: what the request means, before the call ──────────────────────


def _plan(want, before, probe, noop=None) -> dict:
    return {"want": want, "before": before, "probe": probe, "noop": noop}


def _create(n, cls, name, attrs) -> dict:
    if not isinstance(name, str) or not name:
        raise _Unusable("create")
    if not isinstance(attrs, dict):
        raise _Unusable("attrs")
    try:
        df = outcomes._static(n, cls)
    except KeyError as exc:
        raise _Unusable("class") from exc
    path = f"/{cls}/{name}"
    want = {path: True}
    probe = {"present": [(cls, name)], "cells": []}
    for attr, value in attrs.items():
        want[f"{path}/{attr}"] = outcomes._coerce(df, cls, attr, value)
        probe["cells"].append((cls, name, attr))
    before = {k: _ABSENT for k in want}
    before[path] = name in df.index
    if name in df.index:  # a refused create over a row leaves its cells as they were
        for attr in attrs:
            if attr in df.columns:
                before[f"{path}/{attr}"] = df.at[name, attr]
    return _plan(
        want,
        before,
        {"kind": "rows", **probe},
        "already_present" if name in df.index else None,
    )


def _plan_create_component(n, args: dict) -> dict:
    return _create(n, args.get("component_class"), args.get("name"), args.get("attrs"))


def _plan_create_carrier(n, args: dict) -> dict:
    # The tool leaves a None argument out; sent as None it coerces to the
    # column default a new row already has, so it is read the same either way.
    attrs = {
        key: args[key] for key in ("color", "co2_emissions", "nice_name") if key in args
    }
    return _create(n, "Carrier", args.get("name"), attrs)


def _target(name, attrs: dict, new_name):
    """The row name an update leaves the row under, as `update_component` reads it."""
    target = name
    if new_name:
        if "name" in attrs and attrs["name"] != new_name:
            raise _Unusable("two new names")
        target = new_name
    elif "name" in attrs:
        target = attrs["name"]
    if not isinstance(target, str) or not target.strip():
        raise _Unusable("new name")
    return target


def _plan_update_component(n, args: dict) -> dict:
    cls, name = args.get("component_class"), args.get("name")
    attrs = args.get("attrs") or {}
    if not isinstance(attrs, dict):
        raise _Unusable("attrs")
    target = _target(name, attrs, args.get("new_name"))
    try:
        df = outcomes._static(n, cls)
    except KeyError as exc:
        raise _Unusable("class") from exc
    renamed = target != name
    cells = {k: v for k, v in attrs.items() if k != "name"}
    want: dict = {}
    before: dict = {}
    present: list = []
    if renamed:
        present = [(cls, name), (cls, target)]
        want = {f"/{cls}/{name}": False, f"/{cls}/{target}": True}
        before = {
            f"/{cls}/{name}": name in df.index,
            f"/{cls}/{target}": target in df.index,
        }
    for attr, value in cells.items():
        path = f"/{cls}/{target}/{attr}"
        want[path] = outcomes._coerce(df, cls, attr, value, name)
        before[path] = (
            _ABSENT
            if target not in df.index
            else df.at[target, attr]
            if attr in df.columns
            else UNCOMPARABLE
        )
    noop = None
    if name not in df.index:
        noop = "not_present_before"
    elif renamed and target in df.index:
        noop = "name_taken"
    elif not renamed and not cells:
        noop = "nothing_requested"
    probe = {
        "kind": "rows",
        "present": present,
        "cells": [(cls, target, attr) for attr in cells],
    }
    return _plan(want, before, probe, noop)


def _attached(n, bus: str) -> list[tuple[str, str]]:
    """(class, name) of every row the cascade removes with the bus."""
    rows = []
    for cls, cols in _ON_TWO_BUSES:
        df = outcomes._static(n, cls)
        for name in df.index[df[cols[0]].eq(bus) | df[cols[1]].eq(bus)]:
            rows.append((cls, str(name)))
    for cls in _ON_ONE_BUS:
        df = outcomes._static(n, cls)
        rows += [(cls, str(name)) for name in df.index[df["bus"].eq(bus)]]
    return rows


def _plan_cascade_delete_bus(n, args: dict) -> dict:
    name = args.get("name")
    if not isinstance(name, str) or not name:
        raise _Unusable("bus")
    present = name in n.buses.index
    rows = [("Bus", name), *_attached(n, name)]
    want = {f"/{cls}/{nm}": False for cls, nm in rows}
    before = {f"/{cls}/{nm}": cls != "Bus" or present for cls, nm in rows}
    probe = {"kind": "rows", "present": rows, "cells": []}
    return _plan(want, before, probe, None if present else "not_present_before")


def _plan_set_snapshots(n, args: dict) -> dict:
    sns, hours = _requested_axis(
        args.get("start"), args.get("end"), args.get("freq", "h")
    )
    if len(sns) == 0:  # the route refuses an empty index
        raise _Unusable("empty range")
    columns = sorted(str(c) for c in n.snapshot_weightings)
    want = {
        "/snapshots": ("flat", len(sns), _sha(sns)),
        "/snapshot_weightings": tuple(
            (c, float(hours.min()), float(hours.max())) for c in columns
        ),
    }
    probe = {"kind": "axis", "keys": list(want)}
    return _plan(want, _axis_facts(n, probe), probe)


def _plan_set_multi_period(n, args: dict) -> dict:
    periods = _period_list(args.get("periods"))
    if not periods or len(set(periods)) != len(periods):
        raise _Unusable("periods")
    block, _ = _requested_axis(
        args.get("operational_from"), args.get("operational_to"), args.get("freq", "h")
    )
    if len(block) == 0:
        raise _Unusable("empty range")
    run = (len(block), _sha(block))
    want = {
        "/snapshots": ("multi", tuple((p, *run) for p in sorted(periods))),
        "/investment_periods": tuple(sorted(periods)),
        "/investment_period_weightings": tuple(sorted(periods)),
    }
    probe = {"kind": "axis", "keys": list(want)}
    return _plan(want, _axis_facts(n, probe), probe)


def _plan_set_investment_periods(n, args: dict) -> dict:
    periods = tuple(sorted(set(_period_list(args.get("periods")))))
    want = {"/investment_periods": periods}
    if periods:  # emptying the list leaves the old weighting rows in the frame
        want["/investment_period_weightings"] = periods
    probe = {"kind": "axis", "keys": list(want)}
    return _plan(want, _axis_facts(n, probe), probe)


def _snapshot_labels(df) -> dict:
    """Request key -> row label, as the route resolves a key (a flat axis: its
    ISO text; a multi-period one: `period|ISO`; both: a position)."""
    import pandas as pd

    labels = {}
    multi = isinstance(df.index, pd.MultiIndex)
    for label in df.index:
        if multi:
            period, stamp = label
            labels[f"{period}|{stamp.isoformat()}"] = label
        else:
            labels[label.isoformat() if hasattr(label, "isoformat") else str(label)] = (
                label
            )
    return labels


def _plan_set_snapshot_weightings(n, args: dict) -> dict:
    df = n.snapshot_weightings
    updates = args.get("updates")
    if not isinstance(updates, dict):
        raise _Unusable("updates")
    labels = _snapshot_labels(df)
    want: dict = {}
    cells: dict = {}
    for key, values in updates.items():
        if not isinstance(values, dict):
            continue
        if key in labels:
            label = labels[key]
        else:
            try:
                label = df.index[int(key)]
            except (TypeError, ValueError, IndexError) as exc:
                raise _Unusable("snapshot key") from exc
        text = _label_text(label)
        for col, raw in values.items():
            if col in df.columns:
                path = f"/snapshot_weightings/{text}/{col}"
                want[path] = _weight(raw)
                cells[path] = (path, label, col)
    return _weights_plan(n, "snapshot_weightings", want, cells)


def _label_text(label) -> str:
    if isinstance(label, tuple):
        return f"{label[0]}|{label[1].isoformat()}"
    return label.isoformat() if hasattr(label, "isoformat") else str(label)


def _weights_plan(n, frame: str, want: dict, cells: dict) -> dict:
    probe = {"kind": "weights", "frame": frame, "cells": list(cells.values())}
    before = _weight_facts(n, probe)
    return _plan(want, before, probe, None if want else "nothing_requested")


def _plan_set_period_weightings(n, args: dict) -> dict:
    df = n.investment_period_weightings
    updates = args.get("updates")
    if not isinstance(updates, dict):
        raise _Unusable("updates")
    want: dict = {}
    cells: dict = {}
    for key, values in updates.items():
        if not isinstance(values, dict):
            continue
        try:
            period = int(key)
        except (TypeError, ValueError) as exc:
            raise _Unusable("period key") from exc
        if period not in df.index:
            raise _Unusable("unknown period")
        for col in ("years", "objective"):
            if col in values:
                path = f"/investment_period_weightings/{period}/{col}"
                want[path] = _weight(values[col])
                cells[path] = (path, period, col)
    return _weights_plan(n, "investment_period_weightings", want, cells)


_PLANS = {
    CREATE_COMPONENT: _plan_create_component,
    CREATE_CARRIER: _plan_create_carrier,
    UPDATE_COMPONENT: _plan_update_component,
    CASCADE_DELETE_BUS: _plan_cascade_delete_bus,
    SET_SNAPSHOTS: _plan_set_snapshots,
    SET_MULTI_PERIOD: _plan_set_multi_period,
    SET_INVESTMENT_PERIODS: _plan_set_investment_periods,
    SET_SNAPSHOT_WEIGHTINGS: _plan_set_snapshot_weightings,
    SET_PERIOD_WEIGHTINGS: _plan_set_period_weightings,
}


# ── note and read ───────────────────────────────────────────────────────────


def note(tool: str, args: dict) -> dict:
    """The request's expectation and the facts before the call, taken under the
    PyPSA lock after the edit counter's bump (so a later bump is another writer)."""
    from services import dirty_state
    from services.pypsa_service import PyPSAService

    try:
        ctx = PyPSAService.get_active_context()
        with _held([PyPSAService.get_lock()]):
            plan = _PLANS[tool](ctx.network, args or {})
            revision = dirty_state.revision(ctx)
    except (
        _Unusable,
        _Unreadable,
    ):  # a busy lock is not waited for: the write refuses on its own
        return {"tool": tool, "error": True}
    except Exception:  # noqa: BLE001 - no note reads uncertain later
        logger.warning("network edit read-back: no note for %s", tool, exc_info=True)
        return {"tool": tool, "error": True}
    return {"tool": tool, "ctx": ctx, "revision": revision, **plan}


def read(note_: dict | None) -> dict:
    """An independent read of the facts the note names; never the handler's JSON."""
    if not note_ or note_.get("error"):
        return {"error": "no_note"}
    from services import dirty_state
    from services.pypsa_service import PyPSAService

    try:
        ctx = PyPSAService.get_active_context()
        if ctx is not note_["ctx"]:
            return {"error": "other_context"}
        with _held([PyPSAService.get_lock()]):
            start = dirty_state.revision(ctx)
            facts = _FACTS[note_["probe"]["kind"]](ctx.network, note_["probe"])
            end = dirty_state.revision(ctx)
    except _Unreadable:
        return {"error": "unreadable"}
    except Exception:  # noqa: BLE001 - an unreadable network reads uncertain
        logger.warning("network edit read-back failed", exc_info=True)
        return {"error": "readback_failed"}
    return {"revision_start": start, "revision_end": end, "facts": facts}


# ── classify ────────────────────────────────────────────────────────────────


def _eq(want, got) -> bool | None:
    """True/False, or None when the two cannot be compared."""
    if got is _ABSENT or want is _ABSENT:
        return got is want
    if want is UNCOMPARABLE or got is UNCOMPARABLE:
        return None
    if isinstance(want, tuple):
        return want == got
    return outcomes._same(want, got)


def _unchanged(note_: dict, read_: dict) -> bool:
    return all(
        _eq(note_["before"][k], read_["facts"].get(k, _ABSENT)) is True
        for k in note_["want"]
    )


def _gate(note_, read_) -> dict | None:
    """The verdicts that need no comparison, or None."""
    if not note_ or note_.get("error"):
        return {"outcome": "uncertain", "reason": "no_submission"}
    if not isinstance(read_, dict) or "error" in read_:
        return {"outcome": "uncertain", "reason": "readback_failed"}
    if (
        read_.get("revision_start") != note_["revision"]
        or read_.get("revision_end") != note_["revision"]
    ):
        return {"outcome": "uncertain", "reason": "revision_moved"}
    return None


def _classify(note_: dict | None, read_: dict | None) -> dict:
    early = _gate(note_, read_)
    if early:
        return early
    if note_["noop"]:  # the request asks for nothing the call could have done
        return {"outcome": "failed", "reason": note_["noop"]}
    verdicts = {
        k: _eq(e, read_["facts"].get(k, _ABSENT)) for k, e in note_["want"].items()
    }
    counts = {
        "requested": len(verdicts),
        "done": sum(v is True for v in verdicts.values()),
        "not_done": sum(v is False for v in verdicts.values()),
        "unknown": sum(v is None for v in verdicts.values()),
    }
    paths = [k for k, v in verdicts.items() if v is not True][:_MAX_PATHS]

    def out(outcome, reason=None):
        return {
            "outcome": outcome,
            "reason": reason,
            "counts": counts,
            "paths_not_done": paths,
        }

    if counts["unknown"]:
        return out("uncertain", "not_comparable")
    if not counts["not_done"]:
        return out("completed")
    # `failed` needs every judged fact as it was: a fact that already read as
    # requested before the call does not make the call a partial success.
    if _unchanged(note_, read_):
        return out("failed")
    if counts["done"]:
        return out("partial", "not_as_requested")
    return out("uncertain", "not_as_requested")


def classify(note_: dict | None, read_: dict | None) -> dict:
    """Pure: completed / partial / failed / uncertain for one call. Never raises."""
    try:
        return _classify(note_, read_)
    except Exception:  # noqa: BLE001 - an outcome is always returned
        logger.warning("network edit read-back: cannot judge", exc_info=True)
        return {"outcome": "uncertain", "reason": "readback_failed"}


def project(note_: dict | None) -> dict:
    return classify(note_, read(note_))


def project_raised(note_: dict | None) -> dict:
    """A call whose handler raised: failed only when every judged fact is as it was."""
    read_ = read(note_)
    early = _gate(note_, read_)
    if early:
        return early
    try:
        same = _unchanged(note_, read_)
    except Exception:  # noqa: BLE001 - an outcome is always returned
        logger.warning("network edit read-back: cannot judge", exc_info=True)
        return {"outcome": "uncertain", "reason": "readback_failed"}
    if same:
        return {"outcome": "failed", "reason": None}
    return {"outcome": "uncertain", "reason": "changed_before_error"}
