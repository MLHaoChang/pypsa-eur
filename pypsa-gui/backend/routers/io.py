from __future__ import annotations

import csv
import io
import json
import logging
import pathlib
import re
import tempfile
import zipfile
from typing import NamedTuple

from db.models import Session as SessionRow
from db.session import get_db
from deps import current_session
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from models.schemas import CsvImportSummary, ExcelImportSummary, ImportSummary, MatpowerImportSummary
from services import active_project, assumed_rating, change_log_service
from services.asset_schema import ranges
from services.network_read import ctx_read
from services.period_utils import active_assets
from sqlalchemy.orm import Session as DBSession
from services.pypsa_service import PyPSAService, refuse_unreadable
from services.upload_guard import read_capped, safe_extract
from starlette.responses import StreamingResponse

logger = logging.getLogger(__name__)

router = APIRouter()

BASE_DIR = pathlib.Path(__file__).parent.parent
#: What the exported file leaves out, ``{class: rows}`` as JSON (the page says it beside the download).
NOT_CARRIED_HEADER = "X-Not-Carried"
#: The one snapshot that a MATPOWER case holds, as JSON (`_matpower_hour`).
SNAPSHOT_HEADER = "X-Exported-Snapshot"


def _build_summary(n, flagged: dict | None = None) -> ImportSummary:
    """The import's counts, plus ``flagged`` (``ranges.import_flags`` of the
    candidate, taken before it is installed) when given."""
    return ImportSummary(
        **(flagged or {}),
        buses=len(n.buses),
        generators=len(n.generators),
        lines=len(n.lines),
        links=len(n.links),
        storage_units=len(n.storage_units),
        stores=len(n.stores),
        loads=len(n.loads),
        transformers=len(n.transformers),
        snapshots=len(n.snapshots),
    )


# ── Exports ───────────────────────────────────────────────────────────────────

# Each export is split into a `_*_bytes()/_*_text()` generator (materialises the
# file content + audit-logs) and a thin route that wraps it in a StreamingResponse.
# The chat-tool layer calls the generator directly so it can persist the bytes as
# a downloadable `agent_export` artifact — a StreamingResponse can't be returned
# as a chat-tool result (json.dumps stringifies it to "<StreamingResponse ...>").


# The meta entry of an exported network file whose results are not those of its inputs.
OUT_OF_DATE_KEY = "out_of_date"
OUT_OF_DATE_TEXT = ("Out of date: the inputs changed after this run. The results in this file are the earlier "
                    "run's and do not match its inputs.")
# The same file where only the app's way to solve this project changed (`solve_rules`), with the page's words.
RULES_OUT_OF_DATE_TEXT = ("Out of date: the app now solves this project more accurately. The results in this file are "
                          "the earlier run's. Run it again.")


def _out_of_date() -> str | None:
    """What an exported file says of its results: the optimisation's own verdict now, None while they are
    current, absent, or came with the project and were never compared. An edit made here counts too where the
    solve recorded nothing to compare with (`kept_run_stale`). Call it inside the export's `ctx_read`: it reads
    the network too, and must judge the state the file holds."""
    from services.provenance_graph import runs

    ctx = PyPSAService.get_active_context()
    read = runs.read(ctx, cached=True)
    if read.dispatch == "none":
        return None
    verdict = runs.results_verdicts(read)["optimisation"]
    if verdict.broken and all(b.dst == "input:solve_rules" for b in verdict.broken):
        return RULES_OUT_OF_DATE_TEXT
    if verdict.state == "stale" or runs.kept_run_stale(ctx):
        return OUT_OF_DATE_TEXT
    return f"Out of date: {runs.ISLAND_UNRECORDED}." if read.island_unrecorded else None


def _said(meta: str, text: str | None) -> str:
    """A file's meta (JSON) with the sentence set, or gone (a file imported with one may be current now)."""
    held = {k: v for k, v in json.loads(meta or "{}").items() if k != OUT_OF_DATE_KEY}
    return json.dumps({**held, OUT_OF_DATE_KEY: text} if text else held)


def _say_in_netcdf(path, text: str | None) -> None:
    """The sentence in the exported file alone: the project's own network never holds it."""
    import netCDF4

    with PyPSAService.get_netcdf_io_lock(), netCDF4.Dataset(str(path), "a") as ds:
        ds.setncattr("meta", _said(getattr(ds, "meta", ""), text))


def _dump_netcdf(n, path) -> None:
    with PyPSAService.get_netcdf_io_lock():
        PyPSAService.export_network_to_netcdf(n, path)


def _csv_folder(n, folder: str) -> str:
    n.export_to_csv_folder(folder)
    return folder


def _export_netcdf_bytes() -> bytes:
    with tempfile.NamedTemporaryFile(suffix=".nc", delete=False) as f:
        tmp = pathlib.Path(f.name)
    # AA 39: read through the context's write epoch, so an export never
    # captures a chat write that is then rolled back.
    text = ctx_read(PyPSAService.get_active_context(), lambda n: (_dump_netcdf(n, tmp), _out_of_date())[1])
    _say_in_netcdf(tmp, text)
    data = tmp.read_bytes()
    tmp.unlink(missing_ok=True)
    change_log_service.log("export", "Network", "network.nc", "Exported network as NetCDF (.nc)")
    return data


@router.get("/export/netcdf")
def export_netcdf():
    return StreamingResponse(
        io.BytesIO(_export_netcdf_bytes()),
        media_type="application/x-netcdf",
        headers={"Content-Disposition": "attachment; filename=network.nc"},
    )


# EXPORT-INJECT-1: a spreadsheet runs a cell starting with one of these as a
# formula (OWASP CSV injection). A string cell gets a leading single quote; a
# number, negative ones included, stays a number.
_FORMULA_TRIGGERS = ("=", "+", "-", "@", "\t", "\r")


def _is_number(text: str) -> bool:
    try:
        float(text)
    except ValueError:
        return False
    return True


def _escape_formula(value):
    if isinstance(value, str) and value.startswith(_FORMULA_TRIGGERS) and not _is_number(value):
        return "'" + value
    return value


def _unescape_formula(value):
    """The GUI's own imports undo `_escape_formula`, so an export round-trips."""
    if isinstance(value, str) and value.startswith("'") and _escape_formula(value[1:]) != value[1:]:
        return value[1:]
    return value


