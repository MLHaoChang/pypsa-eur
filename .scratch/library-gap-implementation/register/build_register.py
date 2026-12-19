# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
LG-01: build the source/field/consumer/rights/status register and the native inventory.

Standard library only. Reads files already in the repository; no network, no database,
no new runtime service. Output is stable: sorted keys, sorted lists, no timestamps, the
audited master SHA is an argument. Re-running on identical inputs gives identical bytes.

    python3 build_register.py --root <repo> --master <sha> --out <dir> --inventory <file> [--check]

`--check` rebuilds in memory and exits 1 when a committed file differs (a changed source
edition or pack shows up as a diff, never silently).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
from pathlib import Path

LIB = "pypsa-gui/backend/services/library"
PACKS = f"{LIB}/defaults_pack/versions"
REF = f"{LIB}/reference_data/eu-dea-2026-08.json"
COMMON = f"{LIB}/common_items"
RESEARCH = ".scratch/gridspine-library-eu/source-register.json"
CLEAR = ".scratch/gridspine-library-research/terms/clearances.json"
CAMPUS = "gridspine/templates/data/campus_assets.yaml"

# Consumer status, weakest to strongest. Tracked per source-to-consumer link, never merged.
LADDER = (
    "missing",
    "benchmark_only",
    "partial",
    "reference_available",
    "approved_apply",
    "calibrated",
)

REFRESH_POLICY = (
    "On a new edition: inspect it, diff fields/basis/rights against the pinned edition, review, "
    "publish a new immutable version. Saved projects keep their pinned version and hash; "
    "nothing is re-pinned automatically."
)


class RegisterError(ValueError):
    pass


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def jload(root: Path, rel: str):
    return json.loads((root / rel).read_text("utf-8"))


def rows(root: Path, rel: str) -> list[dict]:
    with (root / rel).open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


