"""Checked copilot charts (checked-results S10): drawn from a checked answer's
evidence only, and bound to that answer.

A chart may draw only per-snapshot series the request's evidence `raw` holds,
over the evidence window, every value as stored (no resampling). Loading % is
the branch profile's own `utilisation_series`. A requested series the evidence
does not hold is listed as not drawn, with a plain reason; nothing is fetched
from the live network. The evidence is re-checked at render time (the solve
must still match its inputs and no AC power flow may have overwritten the LP);
an outdated chart is refused, not drawn. The PNG carries the same footer as the
answer card, and its manifest names the evidence and its source hash, which
`assurance_artifacts.verify_chart` re-checks on download.
"""

from __future__ import annotations

import hashlib
import io
import math
import threading

MAX_SERIES = 8
MAX_POINTS = 1200  # one per pixel column at the rendered width; never decimated
_LOCK = threading.Lock()
POWER = "MW per snapshot (not energy-weighted)"
# Plain titles for the "Not drawn" list; codes stay in the receipt.
REASONS = {
    "not_in_evidence": "Not part of this answer's checked evidence",
    "missing_values": "Some values in the window are missing",
    "outdated_evidence": "The solve no longer matches its inputs",
    "too_many_points": "Too many snapshots to draw every value",
    "draft_not_checked": "The answer could not be checked",
    "render_failed": "The chart could not be saved",
    "current_run_only": "Charts are drawn from the current run's evidence only",
    "other_project": "The checked evidence belongs to another project",
    # assistant-assurance 10, S2: a MIP's bus prices are not marginal prices.
    "mip_duals_not_marginal": "An integer (MIP) solve has no marginal prices",
    "unsupported_stochastic_run": "Stochastic (scenario) runs are not checked",
}
# AA-05 S5b: the metric identity the dataset carries. A chart stored before
# them has neither key and is compared without both (B2).
IDENTITY_KEYS = ("metrics", "warnings")


def _window(index, scope):
    if "start" not in scope:
        return 0, len(index) - 1
    import pandas as pd

    return (index.index(pd.Timestamp(scope["start"]).isoformat()),
            index.index(pd.Timestamp(scope["end"]).isoformat()))


def _branch(raw, entity):
    matches = [b for b in raw.get("branches", {}).values() if b.get("name") == entity]
    return matches[0] if len(matches) == 1 else None


def series_table(record, window=None):
    """{series: (unit, label, values over the full index) or None}, and the index, for
    the evidence's profile. Values are the evidence's own, untouched; derived
    loading is computed over the window only (outside it is None)."""
    from harness import branch_calculations

    scope, raw = record["request_scope"], record["raw"]
    profile, entity = scope["profile"], scope["entity_id"]
    if profile == "generator-dispatch/1":
        gen = (raw.get("generators") or {}).get(entity) or raw
        return gen["index"], {"p": ("MW", POWER, gen["inputs"]["p"])}
    if profile == "storage-unit-dispatch/1":
        unit = raw["storage_unit"]
        inputs = unit["inputs"]
        return unit["index"], {
            "p_store": ("MW", POWER, inputs["p_store"]),
            "p_dispatch": ("MW", POWER, inputs["p_dispatch"]),
            "state_of_charge": ("MWh", "MWh stored at each snapshot", inputs["state_of_charge"]),
        }
    if profile == "bus-price/1":
        return raw["index"], {"marginal_price": ("EUR/MWh", "EUR/MWh per snapshot", raw["price"])}
    if profile in ("branch-loading/1", "branch-loading/2"):
        branch = _branch(raw, entity)
        if branch is None:
            return raw["index"], {}
        a, b = window if window is not None else (0, len(raw["index"]) - 1)
        series = branch_calculations.utilisation_series(branch, a, b)
        loading = None if series is None else [None] * a + [100 * u for u in series[1]] + [None] * (
            len(raw["index"]) - 1 - b)
        return raw["index"], {
            "p0": ("MW", POWER, branch["p0"]),
            "p1": ("MW", POWER, branch["p1"]),
            "loading": ("%", "% of rating x s_max_pu per snapshot"
                        + (" (rating assumed)" if branch.get("rating_assumed") else ""), loading),
        }
    return raw.get("index") or [], {}


def identity(record):
    """One entry per evidence slot (AA-05 S5b, A4.6), read from the sealed
    record only (B1): an answered metric names its fact's formula_id and unit;
    one not answered names its reason, with formula_id and unit None."""
    facts = {f["metric"]: f for f in record["facts"]}
    out = []
    for slot in record["slots"]:
        fact = facts.get(slot["metric"]) if slot["disposition"] == "answered" else None
        entry = {"metric": slot["metric"], "disposition": slot["disposition"],
                 "formula_id": None if fact is None else fact["formula_id"],
                 "unit": None if fact is None else fact["unit"]}
        if fact is None:
            entry["reason"] = slot["reason"]
        out.append(entry)
    return out


