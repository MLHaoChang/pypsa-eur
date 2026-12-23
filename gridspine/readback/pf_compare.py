"""PowerFactory result read-back and <1% comparison — the phase-1 oracle.
Manual flow: import the .raw in PowerFactory, run Newton-Raphson LF,
export bus results per the fixture README, drop the CSV, run the test."""

import math
from pathlib import Path

import numpy as np
import pandas as pd

from gridspine.schema.contracts import ContractError

#: The compared quantities of each export: every row needs a finite number.
BUS_VALUES = ("vm_pu", "va_degree")
BRANCH_VALUES = ("p_from_mw", "q_from_mvar")
#: How much of an uploaded cell, and how many names, a refusal repeats.
QUOTED_CHARS, QUOTED_NAMES = 60, 5
#: The largest magnitude a compared value may have: far above any real voltage,
#: angle or flow, and far below where an error overflows.
LARGEST = 1e9


def _label(pf_csv) -> str:
    """The file's name in a refusal; a buffer has none."""
    return Path(pf_csv).name if isinstance(pf_csv, (str, Path)) else "PowerFactory CSV"


def quoted(value) -> str:
    """An uploaded name or cell for a refusal, cut when it is long."""
    text = str(value)
    return text if len(text) <= QUOTED_CHARS else f"{text[:QUOTED_CHARS]}…"


def listed(names) -> str:
    """The first few of ``names`` (a branch is its triple), and how many more there are."""
    names = sorted(names, key=str)
    first = ["{}→{} ({})".format(*map(quoted, n)) if isinstance(n, tuple) else quoted(n) for n in names[:QUOTED_NAMES]]
    return ", ".join(first) + (f" and {len(names) - QUOTED_NAMES} more" if len(names) > QUOTED_NAMES else "")


def _number(cell) -> float:
    """The cell as a float, NaN when it is not a number. ``pd.to_numeric``
    raises on a whole number of 20 digits or more, or leaves it as text."""
    try:
        return math.nan if isinstance(cell, str) and "_" in cell else float(cell)
    except (TypeError, ValueError, OverflowError):
        return math.nan


def read_pf_csv(pf_csv, **kw) -> pd.DataFrame:
    """A PowerFactory export as a table, or a ContractError naming the file."""
    try:
        return pd.read_csv(pf_csv, **kw)
    except UnicodeError as exc:
        raise ContractError(f"{_label(pf_csv)} is not UTF-8 text: export it again as a UTF-8 CSV") from exc
    except pd.errors.EmptyDataError as exc:
        raise ContractError(f"{_label(pf_csv)} is empty") from exc
    except pd.errors.ParserError as exc:
        raise ContractError(f"{_label(pf_csv)} could not be read as a CSV: check that every row has "
                            "the same columns as the header.") from exc


def check_pf_rows(pf: pd.DataFrame, key, values, label: str) -> pd.DataFrame:
    """``pf`` with the compared columns as floats. Refuses an export without
    rows, a row without a name, or without a finite number up to ``LARGEST`` in
    a compared column, naming the file, the row and the column. A blank is refused, never
    skipped: a quantity that was not exported was not compared. Columns that are
    absent are the caller's to refuse."""
    if pf.empty:
        raise ContractError(f"{label} has no rows: nothing was compared")
    pf = pf.copy()
    for col in (c for c in key if c in pf.columns):
        blank = np.flatnonzero(pf[col].isna())
        if blank.size:
            raise ContractError(f"{label}: {col} is blank in data row {blank[0] + 1}")
    for col in (c for c in values if c in pf.columns):
        number = pf[col].map(_number).astype(float)
        bad = np.flatnonzero(~(number.abs() <= LARGEST))  # NaN is bad too
        if bad.size:
            given = pf[col].iloc[bad[0]]
            where = ", ".join(quoted(pf[c].iloc[bad[0]]) for c in key if c in pf.columns)
            what = (" is blank" if pd.isna(given) else
                    f": “{quoted(given)}” is not a finite number" if not np.isfinite(number.iloc[bad[0]]) else
                    f": “{quoted(given)}” is beyond ±{LARGEST:g}, which no real value reaches")
            more = f" (and {bad.size - 1} more)" if bad.size > 1 else ""
            raise ContractError(f"{label}: {col} at {where} (data row {bad[0] + 1}){what}{more}")
        pf[col] = number
    return pf


