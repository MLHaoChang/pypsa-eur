"""
CAISO OASIS locational marginal prices (LG-11 slice 2): the user's own download
of PRC_LMP (market DAM, hourly) or PRC_INTVL_LMP (market RTM, 5/15-minute) as a
CSV (`resultformat=6`), or the single-CSV zip OASIS returns, parsed into a
Library series bound to its semantic manifest.

Scope (owner decision LG11-CAISO-CLEAR, 2026-12-19): user-scoped. The app makes
no CAISO request and ships no CAISO value; every fixture is synthetic. The
column layout below is pinned from the OASIS Interface Specification v5.1.2
(sha256 b68b557bb5b315bcef3499792a8f566b55970ba0cd95ed0b60b1edc4b61e5ca8) and is
NOT verified against a real file: a file that disagrees is refused, naming the
column, never guessed at.

What it refuses (never repairs): a market other than the one asked for or a mix
of DAM and RTM; a node other than the one asked for; an unknown LMP type or one
that disagrees with its data item; a total built by summing components (the
total is the LMP row, or there is no series); components that do not add up to
their total; a gap, a duplicate, an uneven or unexpected interval; local-time
columns that disagree with the GMT ones; a value that is not a finite number;
and any input beyond the size caps (untrusted bytes: bounded while reading).
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import re
import zipfile
import zlib
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

SOURCE_ID = "CAISO-OASIS-LMP"
LAYOUT = (
    "OASIS Interface Specification v5.1.2 PRC_LMP/PRC_INTVL_LMP v1 layout, "
    "pinned from the spec (sha256 b68b557b…e5ca8) and unverified against a real file"
)
SOURCE = "CAISO OASIS LMP"
PROVIDER = "California ISO OASIS (downloaded by the user)"

MARKETS = ("DAM", "RTM")
_QUERY = {"DAM": "PRC_LMP", "RTM": "PRC_INTVL_LMP"}
_STEPS = {"DAM": (60,), "RTM": (5, 15)}

#: Untrusted-input bounds. The route enforces MAX_BODY while the body streams in.
MAX_BODY = 16 * 1024 * 1024
MAX_CSV = 64 * 1024 * 1024  # decompressed, enforced while reading
MAX_ROWS = 1_000_000
MAX_LINE = 4096
#: A component total may differ from MCE+MCC+MCL by at most this ($/MWh); OASIS
#: rounds each to 5 decimals, so a larger gap is a different quantity.
COMPONENT_TOLERANCE = Decimal("0.01")

REQUIRED = (
    "INTERVALSTARTTIME_GMT",
    "INTERVALENDTIME_GMT",
    "OPR_DT",
    "OPR_HR",
    "NODE",
    "MARKET_RUN_ID",
    "LMP_TYPE",
    "XML_DATA_ITEM",
    "MW",
)
#: LMP_TYPE → the XML_DATA_ITEM it must come with. LMP is the total; the rest
#: are its components (energy, congestion, loss). MGHG (version 2) is refused.
_ITEM = {
    "LMP": "LMP_PRC",
    "MCE": "LMP_ENE_PRC",
    "MCC": "LMP_CONG_PRC",
    "MCL": "LMP_LOSS_PRC",
}
_COMPONENTS = ("MCE", "MCC", "MCL")
_NODE = re.compile(r"[A-Za-z0-9_.\-]{1,48}")
_GMT = re.compile(
    r"(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.0+)?(?:Z|[+-]00:?00)"
)
_PACIFIC = ZoneInfo("America/Los_Angeles")

#: Every refusal kind, stable for the UI and tests.
KINDS = (
    "caiso_body_too_large",
    "caiso_bad_archive",
    "caiso_bad_encoding",
    "caiso_too_large",
    "caiso_missing_column",
    "caiso_bad_row",
    "caiso_bad_request",
    "caiso_market_mismatch",
    "caiso_node_mismatch",
    "caiso_unknown_item",
    "caiso_bad_value",
    "caiso_bad_interval",
    "caiso_duplicate_interval",
    "caiso_gap",
    "caiso_partial_hours",
    "caiso_local_time_mismatch",
    "caiso_components_only",
    "caiso_components_incomplete",
    "caiso_components_disagree",
    "caiso_no_data",
)


class CaisoOasisError(Exception):
    """A refusal said in plain words; `kind` is one of `KINDS`."""

    def __init__(
        self, kind: str, message: str, columns: list[str] | None = None
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message
        #: The missing column names, for `caiso_missing_column` only.
        self.columns = columns


def _refuse(
    kind: str, message: str, columns: list[str] | None = None
) -> CaisoOasisError:
    return CaisoOasisError(kind, message, columns)


#: What to do with a file over a cap, appended to each size refusal.
_SHORTER = " Download a shorter period from OASIS and add it again."


# ── untrusted bytes → text ─────────────────────────────────────────────────


def _member_bytes(raw: bytes) -> bytes:
    """The CSV bytes: `raw` itself, or the one `.csv` member of a zip. The
    decompressed size is capped while reading, never trusted from the header."""
    if not raw.startswith((b"PK\x03\x04", b"PK\x05\x06")):
        return raw  # a plain CSV is bounded by MAX_BODY, checked in `_text`
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            infos = zf.infolist()
            if len(infos) != 1:
                raise _refuse(
                    "caiso_bad_archive",
                    f"The zip must hold exactly one CSV file; it holds {len(infos)}.",
                )
            info = infos[0]
            name = info.filename
            if "/" in name or "\\" in name or not name.lower().endswith(".csv"):
                raise _refuse(
                    "caiso_bad_archive",
                    "The zip's one member must be a plain .csv file.",
                )
            if info.flag_bits & 0x1:
                raise _refuse("caiso_bad_archive", "The zip is encrypted.")
            if info.file_size > MAX_CSV:
                raise _refuse(
                    "caiso_too_large", "The CSV inside the zip is too large." + _SHORTER
                )
            with zf.open(info) as member:
                data = member.read(MAX_CSV)  # a member never exceeds its checked size
    except CaisoOasisError:
        raise
    except (
        zipfile.BadZipFile,
        zlib.error,
        EOFError,
        NotImplementedError,
        RuntimeError,
        OSError,
        ValueError,
    ) as exc:
        raise _refuse("caiso_bad_archive", "The zip could not be read.") from exc
    return data


def _text(raw: bytes) -> str:
    if len(raw) > MAX_BODY:
        raise _refuse(
            "caiso_body_too_large",
            "The upload is larger than this app reads." + _SHORTER,
        )
    data = _member_bytes(raw)
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise _refuse(
            "caiso_bad_encoding", "The file must be UTF-8 text (a BOM is fine)."
        ) from exc
    if "\x00" in text:
        raise _refuse("caiso_bad_encoding", "The file must be UTF-8 text.")
    return text


def _lines(text: str):
    """Lines of `text`, each capped; with the row cap, this bounds what the csv
    module sees without touching its process-wide field limit."""
    n = 0
    for line in io.StringIO(text, newline=""):
        n += 1
        if n > MAX_ROWS + 1:
            raise _refuse(
                "caiso_too_large", f"The file has more than {MAX_ROWS} rows." + _SHORTER
            )
        if len(line.rstrip("\r\n")) > MAX_LINE:
            raise _refuse(
                "caiso_bad_row", f"Line {n} is longer than {MAX_LINE} characters."
            )
        yield line


# ── fields ─────────────────────────────────────────────────────────────────


def _gmt(text: str, what: str, line: int) -> datetime:
    m = _GMT.fullmatch(text.strip())
    if not m:
        raise _refuse(
            "caiso_bad_interval",
            f"Line {line}: {what} is not a GMT time like 2013-09-19T07:00:00-00:00.",
        )
    try:
        return datetime(*(int(g) for g in m.groups()), tzinfo=UTC)
    except ValueError as exc:
        raise _refuse(
            "caiso_bad_interval", f"Line {line}: {what} is not a real time."
        ) from exc


def _value(text: str, line: int) -> Decimal:
    try:
        v = Decimal(text.strip())
        ok = math.isfinite(float(v))
    except (InvalidOperation, OverflowError, ValueError):
        ok = False
    if not ok:
        raise _refuse("caiso_bad_value", f"Line {line}: MW is not a finite number.")
    return v


def local_market_time(start: datetime) -> tuple[str, int]:
    """(OPR_DT, OPR_HR) for an interval start (UTC): the Pacific market date
    and the hour-ending counted in elapsed hours from local midnight, so a
    23- or 25-hour day runs to 23 or 25."""
    local = start.astimezone(_PACIFIC)
    midnight = datetime(local.year, local.month, local.day, tzinfo=_PACIFIC)
    elapsed = (start - midnight.astimezone(UTC)) // timedelta(hours=1)
    return local.date().isoformat(), int(elapsed) + 1


@dataclass(frozen=True)
class CaisoDay:
    """A window of LMPs as OASIS published them: interval-START labels (UTC),
    one resolution, no resampling, plus the file's identity."""

    series: pd.Series
    market: str
    node: str
    resolution: str  # ISO-8601: PT1H, PT15M or PT5M
    minutes: int
    components_checked: bool
    revision: dict  # sha256 of the user's file, market, query