# Hand-written consumer links. Each anchor must resolve (file exists, symbol present) or the
# build fails, so a renamed consumer cannot leave a stale claim. `status` is a LADDER value.
LINKS: list[dict] = [
    {
        "source": "DEA-POWER",
        "status": "reference_available",
        "file": f"{LIB}/europe_reference.py",
        "symbol": "load_europe_technology_reference",
        "tests": ["pypsa-gui/backend/tests/test_library_europe_reference.py"],
        "note": "24 explicit technology/year snapshots (wind, PV, electrolysis); read-only, no interpolation.",
    },
    {
        "source": "DEA-POWER",
        "status": "approved_apply",
        "file": f"{LIB}/reference_apply.py",
        "symbol": "def plan(",
        "tests": ["pypsa-gui/backend/tests/test_library_reference_apply.py"],
        "note": "Owner-approved write of one reference into a chosen asset via network_library_reference (preview, then apply, stamped provenance).",
    },
    {
        "source": "DEA-FUELS",
        "status": "reference_available",
        "file": f"{LIB}/europe_reference.py",
        "symbol": "load_europe_technology_reference",
        "tests": ["pypsa-gui/backend/tests/test_library_europe_reference.py"],
        "note": "100 MW AEC/PEM electrolysis snapshots.",
    },
    {
        "source": "DEA-FUELS",
        "status": "approved_apply",
        "file": f"{LIB}/reference_apply.py",
        "symbol": "def plan(",
        "tests": ["pypsa-gui/backend/tests/test_library_reference_apply.py"],
        "note": "Same apply path as DEA-POWER.",
    },
    {
        "source": "TECHNOLOGY-DATA",
        "status": "approved_apply",
        "file": f"{LIB}/defaults_pack/loader.py",
        "symbol": "class PackValue",
        "tests": ["pypsa-gui/backend/tests/test_library_defaults_pack.py"],
        "note": "Seeds a new study's assumptions ledger (technology-data v0.14.0 rows); rows flagged illustrative are not cited values.",
    },
    {
        "source": "NL-TSO",
        "status": "partial",
        "file": f"{LIB}/common.py",
        "symbol": "PINNED",
        "tests": ["pypsa-gui/backend/tests/test_library_common_tariff.py"],
        "note": "Both TenneT 2026 records declare unsupported_fields (weighted monthly peak not modelled); billing is incomplete by design.",
    },
    {
        "source": "IE-RESS",
        "status": "benchmark_only",
        "file": f"{COMMON}/contract/eu-cfd.json",
        "symbol": "EirGrid RESS",
        "tests": ["pypsa-gui/backend/tests/test_library_common_contracts.py"],
        "note": "Cited only as a value range inside an authored illustrative CfD template; no source value is imported.",
    },
    {
        "source": "NBS-109",
        "status": "approved_apply",
        "file": "gridspine/static/cable_r.py",
        "symbol": "ALPHA20",
        "tests": ["tests/gridspine/test_cable_r_lg05.py"],
        "note": "LG-05 PR2: the one cleared value alpha20 = 0.00403/degC (Table 1, EC-H19) converts a library cable's 20 degC R to its 90 degC operating R; fault paths keep 20 degC (owner decision LG05-NBS109).",
    },
]
# Sources the research register does not list, shipped as native consumers.
EXTRA_SOURCES = [
    {
        "source_id": "ENTSOE-DA",
        "title": "ENTSO-E Transparency Platform day-ahead prices (document A44)",
        "rights": {
            "record": "user_token_terms",
            "evidence": "pypsa-gui/backend/services/market_prices.py (module docstring: user's own token, no redistribution)",
        },
        "admission": "user_scoped",
        "aliases": [],
        "links": [
            {
                "status": "partial",
                "file": "pypsa-gui/backend/services/market_prices.py",
                "symbol": "def check_request(",
                "tests": [
                    "pypsa-gui/backend/tests/test_market_prices.py",
                    "pypsa-gui/backend/tests/test_price_products.py",
                ],
                "note": "One zone, one complete UTC year per fetch; lands in the user's Library. Not a common default. With native=true (LG-11) the published resolution is kept (a coarser source period's price is held per finer interval, never averaged; the source segments are stated) and an LG-03 manifest is bound; the user's own token, nothing shipped.",
            }
        ],
    },
    {
        "source_id": "CAISO-OASIS-LMP",
        "title": "CAISO OASIS locational marginal prices, DAM (PRC_LMP) and RTM (PRC_INTVL_LMP)",
        "rights": {
            "record": "LG11-CAISO-CLEAR",
            "evidence": "owner decision LG11-CAISO-CLEAR (2026-12-19): user-scoped only; the user downloads under their own access, no CAISO value ships (pypsa-gui/backend/services/caiso_oasis.py module docstring)",
        },
        "admission": "user_scoped",
        "aliases": [],
        "links": [
            {
                "status": "partial",
                "file": "pypsa-gui/backend/services/caiso_oasis.py",
                "symbol": "def parse_lmp(",
                "tests": ["pypsa-gui/backend/tests/test_caiso_oasis.py"],
                "note": "User-scoped (LG11-CAISO-CLEAR): the user downloads their own OASIS LMP file and adds it from the Library browser (the CAISO OASIS prices panel on the workspace Library page) through POST .../market-prices/caiso-oasis; the app makes no CAISO request, no CAISO value ships, fixtures are synthetic. The column layout is pinned from OASIS spec v5.1.2 and unverified against a real file. DAM binds as day_ahead, RTM as other.",
            }
        ],
    },
    {
        "source_id": "NL-DSO-LIANDER-2026-MS",
        "title": "ACM Tarievenblad Liander elektriciteit 2026, MS rows 58-61",
        "clearance_keys": ["NL-LIANDER-2026-MS"],
        "rights": {
            "record": "common",
            "dated": "2026-12-19",
            "clearance_keys": ["NL-LIANDER-2026-MS"],
            "scope": {
                "cleared_rows": [
                    "2a Tarieven!58",
                    "2a Tarieven!59",
                    "2a Tarieven!60",
                    "2a Tarieven!61",
                ],
                "uncleared_row_count": 25,
                "uncleared_applied": False,
                "source_file": "tarievenblad-liander-elektriciteit-2026.xlsx",
                "source_sha256": "ca4e597803361026d5ebef0970a4b0614698540af387cfd84a99a75c190c03b6",
                "review": ".scratch/library-gap-implementation/research/lg08-eu-tariff-pilot.md",
            },
        },
        "admission": "common_shipped_partial",
        "aliases": [],
        "links": [
            {
                "status": "approved_apply",
                "file": f"{LIB}/common.py",
                "symbol": "nl-liander-2026-ms",
                "tests": ["pypsa-gui/backend/tests/test_library_common_tariff.py"],
                "note": "Complete network-tariff bill for Liander MS (contracted 136-2000 kW); scope limited to the four cleared rows. Eligibility is data only; enforcement is a follow-up issue.",
            }
        ],
    },
    {
        "source_id": "CAMPUS-ASSETS-2026-10-12",
        "title": "Campus asset reference costs (adopted 2026-10-12 proposal)",
        "rights": {
            "record": "in_repo_adoption",
            "evidence": CAMPUS
            + " header; pinned by pack manifest campus_reference_costs",
        },
        "admission": "common_shipped",
        "aliases": [],
        "links": [
            {
                "status": "approved_apply",
                "file": CAMPUS,
                "symbol": "Reference costs",
                "tests": [
                    "pypsa-gui/backend/tests/test_library_defaults_pack_campus_reference.py"
                ],
                "note": "Transcribed into pack rows from 2026-10-23; the YAML hash is pinned in the manifest.",
            }
        ],
    },
    {
        "source_id": "NREL-EULP-COMSTOCK-2025R3",
        "title": "NREL/DOE End-Use Load Profiles, ComStock 2025 Release 3 (AMY 2018), Massachusetts medium offices",
        "rights": {
            "record": "common",
            "evidence": "owner decision LG14-COMSTOCK (2026-12-19): .scratch/library-gap-implementation/lg14/SOURCE.md (release citation.txt and manifest.json state CC-BY-4.0; owner decision LG14-COMSTOCK, 2026-12-19, one cohort, attribution as in the sidecar)",
        },
        "admission": "common_shipped",
        "aliases": [],
        "links": [
            {
                "status": "reference_available",
                "file": "pypsa-gui/backend/services/profile_gen/load_archetypes.py",
                "symbol": "def _set_info(",
                "tests": ["pypsa-gui/backend/tests/test_profile_gen_load_comstock.py"],
                "note": "Five modelled month x daytype x hour shapes (electricity total, cooling, heating, other; natural gas) for one cohort, via the library archetype. Modelled, not meter data; clock inferred; not a new profile kind.",
            }
        ],
    },
]


