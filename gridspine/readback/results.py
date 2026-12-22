"""Read-back of PowerFactory results against a HANDOFF BUNDLE (spec stage 6).

The bundle is the contract: it carries the load flow that was handed over
(`lf_bus.csv`, `lf_branch_flow.csv`, written by `handoff/bundle.py` when the
bundle was made), so a PowerFactory export is compared against exactly that —
nothing is re-solved here, and the comparison cannot drift from what the
engineer imported. The per-element checks and tolerances are `pf_compare`'s,
the phase-1 oracle (<1 % |Vm|, 0.5° angle; 1 % P floored at 1 MW, 5 Mvar Q).

Every outcome is a file in the bundle directory, like every other stage:
the uploads byte-for-byte (`pf_bus.csv`, `pf_branches.csv`), the per-element
tables (`readback_bus.csv`, `readback_branches.csv`) and the summary
(`readback.json`) the UI and the copilot read. Nothing is written until the
comparison has succeeded, so a bad export leaves an earlier read-back intact.

Engine cage: pandas on CSVs only — no pandapower behind this module.
"""
from __future__ import annotations

import dataclasses
import hashlib
import io
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from gridspine.readback.pf_compare import (
    BRANCH_KEY,
    BRANCH_VALUES,
    BUS_VALUES,
    check_pf_rows,
    compare_branch_flows,
    compare_lf,
    read_pf_csv,
)
from gridspine.schema.contracts import ContractError

READBACK_JSON = "readback.json"
PF_BUS_CSV = "pf_bus.csv"
PF_BRANCHES_CSV = "pf_branches.csv"
READBACK_BUS_CSV = "readback_bus.csv"
READBACK_BRANCHES_CSV = "readback_branches.csv"
#: Written by the PowerFactory (DGS) handoff next to its ``.dgs``: every DGS
#: name and the pandapower element it stands for (``handoff/dgs_writer.py``).
DGS_NAMES_CSV = "dgs_names.csv"
#: A PowerFactory branch export of a DGS network may key each row by the DGS
#: element name instead of the ``(from_bus, to_bus, ckt)`` triple.
DGS_BRANCH_COL = "branch_name"

#: The gate, named once so the summary and the figures quote the same numbers.
BUS_TOLERANCE = {"vm_rel_err": 0.01, "va_abs_err_deg": 0.5}
BRANCH_TOLERANCE = {"p_rel_err": 0.01, "q_abs_err_mvar": 5.0}

FIGURES = ("vm", "va", "branch_p", "branch_q")


@dataclasses.dataclass
class BundleLF:
    """The bundle's load flow in the shape `pf_compare` reads (`LFResult`'s
    attributes, without importing `static/`)."""

    converged: bool
    hour: int
    bus: pd.DataFrame
    branch_flow: pd.DataFrame


def load_bundle_lf(bundle_dir) -> BundleLF:
    bundle_dir = Path(bundle_dir)
    for name in ("manifest.json", "lf_bus.csv", "lf_branch_flow.csv"):
        if not (bundle_dir / name).is_file():
            raise ContractError(f"{bundle_dir} is not a complete handoff bundle: {name} missing")
    manifest = json.loads((bundle_dir / "manifest.json").read_text())
    bus = pd.read_csv(bundle_dir / "lf_bus.csv").set_index("bus")
    branch_flow = pd.read_csv(bundle_dir / "lf_branch_flow.csv", dtype={"ckt": str})
    return BundleLF(
        converged=bool(manifest.get("converged", False)),
        hour=int(manifest["hour"]),
        bus=bus,
        branch_flow=branch_flow,
    )