def parse_lmp(raw: bytes, *, market: str, node: str) -> CaisoDay:
    """The user's OASIS LMP download → its total LMP ($/MWh) per interval."""
    if market not in MARKETS:
        raise _refuse("caiso_bad_request", "market must be DAM or RTM.")
    if not _NODE.fullmatch(node or ""):
        raise _refuse(
            "caiso_bad_request",
            "node must be 1–48 letters, digits, '_', '-' or '.' (its OASIS NODE name).",
        )
    text = _text(raw)
    reader = csv.reader(_lines(text), strict=True)
    try:
        header = [h.strip() for h in next(reader)]
    except StopIteration:
        raise _refuse("caiso_no_data", "The file is empty.") from None
    except csv.Error as exc:
        raise _refuse("caiso_bad_row", "The header line could not be read.") from exc
    missing = [c for c in REQUIRED if c not in header]
    if missing:
        raise _refuse(
            "caiso_missing_column",
            f"The file has no {', '.join(missing)} column. Expected the "
            f"{_QUERY[market]} CSV layout: {LAYOUT}.",
            columns=missing,
        )
    twice = sorted({c for c in header if header.count(c) > 1})
    if twice:
        raise _refuse(
            "caiso_bad_row",
            f"The header names {', '.join(twice)} more than once; each column once.",
        )
    ix = {c: header.index(c) for c in REQUIRED}

    values: dict[str, dict[datetime, Decimal]] = {t: {} for t in _ITEM}
    step: timedelta | None = None
    n = 0
    try:
        for n, row in enumerate(reader, start=2):
            if not row:
                continue
            if len(row) != len(header):
                raise _refuse(
                    "caiso_bad_row",
                    f"Line {n} has {len(row)} fields, not {len(header)}.",
                )
            f = {c: row[i].strip() for c, i in ix.items()}
            if f["MARKET_RUN_ID"] != market:
                raise _refuse(
                    "caiso_market_mismatch",
                    f"Line {n} is market {f['MARKET_RUN_ID'] or '(none)'}, not {market}; "
                    "day-ahead and real-time prices are never mixed or relabelled.",
                )
            if f["NODE"] != node:
                raise _refuse(
                    "caiso_node_mismatch",
                    f"Line {n} is node {f['NODE'] or '(none)'}, not {node}; one node per file.",
                )
            typ, item = f["LMP_TYPE"], f["XML_DATA_ITEM"]
            if typ not in _ITEM or _ITEM[typ] != item:
                raise _refuse(
                    "caiso_unknown_item",
                    f"Line {n}: LMP_TYPE {typ or '(none)'} with XML_DATA_ITEM "
                    f"{item or '(none)'} is not one of LMP/LMP_PRC, MCE/LMP_ENE_PRC, "
                    "MCC/LMP_CONG_PRC, MCL/LMP_LOSS_PRC.",
                )
            start = _gmt(f["INTERVALSTARTTIME_GMT"], "INTERVALSTARTTIME_GMT", n)
            end = _gmt(f["INTERVALENDTIME_GMT"], "INTERVALENDTIME_GMT", n)
            span = end - start
            minutes = span / timedelta(minutes=1)
            if minutes not in _STEPS[market]:
                raise _refuse(
                    "caiso_bad_interval",
                    f"Line {n}: a {market} interval is "
                    f"{' or '.join(str(m) for m in _STEPS[market])} minutes, not {minutes:g}.",
                )
            if step is None:
                step = span
            elif span != step:
                raise _refuse(
                    "caiso_bad_interval", f"Line {n}: the interval length changes."
                )
            if (start - datetime(2000, 1, 1, tzinfo=UTC)) % step:
                raise _refuse(
                    "caiso_bad_interval",
                    f"Line {n}: the interval does not start on a {int(minutes)}-minute boundary.",
                )
            opr_dt, opr_hr = local_market_time(start)
            if f["OPR_DT"] != opr_dt or f["OPR_HR"] != str(opr_hr):
                raise _refuse(
                    "caiso_local_time_mismatch",
                    f"Line {n}: OPR_DT/OPR_HR {f['OPR_DT']}/{f['OPR_HR']} disagree with "
                    f"the GMT start (Pacific {opr_dt}, hour-ending {opr_hr}).",
                )
            if start in values[typ]:
                raise _refuse(
                    "caiso_duplicate_interval",
                    f"Line {n}: {typ} is given twice for {f['INTERVALSTARTTIME_GMT']}.",
                )
            values[typ][start] = _value(f["MW"], n)
    except csv.Error as exc:
        raise _refuse(
            "caiso_bad_row", f"Line {n + 1} could not be read as CSV."
        ) from exc

    total = values["LMP"]
    comps = {t: values[t] for t in _COMPONENTS}
    if not total:
        if any(comps.values()):
            raise _refuse(
                "caiso_components_only",
                "The file has components (MCE/MCC/MCL) but no total LMP rows; a total is "
                "never summed from components. Download the total LMP too.",
            )
        raise _refuse("caiso_no_data", "The file has no price rows.")
    assert step is not None
    starts = sorted(total)
    minutes = int(step / timedelta(minutes=1))
    if starts[0].minute or len(starts) * minutes % 60:
        raise _refuse(
            "caiso_partial_hours",
            "The window must start on the hour and span whole hours, so an hourly "
            "average never rests on a partial hour.",
        )
    for a, b in zip(starts, starts[1:], strict=False):
        if b - a != step:
            raise _refuse(
                "caiso_gap",
                f"No LMP between {a:%Y-%m-%dT%H:%MZ} and {b:%Y-%m-%dT%H:%MZ}.",
            )
    checked = any(comps.values())
    if checked:
        for t, d in comps.items():
            if set(d) != set(total):
                raise _refuse(
                    "caiso_components_incomplete",
                    f"Component {t} does not cover exactly the intervals of the total LMP.",
                )
        for s in starts:
            gap = abs(total[s] - sum(comps[t][s] for t in _COMPONENTS))
            if gap > COMPONENT_TOLERANCE:
                raise _refuse(
                    "caiso_components_disagree",
                    f"At {s:%Y-%m-%dT%H:%MZ} the total LMP differs from MCE+MCC+MCL by "
                    f"{gap} $/MWh (limit {COMPONENT_TOLERANCE}).",
                )
    series = pd.Series(
        [float(total[s]) for s in starts],
        index=pd.DatetimeIndex(starts).as_unit("ns"),
        name="lmp",
    )
    resolution = "PT1H" if minutes == 60 else f"PT{minutes}M"
    revision = {
        "sha256": hashlib.sha256(raw).hexdigest(),
        "market": market,
        "query": _QUERY[market],
    }
    return CaisoDay(series, market, node, resolution, minutes, checked, revision)