def _anchor(root: Path, link: dict) -> None:
    f = root / link["file"]
    if not f.is_file():
        raise RegisterError(f"anchor file missing: {link['file']}")
    if link["symbol"] not in f.read_text("utf-8"):
        raise RegisterError(f"anchor symbol {link['symbol']!r} not in {link['file']}")
    for t in link["tests"]:
        if not (root / t).is_file():
            raise RegisterError(f"anchor test missing: {t}")
    if link["status"] not in LADDER:
        raise RegisterError(f"unknown status {link['status']!r}")


def inventory(root: Path, master: str) -> dict:
    versions = sorted(p.name for p in (root / PACKS).iterdir() if p.is_dir())
    generic = [v for v in versions if "+" not in v]
    latest = generic[-1]
    pack_rows = []
    regions = {}
    for v in versions:
        manifest = jload(root, f"{PACKS}/{v}/manifest.json")
        vals = rows(root, f"{PACKS}/{v}/values.csv")
        entry = {
            "version": v,
            "region": manifest.get("region"),
            "values_rows": len(vals),
            "technologies": len({r["technology"] for r in vals}),
        }
        pack_rows.append(entry)
        if "+" in v:
            cells = root / PACKS / v / "source_cells.csv"
            regions.setdefault(manifest["region"], []).append(
                {
                    "version": v,
                    "base": manifest["base_version"],
                    "currency": manifest["currency"],
                    "values_rows": len(vals),
                    "source_cells_rows": len(
                        rows(root, f"{PACKS}/{v}/source_cells.csv")
                    )
                    if cells.is_file()
                    else 0,
                }
            )
    latest_rows = rows(root, f"{PACKS}/{latest}/values.csv")
    counts: dict[str, int] = {}
    for r in latest_rows:
        k = "illustrative" if r["illustrative"] == "true" else "cited"
        counts[k] = counts.get(k, 0) + 1
    ref = jload(root, REF)
    common = sorted(
        p.relative_to(root / COMMON).as_posix()
        for p in (root / COMMON).glob("*/*.json")
    )
    return {
        "master": master,
        "latest_generic_version": latest,
        "cost_rows": len(latest_rows),
        "technologies": sorted({r["technology"] for r in latest_rows}),
        "tariffs": len(jload(root, f"{PACKS}/{latest}/tariffs.json")["tariffs"]),
        "load_profiles": sorted(
            p["id"]
            for p in jload(root, f"{PACKS}/{latest}/manifest.json")["load_profiles"]
        ),
        "regions": {
            k: sorted(v, key=lambda x: x["version"]) for k, v in sorted(regions.items())
        },
        "reference_snapshots": len(ref["entries"]),
        "cost_row_sources": dict(sorted(counts.items())),
        "pack_versions": pack_rows,
        "common_items": common,
        "research_register_records": len(jload(root, RESEARCH)["records"]),
        "clearance_keys": len(jload(root, CLEAR)["clearances"]),
        "units_note": "cost_rows/technologies/cost_row_sources count the latest generic version's values.csv rows; "
        "regions[*].values_rows counts a regional version's own rows; reference_snapshots counts entries, not files.",
    }