def _map_csv_folder(folder, fn) -> None:
    for f in pathlib.Path(folder).rglob("*.csv"):
        with f.open(newline="", encoding="utf-8") as fh:
            rows = [[fn(cell) for cell in row] for row in csv.reader(fh)]
        with f.open("w", newline="", encoding="utf-8") as fh:
            csv.writer(fh, lineterminator="\n").writerows(rows)


def _map_xlsx_strings(path, fn, data_only: bool = False) -> None:
    """Apply `fn` to every text cell; a formula cell counts as text, so a
    formula the export would have written becomes an escaped string. An
    import passes `data_only`: a workbook saved by Excel keeps each formula's
    cached value, as PyPSA's own reader would see it."""
    import openpyxl
    wb = openpyxl.load_workbook(str(path), data_only=data_only)
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                if cell.data_type in ("s", "f") and isinstance(cell.value, str):
                    new = fn(cell.value)
                    if new != cell.value or cell.data_type == "f":
                        cell.value = new
                        cell.data_type = "s"
    wb.save(str(path))


def _export_csv_zip_bytes() -> bytes:
    buf = io.BytesIO()
    with tempfile.TemporaryDirectory() as tmpdir:
        # AA 39: read through the context's write epoch, into a fresh folder
        # per attempt so a discarded read leaves no file behind; the zip after.
        out, text = ctx_read(PyPSAService.get_active_context(),
                             lambda n: (_csv_folder(n, tempfile.mkdtemp(dir=tmpdir)), _out_of_date()))
        _map_csv_folder(out, _escape_formula)
        meta = pathlib.Path(out, "meta.json")
        meta.write_text(_said(meta.read_text() if meta.is_file() else "", text))
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for f in pathlib.Path(out).rglob("*"):
                if f.is_file():
                    zf.write(f, f.relative_to(out))
    change_log_service.log("export", "Network", "network_csv.zip", "Exported network as CSV (zip)")
    return buf.getvalue()


@router.get("/export/csv")
def export_csv():
    return StreamingResponse(
        io.BytesIO(_export_csv_zip_bytes()),
        media_type="application/zip",
        headers={"Content-Disposition": "attachment; filename=network_csv.zip"},
    )


def _write_excel(n, tmp: pathlib.Path) -> None:
    """Write the escaped workbook for `n` to `tmp` (CPU-bound; see `_export_excel_bytes`)."""
    n = assumed_rating.with_the_number(n)  # a sheet that a person may edit
    try:
        # PyPSA appends when the path already exists. An empty mktemp file
        # is not a workbook; let its writer create the file instead.
        tmp.unlink(missing_ok=True)
        n.export_to_excel(str(tmp))
    except AttributeError:
        # Fallback: write each component DataFrame as a sheet
        import openpyxl
        wb = openpyxl.Workbook()
        wb.remove(wb.active)
        for cname in ["buses", "carriers", "generators", "lines", "links",
                       "storage_units", "stores", "loads", "transformers"]:
            df = getattr(n, cname, None)
            if df is not None and not df.empty:
                ws = wb.create_sheet(cname[:31])
                rows = df.reset_index().values.tolist()
                ws.append(list(df.reset_index().columns))
                for row in rows:
                    ws.append(row)
        wb.save(str(tmp))
    _map_xlsx_strings(tmp, _escape_formula)


EXCEL_EXPORT_SECONDS = 540.0  # under the client's 10 min per-call timeout


def _excel_child(nc_path: str, tmp: str, conn) -> None:
    """The `spawn` child: load the network the parent saved and write the workbook."""
    try:
        import pypsa

        _write_excel(pypsa.Network(nc_path), pathlib.Path(tmp))
        conn.send(None)
    except BaseException as exc:  # logged by the parent; the client gets a plain sentence
        conn.send(f"{type(exc).__name__}: {exc}")
    finally:
        conn.close()


def _export_excel_bytes() -> bytes:
    """The network as .xlsx. An hourly year is ~30 s of pure-Python work: it runs in a
    `spawn` child so it does not hold the GIL against other requests (a concurrent
    CSV export took 21 s instead of 2 s when it ran in a thread). The parent hands the
    child a .nc file and waits at most `EXCEL_EXPORT_SECONDS`."""
    import multiprocessing

    with tempfile.TemporaryDirectory(prefix="excel-export-") as d:
        nc, tmp = str(pathlib.Path(d) / "network.nc"), str(pathlib.Path(d) / "network.xlsx")
        # AA 39: only the .nc dump and its verdict read the network; the child works on the file.
        text = ctx_read(PyPSAService.get_active_context(), lambda n: (_dump_netcdf(n, nc), _out_of_date())[1])
        _say_in_netcdf(nc, text)
        spawn = multiprocessing.get_context("spawn")
        recv, send = spawn.Pipe(duplex=False)
        child = spawn.Process(target=_excel_child, args=(nc, tmp, send), daemon=True, name="excel-export")
        child.start()
        send.close()
        err = None
        try:
            if not recv.poll(EXCEL_EXPORT_SECONDS):
                raise HTTPException(500, {
                    "error_kind": "excel_export_timeout",
                    "message": f"The Excel export did not finish within {EXCEL_EXPORT_SECONDS:g} s and was stopped. "
                               "Try the CSV or NetCDF export, or shorten the snapshot range.",
                    "budget_seconds": EXCEL_EXPORT_SECONDS,
                })
            try:
                err = recv.recv()
            except (EOFError, OSError):
                err = "the export process stopped without a result"
        finally:
            recv.close()
            if child.is_alive():
                child.kill()
            child.join(5)
        if err:
            logging.getLogger(__name__).error("Excel export failed: %s", err)
            raise HTTPException(500, {
                "error_kind": "excel_export_failed",
                "message": "The network could not be written to Excel. Try the CSV or NetCDF export instead.",
            })
        data = pathlib.Path(tmp).read_bytes()
    change_log_service.log("export", "Network", "network.xlsx", "Exported network as Excel (.xlsx)")
    return data


@router.get("/export/excel")
def export_excel():
    # A plain `def` route runs on the threadpool; the write itself is in a child process.
    data = _export_excel_bytes()
    return StreamingResponse(
        io.BytesIO(data),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=network.xlsx"},
    )