def check_pf_buses(pf: pd.DataFrame, label: str) -> pd.DataFrame:
    """``check_pf_rows`` for a bus export, which also lists each bus once and
    gives none a voltage of 0, or so near it that the relative error
    overflows. Buses are named as the file names them."""
    pf = check_pf_rows(pf, ["bus_name"], BUS_VALUES, label)
    if "bus_name" not in pf.columns:
        return pf
    twice = pf["bus_name"][pf["bus_name"].duplicated()].unique()
    if len(twice):
        raise ContractError(f"{label}: bus_name {listed(twice)} is listed more than once")
    if "vm_pu" not in pf.columns:
        return pf
    zero = np.flatnonzero(pf["vm_pu"].abs() < np.finfo(float).tiny)
    if zero.size:  # the relative error has no finite value there
        raise ContractError(f"{label}: vm_pu at {quoted(pf['bus_name'].iloc[zero[0]])} is {pf['vm_pu'].iloc[zero[0]]:g}: "
                            "a de-energised bus cannot be compared")
    return pf


def compare_lf(lf, pf_csv, vm_tol=0.01, va_tol_deg=0.5) -> pd.DataFrame:
    # A diverged LF carries an empty bus frame, which would otherwise surface
    # below as a bus-set mismatch and blame the fixture.
    if not lf.converged:
        raise ContractError("LF result not converged — nothing to compare")
    pf = read_pf_csv(pf_csv)
    missing = [c for c in ("bus_name", "vm_pu", "va_degree") if c not in pf.columns]
    if missing:
        # A hand-exported CSV with the wrong header otherwise fails as a bare
        # KeyError naming only the first column pandas happened to reach.
        raise ContractError(f"PowerFactory CSV missing required columns: {missing}")
    pf = check_pf_buses(pf, _label(pf_csv))
    pf = pf.set_index("bus_name")
    if set(pf.index) != set(lf.bus.index):
        raise ContractError(
            f"bus set mismatch: only-pandapower=[{listed(set(lf.bus.index) - set(pf.index))}] "
            f"only-powerfactory=[{listed(set(pf.index) - set(lf.bus.index))}]"
        )
    out = pd.DataFrame(index=lf.bus.index.copy())
    out["vm_pu_pp"] = lf.bus["vm_pu"]
    out["vm_pu_pf"] = pf["vm_pu"]
    out["vm_rel_err"] = (out["vm_pu_pp"] - out["vm_pu_pf"]).abs() / out["vm_pu_pf"].abs()
    out["va_degree_pp"] = lf.bus["va_degree"]
    out["va_degree_pf"] = pf["va_degree"]
    out["va_abs_err_deg"] = (out["va_degree_pp"] - out["va_degree_pf"]).abs()
    out["ok"] = (out["vm_rel_err"] < vm_tol) & (out["va_abs_err_deg"] < va_tol_deg)
    return out


# --- branch flows -----------------------------------------------------------
# The bus comparison above is keyed on a single name. A branch needs the whole
# (from_bus, to_bus, ckt) triple: parallel circuits share a bus pair and are
# distinguishable ONLY by the circuit id the .raw stamped on them, so joining
# on the pair alone would silently average two different circuits together.