# ── Library ────────────────────────────────────────────────────────────────


def _span(day: CaisoDay) -> tuple[str, str]:
    lo = day.series.index[0]
    hi = day.series.index[-1] + pd.Timedelta(minutes=day.minutes)
    return lo.strftime("%Y-%m-%dT%H:%MZ"), hi.strftime("%Y-%m-%dT%H:%MZ")


def series_name(day: CaisoDay) -> str:
    lo, hi = day.series.index[0], day.series.index[-1]
    return f"caiso_{day.market.lower()}_{day.node}_{lo:%Y%m%d}_{hi:%Y%m%d}"


def series_meta(day: CaisoDay, fetched: str) -> dict:
    lo, hi = _span(day)
    return {
        "source": SOURCE,
        "provider": PROVIDER,
        "vintage_year": int(day.series.index[0].year),
        "unit": "USD/MWh",
        "label": f"CAISO {day.market} LMP {day.node} ({day.resolution})",
        "description": (
            f"{_QUERY[day.market]} {day.market} total LMP for node {day.node}, "
            f"{lo}/{hi}, supplied by the user on {fetched}."
        ),
        "notes": [
            "currency:USD",
            "price_basis:nominal",
            f"region:{day.node}",
            "source_time_basis:UTC",
            f"fetched:{fetched}",
            f"document:{_QUERY[day.market]}",
            f"market:{day.market}",
            f"resolution:{day.resolution}",
            "price:total LMP (LMP_TYPE=LMP); components are checked, never summed"
            if day.components_checked
            else "price:total LMP (LMP_TYPE=LMP); no components in the file",
            "layout:pinned from OASIS spec v5.1.2, unverified against a real file",
        ],
    }