def _export_matpower(snapshot: str | None = None, period: int | None = None) -> tuple[str, dict[str, int], dict]:
    """The file, what it leaves out and the snapshot it holds, of one state of the network."""

    def read(n):
        at, hour = _matpower_hour(n, snapshot, period)
        n = _at_chosen_sizes(n, at)
        hour |= _sizes_said(n)
        text, left_out = _matpower_text(n, at), _matpower_left_out(n)
        return text, left_out, hour, _unrated(n)

    # AA 39: the whole read goes through the context's write epoch.
    text, left_out, hour, unrated = ctx_read(PyPSAService.get_active_context(), read)
    change_log_service.log("export", "Network", "network.m", "Exported network as MATPOWER (.m)"
                           + (f". Not limited in the file, since their rating is 0: {_names(unrated)}"
                              if unrated else ""))
    return text, left_out, hour


#: The parts a solve may size that the case holds, with the column of the size.
_SIZED = (("Generator", "p_nom"), ("Line", "s_nom"), ("Transformer", "s_nom"))


def _chosen(n, cls: str, size: str):
    """The sizes that a solve chose for the ``cls`` it may size."""
    table = n.static(cls)
    return table.loc[table[f"{size}_extendable"].astype(bool), f"{size}_opt"].astype(float)


class _Sizes(NamedTuple):
    """What a solve chose, by class, for the period of a case."""

    built: dict  # {class: sizes}
    not_built: dict[str, list[str]]
    entered_ohms: list[str]  # the lines whose impedance does not follow their size


def _at_chosen_sizes(n, at):
    """``n`` as its solve built it by the snapshot ``at``, on a copy that shares the time series: the sizes, a branch's
    impedance at its size, and switched off what was not built, since a rating of 0 is no limit in the format. ``n``
    itself where nothing is sized, or where no run is up to date: sizes of an earlier run never leave in the file."""
    import numpy as np

    from routers.results import _dispatch_ready
    from services.adequacy.activity import period_capacities
    from services.solver import built_rings
    from services.period_utils import static_private_copy

    chosen = {cls: _chosen(n, cls, size) for cls, size in _SIZED}
    if not any(len(c) for c in chosen.values()) or not _dispatch_ready(n):
        return n
    if not all(np.isfinite(c).all() for c in chosen.values()):
        return n
    m = static_private_copy(n)
    if isinstance(at, tuple):
        for cls, size in _SIZED:
            # What is built in steps: `p_nom_opt` is the sum of all of them, also of the later ones.
            steps = period_capacities(n, n.components[cls].list_name, cls, size, int(at[0]))
            steps = {name: mw for name, mw in steps.items() if name in chosen[cls].index}
            chosen[cls].loc[list(steps)] = list(steps.values())
            # The size of the period says whether it is there, not the first step's own years.
            m.static(cls).loc[list(steps), ["build_year", "lifetime"]] = [int(at[0]), 1.0]
    built = {cls: c[c > built_rings.HELD] for cls, c in chosen.items()}
    lines = {("Line", name): mva for name, mva in built["Line"].items()}
    entered_ohms = [name for cls, name in lines if built_rings.keeps_its_ohms(m, (cls, name))]
    built_rings.fix(m, lines)
    # A type's impedance belongs to its own rating, whatever size was entered.
    rating = m.transformers["type"].map(m.transformer_types["s_nom"])[built["Transformer"].index].dropna()
    m.transformers.loc[rating.index, "num_parallel"] = built["Transformer"][rating.index] / rating
    not_built = {}
    for cls, size in _SIZED:
        off = chosen[cls].index.difference(built[cls].index, sort=False)
        m.static(cls).loc[built[cls].index, size] = built[cls]
        m.static(cls).loc[off, "active"] = False
        not_built[cls] = off.tolist()
    m._matpower_sizes = _Sizes(built, not_built, entered_ohms)
    return m


def _sizes(n) -> _Sizes | None:
    """What the solve chose, where ``n`` has that; None where it has the entered sizes."""
    return getattr(n, "_matpower_sizes", None)


def _not_built(n) -> dict[str, list[str]]:
    return found.not_built if (found := _sizes(n)) else {}


def _one_line(text, limit: int = 100) -> str:
    """``text`` on one line, in characters that can be written, cut at ``limit``."""
    return " ".join("".join(c if c.isprintable() else " " for c in str(text)).split())[:limit]


def _per_unit(n):
    """The branches and shunts of ``n`` alone, on a new network, with PyPSA's own per-unit values on 1 MVA: types
    resolved, a transformer's own base and T model converted. The live network stays as it is."""
    import pypsa

    for table in (n.lines, n.transformers):
        for end in ("bus0", "bus1"):
            if len(lost := table.index[~table[end].isin(n.buses.index)]):
                raise HTTPException(422, f"The bus of “{_one_line(lost[0], 40)}” is not in the network: "
                                         f"“{_one_line(table.at[lost[0], end], 40)}”. Choose another bus for it.")
    m = pypsa.Network()
    m.add("Bus", n.buses.index, v_nom=n.buses["v_nom"])
    for cls in ("LineType", "TransformerType", "Line", "Transformer", "ShuntImpedance"):
        table, defaults = n.static(cls), m.components[cls].defaults
        # Not "starts with Input": PyPSA writes the status of a transformer's `model` with a space before it.
        attrs = defaults.index[~defaults["status"].str.contains("Output")].intersection(table.columns)
        if known := m.static(cls).index.tolist():  # the standard types, which the user may have changed
            m.remove(cls, known)
        if len(table):
            m.add(cls, table.index, **{a: table[a] for a in attrs})
    try:
        m.calculate_dependent_values()
    except ValueError as e:  # a line or transformer names a type that the network does not have
        unknown = [t for table, types in ((m.lines, m.line_types), (m.transformers, m.transformer_types))
                   for t in dict.fromkeys(table["type"]) if t and t not in types.index]
        why = _one_line(e, 200)
        if unknown:
            why = f"the network does not have the type{'s' if len(unknown) > 1 else ''} "
            why += ", ".join(f"“{_one_line(t, 40)}”" for t in unknown[:3])
            why += f" and {len(unknown) - 3} more" if len(unknown) > 3 else ""
            why += ". Choose another type for these branches"
        raise HTTPException(422, f"The branches' values cannot be read: {why}.") from e
    for cls in ("Line", "Transformer"):
        # 0 is "no limit" in the format: what an assumed or infinite rating means, and all that one of 0 can be.
        size = m.static(cls)["s_nom"]
        if _sizes(n):  # a type brings its own rating, which is not the size that the solve chose
            size = _sizes(n).built[cls].reindex(size.index).fillna(size)
        m.static(cls)["limit"] = size.where((size > 0) & (size < float("inf")) & ~_assumed(n, cls), 0.0)
    return m


