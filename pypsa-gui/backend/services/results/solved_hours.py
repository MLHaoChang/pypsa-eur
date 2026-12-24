# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Which hours of an AC power flow have a solution: the one source for every reader of its results (E2-02, E2-12).

In an hour without one, PyPSA leaves the last trial values in the flow tables, some of them finite. `mask` empties
those hours when a table is read, so no figure can count them; what is stored stays as the flow left it. An hour whose
convergence is not recorded counts as not solved, as in `services.loadflow_summary`.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from services.results import stored_flow

#: Hours without a solution that `summary` names; its counts cover all of them.
MAX_NAMED = 50
#: Tables of the AC record that the optimisation wrote and the flow does not change.
_NOT_THE_FLOWS = (
    "loss",
    "mu_upper",
    "mu_lower",
    "status",
    "start_up",
    "shut_down",
    "state_of_charge",
    "e",
    "marginal_price",
)


def flags(state, snapshots) -> np.ndarray:
    """One bool for each snapshot, from the solver state's `ac_pf_convergence_list`."""
    rows = state.get("ac_pf_convergence_list")
    if not isinstance(rows, list) or len(rows) != len(snapshots):
        return np.zeros(len(snapshots), dtype=bool)
    return np.array(
        [isinstance(r, dict) and r.get("ok") is True for r in rows], dtype=bool
    )


def mask(df, key: str, state, snapshots):
    """The AC table ``key`` ('lines_t.p0') with the hours without a solution missing."""
    if not isinstance(df, pd.DataFrame) or key.rpartition(".")[2] in _NOT_THE_FLOWS:
        return df
    ok = flags(state, snapshots)
    if ok.all():
        return df
    return df.where(
        pd.Series(ok, index=snapshots).reindex(df.index, fill_value=False), np.nan
    )


def summary(state, snapshots) -> dict:
    """How many hours the AC figures cover, and which ones they leave out."""
    ok = flags(state, snapshots)
    rows = state.get("ac_pf_convergence_list")
    named = []
    if isinstance(rows, list) and len(rows) == len(ok):
        named = [
            {"snapshot": r["snapshot"], "period": r["period"]}
            for r, stored, solved in zip(stored_flow.rows(rows), rows, ok)
            if not solved and isinstance(stored, dict)
        ]
    return {"total": len(ok), "solved": int(ok.sum()), "left_out": named[:MAX_NAMED]}
