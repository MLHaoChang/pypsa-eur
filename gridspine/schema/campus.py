"""The campus hourly tables (plan C2).

``campus_hourly.csv`` has one row per ``(unit_id, period, hour)``:

* ``p_mw`` is the power injected at the unit's bus. A load or a charging
  battery is negative.
* ``status`` is 1 if the asset exists in that investment period, else 0.
  A unit with status 0 carries no power.

``campus_pcc.csv`` has one row per ``(period, hour)``:

* ``weight`` is the hour's snapshot weighting, the hours of the year it
  stands for.
* ``import_mw`` is the capacity-expansion model's own net import at the
  PCC. It is negative when the campus exports. The AC load flow computes
  the real figure, losses included; this one ranks the hours (plan C3).
* ``tie_open`` (optional) is True in an hour when the solve left nothing at
  the PCC able to carry power then (``producers.campus.pcc_tie_open``):
  there is no islanding event to judge in that hour. A table without the
  column, or a cell that is not a clear true or false, reads as closed, so
  the hour is judged as it always was (fail closed).

pandas only, like every other contract in ``schema/``.
"""
import numpy as np
import pandas as pd

from gridspine.schema.contracts import ContractError
from gridspine.schema.refusal import short

HOURLY_COLUMNS = ("unit_id", "period", "hour", "p_mw", "status")
PCC_COLUMNS = ("period", "hour", "weight", "import_mw")
#: Optional ``campus_pcc.csv`` column: the solved tie state per hour.
PCC_TIE_OPEN = "tie_open"
HOURLY_CSV = "campus_hourly.csv"
PCC_CSV = "campus_pcc.csv"

#: Preferred transformer ratings in MVA (R10 series).
STANDARD_MVA = (0.1, 0.16, 0.25, 0.4, 0.63, 1.0, 1.6, 2.5, 4.0, 6.3, 10.0, 16.0, 20.0, 25.0,
                31.5, 40.0, 50.0, 63.0, 80.0, 100.0, 125.0, 160.0, 200.0, 250.0, 315.0,
                400.0, 500.0, 630.0, 800.0, 1000.0)

#: MW tolerance for "carries no power".
P_TOL_MW = 1e-6

#: The PCC exchange (MW) a normally open tie may show in any hour: the
#: solver's noise, not power through the tie. Also the most a PCC Link may
#: be able to carry in an hour (solved rating × per-unit limit) and still
#: count as open then (``tie_open``).
TIE_OPEN_TOL_MW = 0.01

_TRUE = frozenset({"true", "1", "1.0"})


#: A sentence shows this many characters of a name, and this many names.
QUOTED_CHARS, QUOTED_NAMES = 60, 5


def clipped(name) -> str:
    """A name for a sentence, cut when it is long."""
    text = str(name)
    return text if len(text) <= QUOTED_CHARS else f"{text[:QUOTED_CHARS]}…"


def quoted(names) -> str:
    """The names for a sentence: “a”, “b” and “c”. Of many, the first few and how many more there are."""
    names = list(names)
    words = [f"“{clipped(x)}”" for x in names[:QUOTED_NAMES]]
    if len(names) > QUOTED_NAMES:
        words.append(f"{len(names) - QUOTED_NAMES} more")
    return " and ".join([", ".join(words[:-1]), words[-1]] if len(words) > 1 else words)


def _tie_flag(v) -> bool:
    """One ``tie_open`` cell: True only for a clear true; anything else
    (false, empty, NaN, junk) is closed (fail closed)."""
    if isinstance(v, (bool, np.bool_)):
        return bool(v)
    return str(v).strip().lower() in _TRUE


def _integral(out, col, where):
    v = pd.to_numeric(out[col], errors="coerce")
    if v.isna().any() or (v % 1 != 0).any():
        raise ContractError(f"{where}: {col} must be integral")
    out[col] = v.astype("int64")


def _finite(out, col, where):
    v = pd.to_numeric(out[col], errors="coerce")
    if not np.isfinite(v).all():
        raise ContractError(f"{where}: {col} must be finite")
    out[col] = v.astype("float64")


def validate_hourly(df: pd.DataFrame) -> pd.DataFrame:
    where = "campus hourly table"
    missing = [c for c in HOURLY_COLUMNS if c not in df.columns]
    if missing:
        raise ContractError(f"{where} missing columns: {missing}")
    out = df[list(HOURLY_COLUMNS)].copy()
    if out["unit_id"].isna().any():
        raise ContractError(f"{where}: null unit_id")
    out["unit_id"] = out["unit_id"].astype(str)
    for col in ("period", "hour", "status"):
        _integral(out, col, where)
    _finite(out, "p_mw", where)
    if (out["hour"] < 0).any():
        raise ContractError(f"{where}: hour must be non-negative")
    bad = ~out["status"].isin((0, 1))
    if bad.any():
        raise ContractError(f"{where}: status must be 0 or 1, got {sorted(int(s) for s in out.loc[bad, 'status'].unique())}")
    off = (out["status"] == 0) & (out["p_mw"].abs() > P_TOL_MW)
    if off.any():
        raise ContractError(f"{where}: units with status 0 carry power: {sorted(out.loc[off, 'unit_id'].unique())}")
    dup = out.duplicated(subset=["unit_id", "period", "hour"])
    if dup.any():
        raise ContractError(f"{where}: duplicate (unit_id, period, hour) rows: {out.loc[dup, ['unit_id', 'period', 'hour']].values.tolist()[:5]}")
    return out