def _unsized(transformers):
    """Which transformers have no size of their own or of a type: their impedance is per unit of it."""
    return (transformers["type"] == "") & ~transformers["s_nom"].between(0, float("inf"), inclusive="neither")


def _assumed(n, cls: str):
    """Which lines or transformers have an importer's assumed rating, which is no real one, also where a solve may
    change it. A transformer's type brings its own rating."""
    import pandas as pd

    table = n.static(cls)
    own = table["type"] == "" if cls == "Transformer" else True
    return (table.get(assumed_rating.SOURCE_COLUMN["s_nom"], pd.Series("", table.index)) == assumed_rating.ASSUMED) & own


def _assumed_names(n) -> list[str]:
    return [name for cls in ("Line", "Transformer") for name in n.static(cls).index[_assumed(n, cls)]]


def _assumed_ratings(n) -> int:
    return len(_assumed_names(n))


def _unrated(n) -> list[str]:
    """The lines with a rating of 0, or none: the file reads its 0 as no limit. A transformer without one is left out.
    A line that the solve did not build is off."""
    lines = n.lines.index[~(n.lines["s_nom"] > 0) & ~_assumed(n, "Line")]
    return lines.difference(_not_built(n).get("Line", []), sort=False).tolist()


def _names(names: list[str]) -> str:
    """The first five of ``names``, and how many more there are."""
    return ", ".join(f"“{_one_line(name, 40)}”" for name in names[:5]) + (
        f" and {len(names) - 5} more" if len(names) > 5 else "")


def _matpower_branches(m, bus_idx: dict, base_mva: float) -> tuple[list[dict], dict]:
    """The branch rows of ``m`` (``_per_unit``), lines first, and what each bus has to earth, ``{bus: MW + j MVAr at 1 pu}``.

    A transformer's ratio is at ``fbus`` in the format, so one with its tap at ``bus1`` is written from there. The
    format has no column for a branch's conductance to earth (a transformer's iron losses): it is put on the buses at
    its two ends, which is the same circuit."""
    rows, earth = [], {}
    for _, row in m.shunt_impedances.iterrows():
        if row["active"]:
            earth[row["bus"]] = earth.get(row["bus"], 0.0) + complex(row["g_pu"], row["b_pu"])
    for table, ratio in ((m.lines, False), (m.transformers[~_unsized(m.transformers)], True)):
        for _, row in table.iterrows():
            f, t, tap, angle = row["bus0"], row["bus1"], 1.0, 0.0
            if ratio:
                tap, angle = float(row["tap_ratio"]) or 1.0, float(row["phase_shift"])
                if row["tap_side"] == 1:
                    f, t, angle = t, f, -angle
            if row["g_pu"] and row["active"]:
                earth[f] = earth.get(f, 0.0) + row["g_pu"] / 2 / tap**2
                earth[t] = earth.get(t, 0.0) + row["g_pu"] / 2
            rows.append({
                "fbus": bus_idx[f],
                "tbus": bus_idx[t],
                "r": float(row["r_pu"]) * base_mva,
                "x": float(row["x_pu"]) * base_mva,
                "b": float(row["b_pu"]) / base_mva,
                "rateA": float(row["limit"]),
                "ratio": tap if ratio else 0,
                "angle": angle,
                "status": int(row["active"]),
            })
    return rows, earth


def _matpower_bus_types(m, generators) -> dict:
    """``{bus: 3 reference, 2 holds its voltage, 1 the rest}`` from the ``generators`` that are on, by PyPSA's own rule:
    each part of the network that is connected by lines and transformers has one reference, its first generator set to
    Slack or else its first one. A bus's ``control`` in the network is only right after a flow. The parts are found in
    one pass: PyPSA's own way makes an object for each, and here every heat or hydrogen bus is a part."""
    import pandas as pd
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    number = pd.Series(range(len(m.buses)), m.buses.index)
    ends = pd.concat([t.loc[t["active"].astype(bool), ["bus0", "bus1"]]
                      for t in (m.lines, m.transformers[~_unsized(m.transformers)])])
    joined = coo_matrix(([1] * len(ends), (number[ends["bus0"]], number[ends["bus1"]])), shape=(len(number),) * 2)
    gens = generators.loc[generators["bus"].isin(number.index), ["bus", "control"]]
    gens = gens.assign(part=connected_components(joined, directed=False)[1][number[gens["bus"]]])
    holds = gens.loc[gens["control"].isin(["PV", "Slack"]), "bus"]
    first = gens.sort_values("control", key=lambda c: c != "Slack", kind="stable").drop_duplicates("part")
    return dict.fromkeys(number.index, 1) | dict.fromkeys(holds, 2) | dict.fromkeys(first["bus"], 3)


#: What a MATPOWER case holds of a network; the types are in its values.
_MATPOWER_CLASSES = ("Bus", "Load", "Generator", "Line", "Transformer", "ShuntImpedance", "LineType",
                     "TransformerType", "SubNetwork")


def _matpower_left_out(n) -> dict[str, int]:
    """``{class: rows}`` that the file does not hold: what the format has no place for, transformers without a size,
    and "series", the time series with values, of which the file has one snapshot at most."""
    out = {c: len(n.static(c)) for c in n.all_components if c not in _MATPOWER_CLASSES and len(n.static(c))}
    if unsized := int(_unsized(n.transformers).sum()):
        out["Transformer"] = unsized
    series = sum(not t.empty for c in n.all_components for t in n.dynamic(c).values())
    return dict(sorted(out.items())) | ({"series": series} if series else {})


