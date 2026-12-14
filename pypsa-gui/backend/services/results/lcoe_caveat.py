# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The caveat under an implausibly high "LCOE (real)" (te-24, owner decision LCOE-CAVEAT-1).

Above one fixed bound the figure keeps its value and gains one muted sentence. The
sentence names the bound. It gives a cause only when that cause is true for this
project: an EH site template with a must-stay-on share whose design holds genset
capacity (UX 32 rule 53). Any other case gets the neutral line. The headline card
carries the sentence, so the Guided tile, the Expert strip and Investment's
"LCOE (real)" row all show the same words.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

# Owner decision LCOE-CAVEAT-1 (option A): one fixed bound, in EUR per MWh.
LCOE_CAVEAT_BOUND_EUR_PER_MWH = 300.0

# The fuels the generic EH site builds its gensets on (`project_templates.eh_site._FUEL`).
BACKUP_CARRIERS = frozenset({"gas", "diesel"})

# The site-type words as the generic EH site names them (`eh_site._LABEL`), lower case.
_SITE_WORD = {
    "industrial": "an industrial plant",
    "commercial": "a commercial building",
    "hospital": "a hospital",
    "campus": "a campus",
}


def _bound_words() -> str:
    from services.reports.chapters import fmt_eur_short

    return f"Above {fmt_eur_short(LCOE_CAVEAT_BOUND_EUR_PER_MWH)}/MWh"


def critical_share(template: dict | None) -> float | None:
    """The generic EH site's must-stay-on share, None when the template has none."""
    params = (template or {}).get("params")
    share = params.get("critical_share") if isinstance(params, dict) else None
    if (
        (template or {}).get("site_type")
        and isinstance(share, (int, float))
        and share > 0
    ):
        return float(share)
    return None


# Owner decision TE52-RARE-1: the backup "rarely runs" when the costed gensets produce
# power in under this share of solved hours, snapshot-weighted.
RARELY_RUNS_SHARE = 0.05

# Output at or below this (MW, summed over the costed gensets) is solver noise, not running.
RUN_TOL_MW = 0.001


def _costed_backup(n) -> pd.DataFrame:
    """The costed gensets: gas and diesel Generators with a capital or marginal cost
    (static or series). A genset with neither adds nothing to the figure, so it does
    not count (te-e2e 52; GK nit on #2117): the cause sentence says the figure
    includes the backup's cost."""
    gens = getattr(n, "generators", None)
    # No Generators, or none with a carrier: no gensets.
    if gens is None or "carrier" not in gens.columns:
        return pd.DataFrame()
    costed = pd.Series(False, index=gens.index)
    for c in ("capital_cost", "marginal_cost"):
        if c in gens.columns:
            costed |= pd.to_numeric(gens[c], errors="coerce").fillna(0) > 0
    # A fuel price given as a series (static marginal_cost 0) is a cost too (GK A C1).
    series = getattr(getattr(n, "generators_t", None), "marginal_cost", None)
    if isinstance(series, pd.DataFrame):
        priced = series.apply(pd.to_numeric, errors="coerce").gt(0).any()
        costed |= priced.reindex(gens.index, fill_value=False).astype(bool)
    return gens[gens["carrier"].astype(str).isin(BACKUP_CARRIERS) & costed]


def backup_mw(n) -> float:
    """The costed genset capacity in the design: the costed gensets' optimised
    capacity, or their entered capacity where the run did not optimise it."""
    sel = _costed_backup(n)
    if sel.empty:
        return 0.0
    col = "p_nom_opt" if "p_nom_opt" in sel.columns else "p_nom"
    vals = sel[col].fillna(sel["p_nom"]) if col == "p_nom_opt" else sel[col]
    return float(vals.clip(lower=0).sum())


def backup_run_share(n) -> float | None:
    """The share of hours in which the costed gensets together produce power, weighted
    by `snapshot_weightings['generators']` (TE52-RARE-1). None whenever the dispatch is
    in doubt (GK A (53) 3, (54) 1): no costed genset, one of them without a dispatch
    column, any output missing or infinite, or any weight missing, non-finite or negative."""
    sel = _costed_backup(n)
    p = getattr(getattr(n, "generators_t", None), "p", None)
    if sel.empty or not isinstance(p, pd.DataFrame):
        return None
    if not sel.index.isin(p.columns).all():
        return None
    disp = p[list(sel.index)].apply(pd.to_numeric, errors="coerce")
    if disp.empty or not np.isfinite(disp.to_numpy(dtype=float)).all():
        return None
    # Hours are the generator weights; 'objective' carries the period discount, so it is
    # never read (GK A (53) 1). With no generator weights each snapshot is one hour.
    sw = getattr(n, "snapshot_weightings", None)
    weights = pd.Series(1.0, index=p.index)
    if isinstance(sw, pd.DataFrame) and "generators" in sw.columns:
        weights = pd.to_numeric(sw["generators"], errors="coerce").reindex(p.index)
    if not (np.isfinite(weights).all() and (weights >= 0).all()):
        return None
    total = float(weights.sum())
    if not total > 0:
        return None
    # Per genset, a negative output (a sign quirk) never cancels another genset's run.
    running = disp.clip(lower=0).sum(axis=1) > RUN_TOL_MW
    return float(weights[running].sum()) / total


def lcoe_caveat(value, unit, *, template: dict | None, n) -> str | None:
    """The sentence under an LCOE above the bound, or None.

    Only a figure in EUR per MWh is compared: the bound is in EUR, and no exchange
    rate is guessed."""
    if not isinstance(value, (int, float)) or unit != "EUR/MWh":
        return None
    if not value > LCOE_CAVEAT_BOUND_EUR_PER_MWH:
        return None
    site = _SITE_WORD.get(str((template or {}).get("site_type")), "a site like this")
    if critical_share(template) is not None and backup_mw(n) > 0:
        # Only what is checked: the gensets are in the design, so their cost is in the
        # figure (GK B3). How often they run is claimed only when the dispatch shows
        # it under the owner's share (TE52-RARE-1).
        share = backup_run_share(n)
        rarely = share is not None and share < RARELY_RUNS_SHARE
        runs = (
            f". The backup runs in under {RARELY_RUNS_SHARE:.0%} of hours"
            if rarely
            else ""
        )
        return (
            f"{_bound_words()}, high for {site}: the figure includes the cost of "
            f"the backup kept for the critical load{runs}."
        )
    return f"{_bound_words()}, high for {site}."