def _check_unique(
    ids: list[str], aliases: dict[str, list[str]]
) -> dict[str, list[str]]:
    """
    Reject duplicate source ids, an alias equal to a source id, and a repeated alias on one source.

    One #491 alias may legitimately cover several sources (one terms record for FR-DSO and
    FR-TSO); that is returned as a shared alias and its units are never summed.
    """
    if len(set(ids)) != len(ids):
        dup = sorted({i for i in ids if ids.count(i) > 1})
        raise RegisterError(f"duplicate source id {dup}")
    owners: dict[str, list[str]] = {}
    for sid, al in aliases.items():
        if len(set(al)) != len(al):
            raise RegisterError(f"source {sid!r} repeats an alias")
        for a in al:
            if a in ids:
                raise RegisterError(f"alias {a!r} of {sid!r} is also a source id")
            owners.setdefault(a, []).append(sid)
    return {a: sorted(o) for a, o in sorted(owners.items()) if len(o) > 1}


def _regional_admission(src: dict) -> str:
    """Admitted only on a dated owner clearance, a stated licence and open_verified redistribution."""
    cleared = bool(re.match(r"\d{4}-\d{2}-\d{2}", src.get("owner_clearance") or ""))
    if (
        cleared
        and src.get("licence")
        and src.get("redistribution_status") == "open_verified"
    ):
        return "common_shipped"
    return "shipped_rights_gap"


def _hash_pins(root: Path) -> dict:
    pins = {}
    text = (root / f"{LIB}/common.py").read_text("utf-8")
    for kind, name, h in re.findall(r'\("(\w+)", "([\w-]+)"\): "([0-9a-f]{64})"', text):
        pins[f"{kind}/{name}"] = h
    return pins