def _in_service(n, cls: str, at):
    """Which rows of ``cls`` exist and are on in the snapshot: its investment period counts too."""
    return active_assets(n, cls, at[0] if isinstance(at, tuple) else None).reindex(n.static(cls).index).astype(bool)


def _without_figure(n, cls: str, at, *attrs: str) -> int:
    """How many rows of ``cls`` that are on in the snapshot have no value for one of ``attrs`` in it."""
    on = _in_service(n, cls, at)
    gap = sum(n.get_switchable_as_dense(cls, attr).loc[at].reindex(on.index).isna() for attr in attrs) > 0
    return int((gap & on).sum())


def _matpower_hour(n, snapshot: str | None = None, period: int | None = None) -> tuple[object, dict]:
    """The snapshot that the case holds, and what the export's answer says of it. The default is the snapshot with
    the highest total demand, the first one of equals; another one is asked for by its time, and by its investment
    period where the network has several."""
    import pandas as pd

    several = isinstance(n.snapshots, pd.MultiIndex)

    def parts(at) -> tuple[str, int | None]:
        time = at[1] if several else at
        return time.isoformat() if hasattr(time, "isoformat") else _one_line(time), int(at[0]) if several else None

    load = n.get_switchable_as_dense("Load", "p_set")
    # A load's `sign` is -1; one that feeds in has 1 and counts against the demand.
    # A gap in a load's series is left out, as in Pd: the sum skips it, a matrix product would not.
    demand = (load.where(n.c.loads.get_activity_mask()[load.columns], 0.0)
              * -n.loads["sign"].loc[load.columns]).sum(axis=1)
    if snapshot is None and period is None:
        at = demand.index[int(demand.to_numpy().argmax())]
    else:
        asked = snapshot and _one_line(snapshot).replace(" ", "T")

        def same(at) -> bool:
            time, own_period = parts(at)
            return asked in (None, time.replace(" ", "T"), time.removesuffix(":00")) and period in (None, own_period)

        def shown(time: str) -> str:
            return re.sub(r"(:\d\d):00$", r"\1", time.replace("T", " "))

        found = [at for at in n.snapshots if same(at)]
        if not found:
            first, last = (parts(at) for at in (n.snapshots[0], n.snapshots[-1]))
            wanted = " in ".join([f"hour {shown(at)}" for at in [asked] if at]
                                 + [f"period {p}" for p in [period] if p is not None])
            periods = f", in the periods {', '.join(map(str, n.investment_periods))}" if several else ""
            raise HTTPException(422, f"The network has no {wanted}. It has {len(n.snapshots)}, from "
                                     f"{shown(first[0])} to {shown(last[0])}{periods}.")
        at = demand[found].idxmax()
    time, own_period = parts(at)
    return at, {"snapshot": time, "period": own_period, "demand_mw": round(float(demand[at]), 4),
                "highest": bool(demand[at] >= demand.max()), "snapshots": len(n.snapshots),
                "assumed_output": _without_figure(n, "Generator", at, "p_set"),
                "loads_without_figure": _without_figure(n, "Load", at, "p_set", "q_set"),
                "assumed_ratings": _assumed_ratings(n),
                "extendable": any(bool(n.static(cls)[f"{size}_extendable"].any()) for cls, size in _SIZED),
                **_sizes_said(n)}


def _sizes_said(n) -> dict:
    """What the export's answer says of the sizes in the case."""
    return {"unrated": len(_unrated(n)), "solved_sizes": _sizes(n) is not None,
            "not_built": sum(map(len, _not_built(n).values()))}


def _reactive_limit(value, none: str) -> str:
    """A generator's reactive limit as the format writes it: ``none`` is its infinity, for a limit nobody stated."""
    return none if value is None or value != value else repr(round(float(value), 4))


def _matpower_text(n, at=None) -> str:
    """The case at one snapshot: its demand, its fixed generation, and what each generator can deliver in it."""
    from jinja2 import Environment, FileSystemLoader

    if at is None:
        at, _ = _matpower_hour(n)

    def value(cls: str, attr: str):
        return n.get_switchable_as_dense(cls, attr).loc[at].reindex(n.static(cls).index)

    bus_idx = {name: i + 1 for i, name in enumerate(n.buses.index)}
    m, on = _per_unit(n), _in_service(n, "Generator", at)
    for cls in ("Line", "Transformer", "ShuntImpedance"):
        m.static(cls)["active"] = _in_service(n, cls, at)
    branches, earth = _matpower_branches(m, bus_idx, 100)
    types = _matpower_bus_types(m, n.generators[on])
    voltage = value("Bus", "v_mag_pu_set").fillna(1.0)
    left_out = _matpower_left_out(n)

    drawn = {attr: (-n.loads["sign"] * value("Load", attr)).where(_in_service(n, "Load", at), 0.0)
             .groupby(n.loads["bus"]).sum() for attr in ("p_set", "q_set")}
    buses = []
    for name, row in n.buses.iterrows():
        Pd, Qd = float(drawn["p_set"].get(name, 0.0)), float(drawn["q_set"].get(name, 0.0))
        buses.append({
            "bus_i": bus_idx[name],
            "type": types[name],
            "Vm": float(voltage[name]),
            "Pd": round(Pd, 4), "Qd": round(Qd, 4),
            "baseKV": float(row.get("v_nom", 1.0)),
            "Gs": float(complex(earth.get(name, 0.0)).real),
            "Bs": float(complex(earth.get(name, 0.0)).imag),
        })

    gens = []
    fixed = value("Generator", "p_set")
    most, least = (value("Generator", attr) * n.generators["p_nom"] for attr in ("p_max_pu", "p_min_pu"))
    for name, row in n.generators.iterrows():
        gens.append({
            "bus_i": bus_idx.get(row.bus, 1),
            "Pg": round(float(most[name] / 2 if fixed.isna()[name] else fixed[name]), 4),
            "Qmax": _reactive_limit(row.get("q_max_mvar"), "Inf"),
            "Qmin": _reactive_limit(row.get("q_min_mvar"), "-Inf"),
            "Vg": float(voltage.get(row.bus, 1.0)),
            "status": int(on[name]),
            "Pmax": round(float(most[name]), 4),
            "Pmin": round(float(least[name]), 4),
            "marginal_cost": round(float(row.get("marginal_cost", 0)), 4),
        })

    env = Environment(loader=FileSystemLoader(str(BASE_DIR / "templates")))
    tmpl = env.get_template("matpower.jinja2")
    content = tmpl.render(
        name=_one_line(n.name),
        baseMVA=100,
        buses=buses,
        gens=gens,
        branches=branches,
        left_out=", ".join(f"{c} ({k})" for c, k in left_out.items()),
        gaps=_without_figure(n, "Load", at, "p_set", "q_set"),
        assumed=_assumed_ratings(n),
        unrated=_names(_unrated(n)),
        solved_sizes=_sizes(n) is not None,
        not_built=_names([name for names in _not_built(n).values() for name in names]),
        entered_ohms=_names(_sizes(n).entered_ohms if _sizes(n) else []),
        by_period=at[0] if isinstance(at, tuple) else None,
        extendable=any(len(_chosen(n, cls, size)) for cls, size in _SIZED),
        hour=_one_line(" ".join(str(x) for x in (at if isinstance(at, tuple) else (at,)))),
    )
    return content