def _sha256(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _source(path) -> dict | None:
    if path is None:
        return None
    path = Path(path)
    return {"filename": path.name, "sha256": _sha256(path), "bytes": path.stat().st_size}


def _bus_summary(cmp: pd.DataFrame) -> dict:
    worst = (cmp["vm_rel_err"] / BUS_TOLERANCE["vm_rel_err"]).combine(
        cmp["va_abs_err_deg"] / BUS_TOLERANCE["va_abs_err_deg"], max
    ).fillna(np.inf)  # an element that cannot be judged is the worst one
    return {
        "n": int(len(cmp)),
        "n_ok": int(cmp["ok"].sum()),
        "max_vm_rel_err": float(cmp["vm_rel_err"].max()),
        "max_va_abs_err_deg": float(cmp["va_abs_err_deg"].max()),
        "worst": str(worst.idxmax()) if len(cmp) else None,  # empty: every bus not compared (DGS)
        "pass": bool(cmp["ok"].all()),
    }


def _branch_summary(cmp: pd.DataFrame) -> dict:
    worst = (cmp["p_rel_err"] / BRANCH_TOLERANCE["p_rel_err"]).combine(
        cmp["q_abs_err_mvar"] / BRANCH_TOLERANCE["q_abs_err_mvar"], max
    ).fillna(np.inf)
    return {
        "n": int(len(cmp)),
        "n_ok": int(cmp["ok"].sum()),
        "max_p_rel_err": float(cmp["p_rel_err"].max()),
        "max_q_abs_err_mvar": float(cmp["q_abs_err_mvar"].max()),
        "worst": [str(k) for k in worst.idxmax()] if len(cmp) else None,
        "pass": bool(cmp["ok"].all()),
    }


def dgs_name_map(names: pd.DataFrame) -> tuple[dict, dict]:
    """``(bus, branch)`` from a ``dgs_names.csv`` frame: DGS terminal name ->
    pandapower bus name, and DGS line/transformer name -> ``(from_bus,
    to_bus, ckt)``."""
    bus = names[names["pp_table"] == "bus"]
    br = names[names["pp_table"].isin(["line", "trafo"])]
    return (dict(zip(bus["dgs_name"].astype(str), bus["pp_name"].astype(str))),
            {str(r.dgs_name): (str(r.from_bus), str(r.to_bus), str(r.ckt)) for r in br.itertuples()})


def _unmapped(kind: str, names) -> ContractError:
    return ContractError(f"PowerFactory {kind} name(s) not in the DGS export: {sorted(map(str, names))}")


def _dgs_keyed(bundle_dir: Path, lf: BundleLF, bus_csv, branch_csv):
    """``(lf, bus, branch, not_compared)``: the two exports re-keyed from DGS
    names onto the bundle's load flow, as CSV buffers, and the load flow cut
    to the elements the export holds. Every element the DGS wrote but the
    export lacks is listed in ``not_compared`` (``{"bus": [...], "branches":
    [...]}``), never counted as a match. Without a DGS map: everything as
    given and ``not_compared`` None."""
    names_path = bundle_dir / DGS_NAMES_CSV
    if not names_path.is_file():
        return lf, bus_csv, branch_csv, None
    bus_map, branch_map = dgs_name_map(pd.read_csv(names_path, dtype=str, keep_default_na=False))
    pf = read_pf_csv(bus_csv, dtype={"bus_name": str})  # a DGS name like "001" stays text
    check_pf_rows(pf, ["bus_name"], BUS_VALUES, Path(bus_csv).name)
    bus = lf.bus
    if "bus_name" in pf.columns:
        key = pf["bus_name"].astype(str).str.strip()
        unknown = set(key) - set(bus_map)
        if unknown:
            raise _unmapped("bus", unknown)
        pf["bus_name"] = key.map(bus_map)
        bus = lf.bus[lf.bus.index.astype(str).isin(set(pf["bus_name"]))]
    not_compared = {"bus": sorted(map(str, set(lf.bus.index) - set(bus.index))), "branches": []}
    bus_buf = io.StringIO(pf.to_csv(index=False))
    if branch_csv is None:
        return dataclasses.replace(lf, bus=bus), bus_buf, None, not_compared
    br = read_pf_csv(branch_csv, dtype={DGS_BRANCH_COL: str, "ckt": str})
    check_pf_rows(br, [DGS_BRANCH_COL] if DGS_BRANCH_COL in br.columns else BRANCH_KEY, BRANCH_VALUES,
                  Path(branch_csv).name)
    flow = lf.branch_flow
    if DGS_BRANCH_COL in br.columns:
        key = br.pop(DGS_BRANCH_COL).astype(str).str.strip()
        unknown = set(key) - set(branch_map)
        if unknown:
            raise _unmapped("branch", unknown)
        triples = key.map(branch_map)
        for k, col in enumerate(("from_bus", "to_bus", "ckt")):
            br[col] = [t[k] for t in triples]
        given = set(triples)
        keys = list(zip(flow["from_bus"].astype(str), flow["to_bus"].astype(str), flow["ckt"].astype(str)))
        present = [k in given for k in keys]
        not_compared["branches"] = sorted([list(k) for k, p in zip(keys, present) if not p])
        flow = flow[present]
    return dataclasses.replace(lf, bus=bus, branch_flow=flow), bus_buf, io.StringIO(br.to_csv(index=False)), not_compared


def read_back(bundle_dir, bus_csv, branch_csv=None) -> dict:
    """Compare a PowerFactory export with the bundle's load flow and record it.

    `bus_csv` is required (the phase-1 gate); `branch_csv` is optional — when
    absent the branches are NOT judged and the summary says so (`None`), rather
    than passing by default. The overall `pass` is the AND of what was judged.
    Raises `ContractError` — and writes nothing — when the bundle's load flow
    did not converge, a column is missing, a compared value is blank or not a
    finite number, an element is listed twice, or the element sets disagree.

    A PowerFactory (DGS) bundle carries ``dgs_names.csv``: the export's
    ``bus_name`` is then the DGS terminal name, and a branch row may name its
    DGS element in ``branch_name`` instead of the triple. Both are re-keyed
    onto the load flow first; a name the DGS never wrote is refused. An
    element the DGS wrote but the export lacks is listed under
    ``not_compared`` and fails the overall ``pass``: it is never a match.
    """
    bundle_dir = Path(bundle_dir)
    lf = load_bundle_lf(bundle_dir)
    lf, bus_in, branch_in, not_compared = _dgs_keyed(bundle_dir, lf, bus_csv, branch_csv)
    bus_cmp = compare_lf(lf, bus_in, vm_tol=BUS_TOLERANCE["vm_rel_err"], va_tol_deg=BUS_TOLERANCE["va_abs_err_deg"])
    branch_cmp = (
        compare_branch_flows(lf, branch_in, p_tol=BRANCH_TOLERANCE["p_rel_err"],
                             q_tol_mvar=BRANCH_TOLERANCE["q_abs_err_mvar"])
        if branch_csv is not None else None
    )

    # Comparison done: now, and only now, write. Uploads first, byte-for-byte,
    # so the summary's hashes describe files that are actually there.
    (bundle_dir / PF_BUS_CSV).write_bytes(Path(bus_csv).read_bytes())
    bus_cmp.to_csv(bundle_dir / READBACK_BUS_CSV, index_label="bus")
    if branch_cmp is not None:
        (bundle_dir / PF_BRANCHES_CSV).write_bytes(Path(branch_csv).read_bytes())
        branch_cmp.to_csv(bundle_dir / READBACK_BRANCHES_CSV)
    else:
        for name in (PF_BRANCHES_CSV, READBACK_BRANCHES_CSV):
            (bundle_dir / name).unlink(missing_ok=True)      # an older branch read-back no longer applies

    bus = _bus_summary(bus_cmp)
    branches = _branch_summary(branch_cmp) if branch_cmp is not None else None
    summary = {
        "hour": lf.hour,
        "pass": bool(bus["pass"] and (branches is None or branches["pass"])),
        "bus": bus,
        "branches": branches,
        "tolerances": {"bus": BUS_TOLERANCE, "branches": BRANCH_TOLERANCE},
        "sources": {"bus_csv": _source(bus_csv), "branch_csv": _source(branch_csv)},
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    if not_compared is not None:  # a DGS bundle: what PowerFactory did not export is listed, and blocks a pass
        summary["not_compared"] = not_compared
        summary["pass"] = bool(summary["pass"] and not (not_compared["bus"] or not_compared["branches"]))
    (bundle_dir / READBACK_JSON).write_text(json.dumps(summary, indent=2))
    return summary


def readback_summary(bundle_dir) -> dict | None:
    path = Path(bundle_dir) / READBACK_JSON
    return json.loads(path.read_text()) if path.is_file() else None


def _rows(cmp: pd.DataFrame, pp_col: str, pf_col: str, err_col: str, label, hour: int) -> list:
    """The figure's rows. A value that is no finite number cannot be drawn or
    sent, so the figure is refused naming the element (a read-back recorded
    before blanks were refused, or a bus the load flow itself left blank)."""
    for col in (pp_col, pf_col, err_col):
        bad = np.flatnonzero(~np.isfinite(cmp[col].astype(float)))
        if bad.size:
            fix = ": upload the PowerFactory results again with every value filled in" if col == pf_col else ""
            raise ContractError(f"the read-back of hour {hour} has no {col} for {label(cmp.index[bad[0]])}{fix}")
    return [
        {"element": label(idx), "pandapower": float(r[pp_col]), "powerfactory": float(r[pf_col]),
         "err": float(r[err_col]), "ok": bool(r["ok"])}
        for idx, r in cmp.iterrows()
    ]


def readback_figure(bundle_dir, name: str) -> dict:
    """One comparison as DATA — both sides per element, the error and the
    verdict — for the UI to draw and the copilot to read. `name` is one of
    `FIGURES`; a bundle with no read-back answers `available: False`."""
    if name not in FIGURES:
        raise ContractError(f"unknown figure {name!r}; one of {', '.join(FIGURES)}")
    bundle_dir = Path(bundle_dir)
    hour = int(json.loads((bundle_dir / "manifest.json").read_text())["hour"])
    summary = readback_summary(bundle_dir)
    if summary is None:
        return {"available": False, "name": name, "hour": hour,
                "reason": f"no PowerFactory results uploaded for hour {hour} yet"}
    if name in ("vm", "va"):
        cmp = pd.read_csv(bundle_dir / READBACK_BUS_CSV).set_index("bus")
        col, tol_key = ("vm_pu", "vm_rel_err") if name == "vm" else ("va_degree", "va_abs_err_deg")
        rows = _rows(cmp, f"{col}_pp", f"{col}_pf", tol_key, str, hour)
        tolerance = {tol_key: BUS_TOLERANCE[tol_key]}
    else:
        if not (bundle_dir / READBACK_BRANCHES_CSV).is_file():
            return {"available": False, "name": name, "hour": hour,
                    "reason": f"no PowerFactory branch export uploaded for hour {hour}"}
        cmp = pd.read_csv(bundle_dir / READBACK_BRANCHES_CSV, dtype={"ckt": str}).set_index(["from_bus", "to_bus", "ckt"])
        col, tol_key = ("p_from_mw", "p_rel_err") if name == "branch_p" else ("q_from_mvar", "q_abs_err_mvar")
        rows = _rows(cmp, f"{col}_pp", f"{col}_pf", tol_key, lambda k: f"{k[0]}→{k[1]} ({k[2]})", hour)
        tolerance = {tol_key: BRANCH_TOLERANCE[tol_key]}
    return {"available": True, "name": name, "hour": hour, "tolerance": tolerance, "rows": rows}