BRANCH_KEY = ["from_bus", "to_bus", "ckt"]
#: Exactly the column set the fixture runbook tells the operator to export —
#: and deliberately the same six names, in the same order, as
#: ``gridspine.static.loadflow.BRANCH_FLOW_COLUMNS``, so the PowerFactory CSV
#: drops straight onto the pandapower frame with no translation step. The two
#: constants are NOT imported from one another (the engine cage keeps this
#: module pandas-only, with no pandapower import behind it); they are kept in
#: step by test_pf_compare.py and the runbook. Change one, change all three.
BRANCH_CSV_COLUMNS = BRANCH_KEY + ["p_from_mw", "q_from_mvar", "loading_percent"]


def _branch_indexed(df, side):
    missing = [c for c in BRANCH_CSV_COLUMNS if c not in df.columns]
    if missing:
        raise ContractError(
            f"{side} branch CSV missing required columns: {missing}"
        )
    out = df.copy()
    # `ckt` is a RAW text field, but a column of all-numeric ids reads back
    # from pandas as int64. Comparing that against the LF result's str keys
    # reports every branch as missing on BOTH sides — a key-set mismatch that
    # looks like a topology disagreement and is really a dtype.
    out["ckt"] = out["ckt"].astype(str).str.strip()
    for c in ("from_bus", "to_bus"):
        out[c] = out[c].astype(str).str.strip()
    out = out.set_index(BRANCH_KEY)
    if out.index.duplicated().any():
        # Equal key SETS do not imply equal key LISTS; a duplicated row would
        # fan the alignment out instead of failing.
        raise ContractError(
            f"duplicate branch keys in {side}: "
            f"{listed(set(out.index[out.index.duplicated()]))}"
        )
    return out


def compare_branch_flows(lf, pf_csv, p_tol=0.01, q_tol_mvar=5.0) -> pd.DataFrame:
    """Per-branch pandapower-vs-PowerFactory FROM-end flow comparison.

    `p_tol` is RELATIVE against the PowerFactory reading, whose magnitude is
    floored at 1 MW: a branch idling near zero otherwise divides a rounding
    difference by ~0 and reports thousands of percent. `q_tol_mvar` is
    absolute — reactive flow legitimately crosses zero, so a relative test
    there has no stable reference at all. `loading_percent` is carried
    through for the operator to eyeball; it is NOT part of `ok`, because it
    is a derived ratio against a rating the two tools may not agree on.
    """
    # Same guard as compare_lf: a diverged LF carries an empty branch frame,
    # which would otherwise surface below as a key-set mismatch and blame the
    # fixture for what is really a failed load flow.
    if not lf.converged:
        raise ContractError("LF result not converged — nothing to compare")
    pf = read_pf_csv(pf_csv)
    pf = _branch_indexed(check_pf_rows(pf, BRANCH_KEY, BRANCH_VALUES, _label(pf_csv)), "PowerFactory")
    pp_ = _branch_indexed(lf.branch_flow, "pandapower")
    if set(pf.index) != set(pp_.index):
        raise ContractError(
            f"branch set mismatch: only-pandapower=[{listed(set(pp_.index) - set(pf.index))}] "
            f"only-powerfactory=[{listed(set(pf.index) - set(pp_.index))}]"
        )
    out = pd.DataFrame(index=pp_.index.copy())
    out["p_from_mw_pp"] = pp_["p_from_mw"]
    out["p_from_mw_pf"] = pf["p_from_mw"]
    out["p_abs_err_mw"] = (out["p_from_mw_pp"] - out["p_from_mw_pf"]).abs()
    out["p_rel_err"] = out["p_abs_err_mw"] / out["p_from_mw_pf"].abs().clip(lower=1.0)
    out["q_from_mvar_pp"] = pp_["q_from_mvar"]
    out["q_from_mvar_pf"] = pf["q_from_mvar"]
    out["q_abs_err_mvar"] = (out["q_from_mvar_pp"] - out["q_from_mvar_pf"]).abs()
    out["loading_percent_pp"] = pp_["loading_percent"]
    out["loading_percent_pf"] = pf["loading_percent"]
    out["ok"] = (out["p_rel_err"] < p_tol) & (out["q_abs_err_mvar"] < q_tol_mvar)
    return out