@router.get("/export/matpower")
def export_matpower(snapshot: str | None = None, period: int | None = None):
    import json

    text, left_out, hour = _export_matpower(snapshot, period)
    return StreamingResponse(
        io.StringIO(text),
        media_type="text/plain",
        headers={
            "Content-Disposition": "attachment; filename=network.m",
            NOT_CARRIED_HEADER: json.dumps(left_out),
            SNAPSHOT_HEADER: json.dumps(hour),
        },
    )


# ── Imports ───────────────────────────────────────────────────────────────────

def _replace_with(candidate) -> None:
    """Swap the parsed ``candidate`` in as the open network and clear any
    user-uploaded time series. The caller holds ``PyPSAService.get_lock()``."""
    from routers.network import _restore_user_ts
    # The same workspace gets a new network: a COPY of the undo stack keeps the
    # import undoable without touching the outgoing context's own history.
    PyPSAService.reset_network(carry="copy", network=candidate)
    # The imported network brings its own periods; the kept solver config's
    # load growth multipliers follow them (homer-parity 04a).
    from services.solver.load_growth import follow_network

    follow_network(PyPSAService.get_active_context())
    _restore_user_ts({})


def _own_costs_from_parts(candidate) -> list[str]:
    """TCU 10 (N5): an uploaded network's investment parts own their rows' costs, as on create. A priced part
    without a lifetime, or a non-finite one, refuses the whole import (422) before the candidate is swapped
    in; the priced rows are re-derived. Upload routes only: opening or restoring a stored project does not
    come through here."""
    from services.network_crud import rederive_imported_parts

    return rederive_imported_parts(candidate)


def _rederived_note(rows: list[str]) -> str:
    if not rows:
        return ""
    shown = ", ".join(rows[:10]) + (f" and {len(rows) - 10} more" if len(rows) > 10 else "")
    return f"; costs re-derived from investment parts for {len(rows)} row(s): {shown}"


def _unreadable(what: str) -> HTTPException:
    return HTTPException(422, {
        "error_kind": "import_unreadable",
        "message": f"The file is not a readable {what} with at least one bus; "
                   "the open network is unchanged.",
    })


def _parse_candidate(what: str, parse, *, check_names: bool = True):
    """LC-43c: parse an uploaded file into a NEW network that is not yet open.

    Each import used to reset the open network first and parse into the blank
    one, so a file that did not parse left the session with no project and
    without its unsaved edits, and a MATPOWER file with no tables "imported" as
    an empty network. Parsing into a candidate means a refusal, for whatever
    reason, leaves the open project exactly as it was; `_replace_with` swaps
    the candidate in only once it has parsed and passed the name checks.
    The candidate is no one's network yet, so it is parsed WITHOUT
    `PyPSAService.get_lock()`: the lock is held for the swap only.

    A route's own refusal (an HTTPException, such as an unsafe zip member or a
    bad baseMVA) keeps its status and detail; any other parse failure, and a
    file that parses to no buses at all, is 422 ``import_unreadable``.
    """
    import pypsa

    candidate = pypsa.Network()
    candidate.name = "Untitled Project"
    try:
        parse(candidate)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001 - any parser failure is one refusal
        # The catch also covers our own mapping code (the CSV formula unescape,
        # the workbook rows, the MATPOWER tables): log the traceback so a bug
        # there is not hidden behind the user's 422 (GK B 53, I2).
        logger.warning("import of a %s refused as unreadable", what, exc_info=True)
        raise _unreadable(what) from exc
    if candidate.buses.empty:
        # A zip of no PyPSA tables, a workbook of no component sheets or a
        # MATPOWER file of no `mpc.bus` rows "parses" to an empty network.
        raise _unreadable(what)
    refuse_unreadable(candidate)
    _refuse_reserved_buses(candidate)
    if check_names:
        _refuse_invalid_names(candidate)
    return candidate


def _unbind_session(db: DBSession, session: SessionRow | None) -> None:
    """Point the session at its scratch slot, where the import just landed.

    A raw import replaces the network with one that belongs to no saved
    project: `reset_network` publishes an UNBOUND context, which in server mode
    goes into the session's scratch slot. But each request re-resolves its
    context from the session's active-project POINTER, and nothing moved it —
    so the very next request resolved the previous project again and the
    import vanished behind a 200 that described a network nobody could see.
    Measured: import a 1-bus file over a 3-bus project, GET /network/buses,
    get the 3 buses back.

    `/network/reset` (New Project) had already met this and says so: "Leaving
    the pointer set would make the very next request re-resolve the old
    project ... the reset would appear to silently undo itself." An import is
    the same swap with content, so it needs the same un-pointing — which is
    also exactly what the UI does on its side, `setCurrentProject(null)`.

    Called on SUCCESS only. A refused import (`_parse_candidate`) raises
    before the swap, leaving the session on the project it was on, untouched.
    `session` is None in local mode, where there is no pointer to move.
    """
    if session is not None:
        active_project.set_active_project(db, session, None)


def _refuse_reserved_buses(n) -> None:
    """An imported network may not name a bus `ic:…` (the commercial reference
    frames' namespace, P2 WP2.2-0): the import is refused before it is opened."""
    from services.commercial.settlement_inputs import reserved_bus_name

    bad = [str(b) for b in n.buses.index if reserved_bus_name(b)]
    if bad:
        raise HTTPException(422, f"bus names starting 'ic:' are reserved: {bad[:5]}")