def _locator(day: CaisoDay) -> str:
    lo, hi = _span(day)
    seg = json.dumps(
        [{"resolution": day.resolution, "from": lo, "to": hi}], separators=(",", ":")
    )
    base = (
        f"{_QUERY[day.market]} MARKET_RUN_ID={day.market} LMP_TYPE=LMP (LMP_PRC) MW, "
        f"total not summed; source segments {seg}; layout v5.1.2 unverified vs real file"
    )
    if day.market == "DAM":
        return (
            f"{base}; source PT1H held per finer snapshot step inside each hour "
            "(exact: re-aggregates to the source)"
        )
    return (
        f"{base}; RESAMPLE: {day.resolution} averaged (equal steps, time-weighted) "
        "onto a coarser snapshot step, not exact; whole hours only"
    )


def native_semantics(day: CaisoDay, fetched: str) -> dict:
    """LG-03 manifest fields. DAM binds as `day_ahead`. RTM binds as `other`
    (no real-time product exists in `series_semantics.PRODUCTS`), so a
    day-ahead consumer refuses it."""
    edition = (
        f"fetched {fetched}; {_QUERY[day.market]} {day.market}; "
        f"sha256 {day.revision['sha256']}"
    )
    return {
        "unit": "USD/MWh",
        "currency": "USD",
        "basis": "nominal",
        "product": "day_ahead" if day.market == "DAM" else "other",
        "node": day.node,
        "interval_label": "period_start",
        "resolution": day.resolution,
        "timezone": "UTC",
        "revision": {
            "source_id": SOURCE_ID,
            "edition": edition,
            "resource_sha256": day.revision["sha256"],
            "locator": _locator(day),
        },
    }


def check_fetched(fetched: str | None, now: datetime | None = None) -> str:
    """The date the user downloaded the file (ISO), default today (UTC); never a future date."""
    today = (now or datetime.now(UTC)).date()
    if fetched is None:
        return today.isoformat()
    try:
        d = date.fromisoformat(fetched)
    except (TypeError, ValueError):
        raise _refuse(
            "caiso_bad_request", "fetched must be a date like 2026-12-19."
        ) from None
    if d > today or d.isoformat() != fetched:
        raise _refuse(
            "caiso_bad_request",
            "fetched must be a past or current date like 2026-12-19.",
        )
    return d.isoformat()


def store(
    db,
    org_id,
    day: CaisoDay,
    fetched: str,
    *,
    created_by=None,
    root: Path | None = None,
):
    """Store `day` in the org's Library and bind its manifest; returns the ref."""
    from services.library import series_semantics, series_store

    ref = series_store.put_series(
        db,
        org_id,
        series_name(day),
        day.series,
        series_meta(day, fetched),
        created_by=created_by,
        root=root,
    )
    return series_semantics.bind(
        db,
        org_id,
        ref,
        native_semantics(day, fetched),
        created_by=created_by,
        root=root,
    )