def build(root: Path, master: str) -> tuple[dict, dict]:
    research = jload(root, RESEARCH)["records"]
    clear = jload(root, CLEAR)["clearances"]
    ref = jload(root, REF)
    ids = [r["source_id"] for r in research]
    aliases = {r["source_id"]: sorted(r.get("prior_source_ids", [])) for r in research}
    shared = _check_unique(
        ids + [e["source_id"] for e in EXTRA_SOURCES],
        {**aliases, **{e["source_id"]: e["aliases"] for e in EXTRA_SOURCES}},
    )

    for link in LINKS:
        if link["source"] not in ids:
            raise RegisterError(f"link names unknown source {link['source']!r}")
        _anchor(root, link)
    for e in EXTRA_SOURCES:
        for link in e["links"]:
            _anchor(root, link)

    sources = []
    used_clear: set[str] = set()
    for r in research:
        sid = r["source_id"]
        cleared = [k for k in [sid, *aliases[sid]] if k in clear]
        used_clear.update(cleared)
        c = clear[cleared[0]]["owner_clearance"] if cleared else None
        links = [
            dict(l, anchor=f"{l['file']}::{l['symbol']}")
            for l in LINKS
            if l["source"] == sid
        ]
        links = [
            {k: v for k, v in l.items() if k not in ("source", "file", "symbol")}
            for l in links
        ]
        best = max((LADDER.index(l["status"]) for l in links), default=0)
        admitted = bool(c) and c["decision"] == "common" and best > 0
        sources.append(
            {
                "source_id": sid,
                "title": r["title"],
                "origin": RESEARCH,
                "aliases": aliases[sid],
                "alias_origin": "prior_source_ids in source-register.json (PR #491 catalogue keys)",
                "regions": sorted(r.get("regions", [])),
                "rights": {
                    "record": c["decision"] if c else None,
                    "dated": c["date"] if c else None,
                    "clearance_keys": cleared,
                    "scope": c.get("scope") if c else None,
                    "stated": r["rights_status"],
                },
                "links": links,
                "best_consumer_status": LADDER[best],
                "admission": (
                    "common_shipped_partial"
                    if (c or {}).get("scope")
                    else "common_shipped"
                )
                if admitted
                else (
                    "shipped_rights_gap"
                    if best >= LADDER.index("approved_apply")
                    else "research_only"
                ),
                "refresh": REFRESH_POLICY,
            }
        )
    for e in EXTRA_SOURCES:
        used_clear.update(e.get("clearance_keys", []))
        links = [
            {
                "status": l["status"],
                "anchor": f"{l['file']}::{l['symbol']}",
                "tests": l["tests"],
                "note": l["note"],
            }
            for l in e["links"]
        ]
        sources.append(
            {
                "source_id": e["source_id"],
                "title": e["title"],
                "origin": "native",
                "aliases": e["aliases"],
                "alias_origin": None,
                "regions": [],
                "rights": dict(e["rights"], stated=None),
                "links": links,
                "best_consumer_status": max(
                    (l["status"] for l in links), key=LADDER.index
                ),
                "admission": e["admission"],
                "refresh": REFRESH_POLICY,
            }
        )

    shipped = []
    for kind_dir in sorted((root / COMMON).iterdir()):
        for p in sorted(kind_dir.glob("*.json")):
            doc = json.loads(p.read_text("utf-8"))
            payload, meta = doc["payload"], doc.get("meta", {})
            unsupported = payload.get("unsupported_fields") or []
            shipped.append(
                {
                    "item": f"{kind_dir.name}/{p.stem}",
                    "pinned_hash": _hash_pins(root).get(f"{kind_dir.name}/{p.stem}"),
                    "meta_source": meta.get("source"),
                    "source_sha256": meta.get("source_sha256"),
                    "completeness": "partial"
                    if unsupported
                    else (
                        "illustrative"
                        if meta.get("source") == "illustrative"
                        else "complete"
                    ),
                    "unsupported_fields": len(unsupported),
                }
            )
    regional = []
    for p in sorted((root / PACKS).glob("*+*/manifest.json")):
        m = json.loads(p.read_text("utf-8"))
        for s in m["sources"]:
            regional.append(
                {
                    "source_id": s["source_id"],
                    "pack_version": m["version"],
                    "region": m["region"],
                    "sha256": s["sha256"],
                    "licence": s["licence"],
                    "owner_clearance": s["owner_clearance"],
                    "redistribution_status": s["redistribution_status"],
                    "consumer_status": "approved_apply",
                    "admission": _regional_admission(s),
                    "anchor": f"{LIB}/defaults_pack/loader.py::class PackValue",
                }
            )
    snapshots = [
        {"source": k, "sha256": v["sha256"], "url": v["url"]}
        for k, v in sorted(ref["sources"].items())
    ]

    orphan = sorted(set(clear) - used_clear)
    partial = {
        x["source_id"]: x["rights"]["scope"]
        for x in sources
        if x["admission"] == "common_shipped_partial"
    }
    gaps = [
        x["source_id"]
        for x in sorted(sources, key=lambda s: s["source_id"])
        if x["admission"] == "shipped_rights_gap"
        or (
            x["admission"] == "common_shipped_partial"
            # A scope may state that no native consumer applies the uncleared rows: no open item.
            and x["rights"]["scope"].get("uncleared_applied", True)
        )
    ] + [
        f"{r['source_id']}@{r['pack_version']}"
        for r in regional
        if r["admission"] == "shipped_rights_gap"
    ]
    register = {
        "audited_master": master,
        "ladder": list(LADDER),
        "ladder_note": "Tracked per link, never summed. 'calibrated' is never assigned here: software tests are not independent domain calibration.",
        "refresh_policy": REFRESH_POLICY,
        "alias_note": "PR #491 keys appear only as aliases (prior_source_ids). No PR #524 identifier exists on master; none is invented. Counts are never summed across the two.",
        "shared_aliases": shared,
        "sources": sorted(sources, key=lambda s: s["source_id"]),
        "regional_sources": regional,
        "reference_snapshot_sources": snapshots,
        "common_items": shipped,
        "clearances_without_a_research_record": orphan,
        "reconciliation_items": [
            {
                "id": f"LG01-R{n}",
                "source_id": g,
                "finding": (
                    f"The owner clearance is limited to {len(partial[g]['cleared_rows'])} rows; "
                    f"{partial[g]['uncleared_row_count']} rows a native consumer applies stay uncleared "
                    f"(see {partial[g]['review']}). Resolution (clear them, or mark them assumed) is the owner's call."
                    if g in partial
                    else "A native consumer applies this source but no owner clearance is recorded under its id or aliases; "
                    "the register does not call it admitted. Resolution (clear it, or record where its rights are cleared) is the owner's call."
                ),
            }
            for n, g in enumerate(gaps, 1)
        ],
        "template_and_study_pins": "per-project pins are runtime data written by services/library/bundle_pins.py; not inventoried as shipped files.",
        "inputs": {p: sha256(root / p) for p in [RESEARCH, CLEAR, REF, CAMPUS]},
    }
    return register, inventory(root, master)