def _refuse_invalid_names(n) -> None:
    """OPEN-ITEMS item 8: an imported network may not bring in a name the
    create routes would refuse. The import is refused before it is opened, as above."""
    from services.component_names import invalid_names_in_network, refuse_invalid_names

    bad = invalid_names_in_network(n)
    if bad:
        refuse_invalid_names(bad)


@router.post("/import/netcdf")
async def import_netcdf(
    file: UploadFile = File(...),
    db: DBSession = Depends(get_db),
    session: SessionRow | None = Depends(current_session),
):
    data = await read_capped(file)
    with tempfile.NamedTemporaryFile(suffix=".nc", delete=False) as f:
        f.write(data)
        tmp = pathlib.Path(f.name)
    try:
        with PyPSAService.get_netcdf_io_lock():
            n = _parse_candidate(
                "netCDF network",
                lambda c: PyPSAService.import_network_from_netcdf(c, tmp),
            )
        rederived = _own_costs_from_parts(n)
        flagged = ranges.import_flags(n)
        with PyPSAService.get_lock():
            _replace_with(n)
    finally:
        tmp.unlink(missing_ok=True)
    summary = _build_summary(n, flagged)
    change_log_service.log(
        "import", "Network", file.filename or "network.nc",
        f"Imported NetCDF '{file.filename}': {summary.buses} buses, {summary.generators} generators, {summary.snapshots} snapshots"
        + _rederived_note(rederived),
    )
    _unbind_session(db, session)
    return summary


@router.post("/import/csv")
async def import_csv(
    file: UploadFile = File(...),
    db: DBSession = Depends(get_db),
    session: SessionRow | None = Depends(current_session),
):
    import zipfile as _zip
    from services import new_unit_fill
    from services.adequacy.eh_columns import normalise_eh_columns
    data = await read_capped(file)
    filled: list[str] = []
    with tempfile.TemporaryDirectory() as tmpdir:

        def parse(c):
            with _zip.ZipFile(io.BytesIO(data)) as zf:
                safe_extract(zf, tmpdir)
            _map_csv_folder(tmpdir, _unescape_formula)
            c.import_from_csv_folder(tmpdir)
            # A storage unit's empty cells get what a new unit gets in the app (services/new_unit_fill.py).
            filled.extend(new_unit_fill.fill(c, new_unit_fill.empty_cells_csv(tmpdir)))

        n = _parse_candidate("CSV bundle (a .zip of PyPSA CSV tables)", parse)
        normalise_eh_columns(n)
        rederived = _own_costs_from_parts(n)
        flagged = ranges.import_flags(n)
        with PyPSAService.get_lock():
            _replace_with(n)
    summary = _build_summary(n, flagged)
    change_log_service.log(
        "import", "Network", file.filename or "network_csv.zip",
        f"Imported CSV zip '{file.filename}': {summary.buses} buses, {summary.generators} generators, {summary.snapshots} snapshots"
        + _rederived_note(rederived) + "".join(f" {line}" for line in filled),
    )
    _unbind_session(db, session)
    return CsvImportSummary(**summary.model_dump(), notes=filled)


@router.post("/import/excel")
async def import_excel(
    file: UploadFile = File(...),
    db: DBSession = Depends(get_db),
    session: SessionRow | None = Depends(current_session),
):
    """An older-layout workbook (PyPSA's own export, raw-named sheets) replaces the open network.

    Read by the input workbook's reader (`services.excel_workbook.prepare`), which
    reports what it cannot read. The input workbook itself is refused (422
    ``import_as_new_project``, IMPORT-FLOW-1): it is previewed and imported as a
    new project (`routers.workbook`).
    """
    from services import excel_workbook

    data = await read_capped(file)
    prep = excel_workbook.prepare(data, file.filename, new_project=False)
    n = prep.network
    n.name = "Untitled Project"
    flagged = ranges.import_flags(n)
    with PyPSAService.get_lock():
        _replace_with(n)
    summary = ExcelImportSummary(
        **_build_summary(n, flagged).model_dump(), report=prep.report.to_dict(), notes=prep.notes
    )
    change_log_service.log(
        "import", "Network", file.filename or "network.xlsx",
        f"Imported Excel '{file.filename}': {summary.buses} buses, {summary.generators} generators"
        + _rederived_note(prep.rederived) + "".join(f" {line}" for line in prep.notes),
    )
    _unbind_session(db, session)
    return summary


@router.post("/import/matpower")
async def import_matpower(
    file: UploadFile = File(...),
    db: DBSession = Depends(get_db),
    session: SessionRow | None = Depends(current_session),
):
    data = await read_capped(file)
    # No `_refuse_invalid_names`: every MATPOWER name is built from an int.
    n = _parse_candidate(
        "MATPOWER case", lambda c: _parse_matpower(c, data.decode("utf-8")), check_names=False
    )
    flagged = ranges.import_flags(n)
    with PyPSAService.get_lock():
        _replace_with(n)
    names = _assumed_names(n)
    assumed = len(names)
    summary = MatpowerImportSummary(**_build_summary(n, flagged).model_dump(), assumed_ratings=assumed,
                                    notes=_voltage_notes(n) + _rating_notes(names))
    change_log_service.log(
        "import", "Network", file.filename or "network.m",
        f"Imported MATPOWER '{file.filename}': {summary.buses} buses, {summary.generators} generators"
        + (f", {assumed} assumed rating{'s' if assumed > 1 else ''}" if assumed else ""),
    )
    _unbind_session(db, session)
    return summary


def _rating_notes(assumed: list[str]) -> list[str]:
    """What the user is told of branches that the case gives no limit."""
    if not assumed:
        return []
    branches, them, theirs = (("1 branch", "it", "its") if len(assumed) == 1 else
                              (f"{len(assumed)} branches", "them", "their"))
    return [f"The file states no limit (rateA 0) for {branches}: {_names(assumed)}. The app assumes a rating too high "
            f"to limit {them}, and shows no loading for {them}. If you know {theirs} real rating, enter it on the line or transformer."]