def dataset(record, requested):
    """The drawn dataset and a slot per requested series."""
    from harness.calculations import slot_warnings

    index, _ = series_table(record)
    a, b = _window(index, record["request_scope"])
    _, table = series_table(record, (a, b))
    window = index[a: b + 1]
    drawn, slots = {}, []
    for name in requested:
        entry = table.get(name)
        values = None if entry is None or entry[2] is None else entry[2][a: b + 1]
        if entry is None:
            reason = "not_in_evidence"
        elif values is None or any(v is None or not math.isfinite(v) for v in values):
            reason = "missing_values"
        elif len(values) > MAX_POINTS:
            reason = "too_many_points"
        else:
            drawn[name] = (entry[0], entry[1], list(values))
            slots.append({"series": name, "disposition": "drawn", "unit": entry[0]})
            continue
        slots.append({"series": name, "disposition": "not_drawn", "reason": reason, "title": REASONS[reason]})
    data = {"index": list(window), "columns": list(drawn), "values": [drawn[c][2] for c in drawn],
            "units": {c: drawn[c][0] for c in drawn}, "axis_labels": {c: drawn[c][1] for c in drawn},
            "metrics": identity(record), "warnings": slot_warnings(record["slots"])}
    return data, slots, {"start": window[0] if window else None, "end": window[-1] if window else None,
                         "snapshots": len(window)}


def readable(start, end):
    """"1 Jan 2026, 00:00–23:00", or both dates when the window spans days."""
    import pandas as pd

    try:
        a, b = pd.Timestamp(start), pd.Timestamp(end)
    except (TypeError, ValueError):
        return f"{start} to {end}"
    day = lambda t: f"{t.day} {t:%b %Y}"  # noqa: E731
    return f"{day(a)}, {a:%H:%M}–{b:%H:%M}" if day(a) == day(b) else f"{day(a)}, {a:%H:%M} – {day(b)}, {b:%H:%M}"


def readable_stamp(stamp):
    """"21 Oct 2026, 04:20 UTC" for an ISO time in UTC."""
    import pandas as pd

    t = pd.Timestamp(stamp)
    return f"{t.day} {t:%b %Y}, {t:%H:%M} UTC"


def caption(slots, window, entity=None):
    lines = [f"Chart drawn from checked evidence · {sum(s['disposition'] == 'drawn' for s in slots)} series · "
             f"{readable(window['start'], window['end'])}"]
    # A chart is one entity's: name it, so "loading" is not left to guess.
    named = lambda s: f"{entity} {s['series'].replace('_', ' ')}" if entity else s["series"].replace("_", " ")  # noqa: E731
    lines += [f"Not drawn: {named(s)} — {s['title']}" for s in slots if s["disposition"] != "drawn"]
    return lines


def refused(requested, reason):
    return {"status": "not_drawn", "reason": reason, "title": REASONS[reason],
            "series": [{"series": s, "disposition": "not_drawn", "reason": reason, "title": REASONS[reason]}
                       for s in requested]}


def render(ctx, record, requested):
    """The receipt's chart block: the bound download, or why nothing was drawn."""
    from harness import profile_common as common
    from services import assistant_tools, chat_tools
    from services.assurance_artifacts import canonical_sha256

    requested = list(dict.fromkeys(requested))[:MAX_SERIES]
    if not common.lp_outputs_live(ctx):  # the evidence is re-checked at render time
        return refused(requested, "outdated_evidence")
    project, root, _owner = assistant_tools._project()
    if record["project_id"] != str(project.id):  # K1: before any drawing or write
        return refused(requested, "other_project")
    limit = (record.get("raw") or {}).get("solve_limit")
    if record["request_scope"]["profile"] == "bus-price/1" and limit:
        return refused(requested, limit)  # never draw a MIP's 0.0 as a price (GK B 65 B1)
    data, slots, window = dataset(record, requested)
    if not data["columns"]:
        return {"status": "not_drawn", "reason": "nothing_drawable", "title": "No requested series could be drawn",
                "series": slots}
    import datetime

    drawn_at = datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds")
    # The drawing is as of this solve; an image outlives its evidence and must say when.
    lines = caption(slots, window, record["request_scope"]["entity_id"]) + [f"Drawn {readable_stamp(drawn_at)} from checked evidence · evidence {record['evidence_id']}"]
    png = _draw(record, data, lines)
    byte_hash = hashlib.sha256(png).hexdigest()
    manifest = {
        "schema_version": 1, "project_id": str(project.id), "source_kind": "checked_evidence",
        "evidence_id": record["evidence_id"], "source_sha256": record["source_sha256"],
        "profile": record["request_scope"]["profile"], "entity_id": record["request_scope"]["entity_id"],
        "requested": requested, "window": window, "series": slots, "caption": lines,
        "owner_id": record["owner_id"], "drawn_at": drawn_at,
        "dataset": data, "dataset_sha256": canonical_sha256(data),
        "render_spec": {"kind": "line", "points": "every snapshot as stored", "caption": lines},
        "artifact_sha256": byte_hash,
    }
    if "definition_hash" in record:  # AA-10 S7: the definitions it was checked under
        manifest["definition_hash"] = record["definition_hash"]
    manifest["render_spec_sha256"] = canonical_sha256(manifest["render_spec"])
    provenance = {"manifest": manifest}
    sidecar = root / "assistant_artifacts" / (byte_hash[:16] + ".json")
    assistant_tools.tasks._save(sidecar, provenance)
    try:
        artifact = chat_tools._save_agent_export(
            png, f"checked_{record['request_scope']['entity_id'][:80]}.png", "image/png",
            assurance_sha256=canonical_sha256(provenance))
    except BaseException:
        sidecar.unlink(missing_ok=True)  # a refused save leaves no provenance for a file that never existed
        raise
    return {"status": "drawn", "file_id": artifact["file_id"], "filename": artifact["filename"],
            "download_url": artifact["download_url"], "png_sha256": byte_hash,
            "evidence_id": record["evidence_id"], "window": window, "series": slots, "caption": lines}