def detect_update(register: dict, observed: list[dict]) -> list[dict]:
    """Record update candidates. Never changes the register or any pinned hash."""
    known = {s["source_id"]: s for s in register["sources"]}
    out = []
    for o in observed:
        if o["source_id"] not in known:
            raise RegisterError(
                f"observed edition for unknown source {o['source_id']!r}"
            )
        out.append(
            {
                "source_id": o["source_id"],
                "observed_edition": o["edition"],
                "observed_sha256": o["sha256"],
                "status": "update_candidate",
                "action": REFRESH_POLICY,
            }
        )
    return sorted(out, key=lambda c: (c["source_id"], c["observed_edition"]))


def dump(obj) -> str:
    return json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=".")
    ap.add_argument("--master", required=True)
    ap.add_argument(
        "--out", required=True, help="directory for source-consumer-register.json"
    )
    ap.add_argument("--inventory", required=True, help="path of native-inventory.json")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    reg, inv = build(Path(a.root), a.master)
    files = {
        Path(a.out) / "source-consumer-register.json": dump(reg),
        Path(a.inventory): dump(inv),
    }
    bad = []
    for p, text in files.items():
        name = p.name
        if a.check:
            if not p.is_file() or p.read_text("utf-8") != text:
                bad.append(name)
        else:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, "utf-8")
            print(name, hashlib.sha256(text.encode()).hexdigest())
    if bad:
        print("stale:", *bad, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
