"""
EMT pack judgment tools (GC-30b): read the stored judgment of a campus run's
EMT pack, and judge a bundle's pack again on the results it holds.

Dispatchers: `services/chat_dispatchers/emt_judgment.py`. Uploading the result
files stays a `binary-transfer` limitation (no tool).
"""

from __future__ import annotations

from harness.catalogue_base import _SERVICE_CALL, _t  # noqa: F401  (_SERVICE_CALL kept for symmetry)

TOOLS = [
    _t(
        "campus_get_emt_judgment",
        "The latest campus run's stored EMT pack judgment of a capacity-expansion "
        "(hub) project, as the GC-30 panel shows it: the read-back of the engineer's "
        "EMT results against the study. Returns {header, cases (per case: its "
        "status and evidence, as the read-back wrote them), status_counts, the "
        "bundle judged and when, stale (the judgment no longer matches the pack it "
        "names), run_stale (the campus was edited since the run)}. When stale or "
        "run_stale is true, say so before quoting a status. It reports what the "
        "stored judgment says; it is not a compliance certificate. 409 for a "
        "project of another kind or an unreadable judgment. Safety: read.",
        {"project_id": {"type": "string"}},
        ["project_id"],
    ),
    _t(
        "campus_rejudge_emt_pack",
        "Judge one handoff bundle's EMT pack again on the result files it already "
        "holds (as the GC-30 panel's Judge again button does) and replace the stored "
        "judgment; read it with campus_get_emt_judgment. bundle is the bundle "
        "name the study lists. Results the engineer uploads cannot be sent through "
        "chat: tell the user to upload them in the panel. 409 when the project is "
        "locked by someone else or of another kind. Safety: write.",
        {
            "project_id": {"type": "string"},
            "bundle": {"type": "string", "minLength": 1, "maxLength": 200},
        },
        ["project_id", "bundle"],
    ),
]

ORDER = 2026120401

ROUTES = {
    "campus_get_emt_judgment": [("GET", "/api/campus-electrical/{name}/judgment")],
    "campus_rejudge_emt_pack": [
        ("POST", "/api/campus-electrical/{name}/psse/{bundle}/emt/judge")
    ],
}

# The judgment is written under the project directory, not the live network.
NON_NETWORK_WRITES = frozenset({"campus_rejudge_emt_pack"})

EFFECTS = {"campus_rejudge_emt_pack": "unverified"}