def for_answer(ctx, scope, record):
    """The receipt's chart block for a checked answer: drawn from the current run's
    evidence, or why not. A failure to draw never fails the answer itself."""
    requested = list(dict.fromkeys(scope["chart"]))[:MAX_SERIES]
    if record is None:
        return refused(requested, "draft_not_checked")
    if scope.get("retain") or scope.get("evidence_id"):
        return refused(requested, "current_run_only")
    try:
        return render(ctx, record, requested)
    except Exception:  # noqa: BLE001 -- the answer stands; the chart says it was not saved
        return refused(requested, "render_failed")


def _draw(record, data, lines):
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    units = list(dict.fromkeys(data["units"].values()))
    with _LOCK:
        figure = Figure(figsize=(10, 2.6 * len(units) + 1.2), dpi=120)
        FigureCanvasAgg(figure)
        axes = figure.subplots(len(units), 1, squeeze=False)[:, 0]
        x = list(range(len(data["index"])))
        for axis, unit in zip(axes, units):
            for name, values in zip(data["columns"], data["values"]):
                if data["units"][name] == unit:
                    # Every stored value is a marker; the line only joins them.
                    axis.plot(x, values, label=name.replace("_", " "), marker="o", markersize=3, linewidth=1)
                    label = data["axis_labels"][name]
            axis.set_ylabel(label, fontsize=8)
            axis.legend(fontsize=8)
        # Snapshot times on the axis: at most eight labelled ticks, each a real snapshot.
        import pandas as pd

        step = max(1, math.ceil(len(x) / 8))
        ticks = x[::step]
        try:
            labels = [f"{pd.Timestamp(data['index'][i]).day} {pd.Timestamp(data['index'][i]):%b %H:%M}" for i in ticks]
        except (TypeError, ValueError):
            labels = [str(data["index"][i]) for i in ticks]
        for axis in axes:
            axis.set_xticks(ticks)
        axes[-1].set_xticklabels(labels, fontsize=7)
        axes[-1].set_xlabel("Snapshot", fontsize=8)
        scope = record["request_scope"]
        axes[0].set_title(f"{scope['entity_id']} · {scope['profile'].split('/')[0].replace('-', ' ')}", fontsize=10)
        figure.text(0.01, 0.01, "\n".join(lines), fontsize=7, va="bottom", ha="left")
        figure.tight_layout(rect=(0, 0.04 + 0.025 * len(lines), 1, 1))
        buffer = io.BytesIO()
        figure.savefig(buffer, format="png")
    return buffer.getvalue()


EXPIRED_NOTE = "drawn {drawn_at}; its evidence has expired, so it was not re-verified now"
MISSING_NOTE = "drawn {drawn_at}; its evidence is no longer stored, so it was not re-verified now"


def verify(manifest):
    """"current" when a checked chart's dataset is still its evidence's, "expired"
    once that evidence has expired and "missing" when its file is gone (the chart then stands on its integrity hashes
    and says so), False on any mismatch. Current means: the evidence
    record's source hash and the series values, re-extracted, must match.

    The download route has already checked the reader's access to the project and
    the file's integrity hashes; the evidence is read by the manifest's owner and
    project, not the reader's identity (a project member may download). Once the
    evidence has expired, the chart's integrity hashes alone stand, as recorded
    when it was drawn from that evidence."""
    import json

    from services import assurance_records

    import time

    path = assurance_records._path(manifest["owner_id"], manifest["evidence_id"])
    if not path.exists():
        return "missing"
    try:
        record = assurance_records.unseal(
            json.loads(path.read_text(encoding="utf-8")), manifest["evidence_id"]
        )
    except (OSError, ValueError, KeyError, TypeError):
        return False
    if (record["record_kind"] != "evidence"
            or record["project_id"] != manifest["project_id"] or record["owner_id"] != manifest["owner_id"]
            or record["source_sha256"] != manifest["source_sha256"]):
        return False
    if record["expires_at"] <= time.time():
        return "expired"
    data, slots, window = dataset(record, manifest["requested"])
    if not any(k in manifest["dataset"] for k in IDENTITY_KEYS):  # drawn before S5b
        data = {k: v for k, v in data.items() if k not in IDENTITY_KEYS}
    same = data == manifest["dataset"] and slots == manifest["series"] and window == manifest["window"]
    return "current" if same else False