def validate_pcc(df: pd.DataFrame) -> pd.DataFrame:
    where = "campus PCC table"
    missing = [c for c in PCC_COLUMNS if c not in df.columns]
    if missing:
        raise ContractError(f"{where} missing columns: {missing}")
    out = df[list(PCC_COLUMNS)].copy()
    for col in ("period", "hour"):
        _integral(out, col, where)
    for col in ("weight", "import_mw"):
        _finite(out, col, where)
    out[PCC_TIE_OPEN] = (df[PCC_TIE_OPEN].map(_tie_flag).astype(bool) if PCC_TIE_OPEN in df.columns
                         else pd.Series(False, index=out.index, dtype=bool))
    if (out["weight"] <= 0).any():
        raise ContractError(f"{where}: weight must be positive")
    dup = out.duplicated(subset=["period", "hour"])
    if dup.any():
        raise ContractError(f"{where}: duplicate (period, hour) rows")
    return out


#: The fields of a vendor (black-box) model reference (GC-01, TRGC 01/02):
#: the file's name, the simulation tool it runs in, the model's name in that
#: tool, its version and the file's SHA-256. GridSpine stores the reference
#: and never opens or parses the file.
VENDOR_MODEL_FIELDS = ("file", "tool", "model", "version", "sha256")
_HEX = frozenset("0123456789abcdef")


def check_vendor_models(block, kinds) -> dict:
    """The campus's optional ``vendor_models`` block, ``{unit_kind:
    {file, tool, model, version, sha256}}``, checked and copied. ``kinds``
    are the unit kinds a reference may name. Every field is required and a
    non-empty string; ``sha256`` is 64 hex digits (lower-cased). Refused,
    naming the kind and field: an unknown kind, an unknown, missing or empty
    field, a bad hash."""
    if block is None:
        return {}
    if not isinstance(block, dict):
        raise ContractError("vendor_models: must be a mapping {unit_kind: reference}")
    out = {}
    for kind, ref in block.items():
        where = f"vendor_models.{kind}"
        if kind not in kinds:
            raise ContractError(f"{where}: unknown unit kind {short(kind)}; allowed {sorted(kinds)}")
        if not isinstance(ref, dict):
            raise ContractError(f"{where}: must be a mapping of {list(VENDOR_MODEL_FIELDS)}")
        unknown = sorted(set(ref) - set(VENDOR_MODEL_FIELDS), key=str)
        if unknown:
            raise ContractError(f"{where}: unknown field(s) {short(unknown)}; allowed {list(VENDOR_MODEL_FIELDS)}")
        missing = [f for f in VENDOR_MODEL_FIELDS if f not in ref]
        if missing:
            raise ContractError(f"{where}: missing field(s) {missing}")
        clean = {}
        for f in VENDOR_MODEL_FIELDS:
            v = ref[f]
            if not isinstance(v, str) or not v.strip():
                raise ContractError(f"{where}.{f}: must be a non-empty string")
            clean[f] = v.strip()
        sha = clean["sha256"].lower()
        if len(sha) != 64:
            raise ContractError(f"{where}.sha256: must be 64 hex digits, got {len(sha)} characters")
        if not set(sha) <= _HEX:
            raise ContractError(f"{where}.sha256: must be 64 hex digits, got non-hex {sorted(set(sha) - _HEX)}")
        clean["sha256"] = sha
        out[kind] = clean
    return out


#: A genset's optional torsional modes (GC-01c), the key under ``units.<genset>``.
TORSIONAL_MODES_KEY = "torsional_modes_hz"


def check_torsional_modes(where, entries, f0, sources) -> list:
    """A genset's ``torsional_modes_hz``: a non-empty list of ``{value,
    source}`` entries, each a finite number in (0, ``f0``) Hz with ``source``
    in ``sources``. Returns ``[(Hz, source)]`` in the given order. Refused,
    naming ``<where>.torsional_modes_hz[i]``: not a list, an empty list, an
    entry that is not exactly ``{value, source}``, an unknown source, a bool or
    other non-number, a non-finite value, a value <= 0 or >= f0."""
    key = f"{where}.{TORSIONAL_MODES_KEY}"
    if not isinstance(entries, list):
        raise ContractError(f"{key}: must be a list of {{value, source}} frequencies, got {type(entries).__name__}")
    if not entries:
        raise ContractError(f"{key}: give at least one mode, or leave the key out")
    out = []
    for i, entry in enumerate(entries):
        at = f"{key}[{i}]"
        if not isinstance(entry, dict) or set(entry) != {"value", "source"}:
            raise ContractError(f"{at} must be a mapping with exactly 'value' and 'source', got {short(entry)}")
        if not isinstance(entry["source"], str) or entry["source"] not in sources:
            raise ContractError(f"{at} has unknown source {short(entry['source'])}; allowed {sorted(sources)}")
        v = entry["value"]
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise ContractError(f"{at} value must be a number, got {short(v)}")
        if not 0 < v < f0:  # also false for NaN and +-inf
            raise ContractError(f"{at} must be a finite frequency in (0, {f0:g}) Hz, got {short(v)}")
        out.append((float(v), entry["source"]))
    return out