def _voltage_notes(n) -> list[str]:
    """What the user is told of buses whose voltage the case does not state."""
    unstated = int((n.buses["v_nom"] == 0).sum())
    if not unstated:
        return []
    buses, voltages, them = ("1 bus", "voltage", "it") if unstated == 1 else (f"{unstated} buses", "voltages", "them")
    return [f"The file states no voltage for {buses}, so no load flow can run. Enter the {voltages} in the file (baseKV) "
            f"and import it again. Entering {them} in the app is not enough: the impedances were worked out for 1 kV at "
            "the import."]


def _parse_matpower(n, text: str) -> None:
    def _section(label):
        pattern = rf"mpc\.{label}\s*=\s*\[(.*?)\]"
        m = re.search(pattern, text, re.DOTALL)
        if not m:
            return []
        rows = []
        for line in m.group(1).strip().splitlines():
            line = re.sub(r"%.*", "", line).strip().rstrip(";").strip()
            if line:
                rows.append([float(x) for x in line.split()])
        return rows

    match = re.search(r"mpc\.baseMVA\s*=\s*([0-9.eE+-]+)", text)
    base_mva = float(match[1]) if match else 100.0
    import math
    if not math.isfinite(base_mva) or base_mva <= 0:
        raise HTTPException(422, "MATPOWER baseMVA must be positive and finite")
    buses_data = _section("bus")
    bus_map, bus_types = {}, {}
    for row in buses_data:
        bus_i = int(row[0])
        bus_name = f"bus_{bus_i}"
        bus_map[bus_i] = bus_name
        bus_types[bus_i] = row[1] if len(row) > 1 else 1
        if len(row) > 9 and not math.isfinite(row[9]):
            raise HTTPException(422, "MATPOWER bus voltages (baseKV) must be finite numbers")
        n.add("Bus", bus_name, v_nom=float(row[9]) if len(row) > 9 else 1.0,
              v_mag_pu_set=row[7] if len(row) > 9 else 1.0)
        # MATPOWER embeds demand at the bus rather than in a separate table.
        pd, qd = (float(row[2]) if len(row) > 2 else 0), (float(row[3]) if len(row) > 3 else 0)
        if pd or qd:
            n.add("Load", f"load_{bus_i}", bus=bus_name, p_set=pd, q_set=qd, q_set_source="file")
        # Gs and Bs are MW drawn and MVAr given at 1 pu.
        if len(row) > 9 and (row[4] or row[5]):
            kv = row[9] or 1.0
            n.add("ShuntImpedance", f"shunt_{bus_i}", bus=bus_name, g=row[4] / kv ** 2, b=row[5] / kv ** 2)

    costs = _section("gencost")
    for i, row in enumerate(_section("gen")):
        bus_i = int(row[0])
        p_nom = float(row[8]) if len(row) > 8 else 0
        p_min = float(row[9]) if len(row) > 9 else 0
        cost = costs[i] if i < len(costs) else []
        marginal_cost = cost[4] if len(cost) >= 6 and int(cost[0]) == 2 and int(cost[3]) == 2 else 0
        active = row[7] > 0 if len(row) > 7 else True
        # The first generator that is on at a reference bus is the slack; one that is off holds no voltage.
        control = {3: "Slack", 2: "PV"}.get(bus_types.get(bus_i), "PQ") if active else "PQ"
        if control != "PQ":
            if len(row) > 5:
                n.buses.at[bus_map[bus_i], "v_mag_pu_set"] = row[5]
            if control == "Slack":
                bus_types[bus_i] = 2
        # An infinite limit is none.
        reactive = {k: v for k, v in zip(("q_max_mvar", "q_min_mvar"), row[3:5]) if math.isfinite(v)}
        n.add("Generator", f"gen_{i+1}",
              bus=bus_map.get(bus_i, f"bus_{bus_i}"),
              p_nom=p_nom, p_min_pu=p_min / p_nom if p_nom else 0, control=control, active=active,
              marginal_cost=marginal_cost, **reactive)

    demand = max(assumed_rating.total_load_mva(n.loads), base_mva)

    def rating(i: int, row: list[float]) -> tuple[float, str]:
        """The branch's rating and its source. In the format, 0 is no limit."""
        rate = row[5] if len(row) > 5 else 0.0
        if math.isnan(rate) or rate < 0:
            raise HTTPException(422, f"MATPOWER branch {i + 1} (bus {row[0]:g} to bus {row[1]:g}) has a rateA of "
                                     f"{rate:g}. It must be a positive number, or 0 for no limit.")
        if 0 < rate < math.inf:
            return rate, "file"
        ends = (n.buses.at[bus_map[int(end)], "v_nom"] for end in row[:2])
        return assumed_rating.assumed_rating_mva(demand, *ends), assumed_rating.ASSUMED

    transformers = 0
    for i, row in enumerate(_section("branch")):
        fbus, tbus = int(row[0]), int(row[1])
        ratio, angle = (row[8], row[9]) if len(row) > 9 else (0.0, 0.0)
        active = row[10] > 0 if len(row) > 10 else True
        s_nom, source = rating(i, row)
        if ratio or angle:
            # A ratio, 1 included, is a transformer in the format; its impedance is on the case's base.
            transformers += 1
            n.add("Transformer", f"transformer_{transformers}", bus0=bus_map[fbus], bus1=bus_map[tbus], model="pi",
                  r=row[2] * s_nom / base_mva, x=row[3] * s_nom / base_mva, b=row[4] * base_mva / s_nom,
                  s_nom=s_nom, s_nom_source=source, tap_ratio=ratio or 1.0, phase_shift=angle, active=active)
            continue
        # MATPOWER's own cases state 0 kV where the voltage is not given. The bus keeps it, and the import flags
        # it; the impedances are then those of 1 kV.
        impedance_base = float(n.buses.at[bus_map[fbus], "v_nom"] or 1.0) ** 2 / base_mva
        n.add("Line", f"line_{i+1}",
              bus0=bus_map.get(fbus, f"bus_{fbus}"),
              bus1=bus_map.get(tbus, f"bus_{tbus}"),
              r=float(row[2]) * impedance_base, x=float(row[3]) * impedance_base,
              b=float(row[4]) / impedance_base if len(row) > 4 else 0,
              s_nom=s_nom, s_nom_source=source, active=active)

