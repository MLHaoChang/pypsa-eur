"""
A connection energized in steps, in absolute MW (E2E demo plan 2026-10-14,
slice 8; gatekeeper review of #266).

A utility often energizes a connection in stages: 20 MW of a 40 MW import
until a substation is reinforced, say. As a per-unit `p_max_pu` on the Link
that schedule is a fraction of `p_nom`, and every consumer that rewrites
`p_nom` (the EH `import_cap` lever, the pack's `import_p_nom_mw` overlay, a
connection agreement's firm cap) silently rescales it: a 30 MW lever rung read
15 MW in the 20 MW year.

So the schedule is stored in MW, `links_t["eh_energization_mw"]`, and turned
into `p_max_pu` only for a solve (`apply_energization`, called by
`run_simulation` and undone after it): p_max_pu(t) = min(the Link's own
p_max_pu(t), E(t) / p_nom). A rewritten fixed `p_nom` then composes as
min(E, cap). A Link the solve sizes is held by a row in MW instead
(`schedule_rows`, chained by `solver_service.build_lp_chain`). The MC's sampled import unit composes hour by hour in MW
(`capped_mw`); the two-state boundary credit takes the horizon minimum and
discloses the minimum per period (`energized_mw_by_period`).
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import xarray as xr

ATTR = "eh_energization_mw"


def energization_frame(n) -> pd.DataFrame | None:
    """The MW schedule frame, or None when the network carries none."""
    links_t = getattr(n, "links_t", None)
    store = links_t.get(ATTR) if links_t is not None and hasattr(links_t, "get") else None
    if store is None or getattr(store, "empty", True):
        return None
    return store


def energized_links(n) -> list[str]:
    store = energization_frame(n)
    if store is None:
        return []
    return [str(c) for c in store.columns if c in n.links.index]


def energization_mw(n, link: str) -> np.ndarray | None:
    """E(t) in MW on the current snapshots, or None (no schedule). An hour
    with no value (NaN: a period added after the schedule was written) has
    no limit in that hour only; the other hours keep theirs."""
    store = energization_frame(n)
    if store is None or link not in store.columns:
        return None
    return store[link].reindex(n.snapshots).to_numpy(dtype=float)


def capped_mw(n, link: str, mw: np.ndarray) -> np.ndarray:
    """min(mw, E) hour by hour; an hour without a schedule value is not
    capped. The one composition every reader uses (the solve hook through
    ``apply_energization``, the MC's sampled import unit)."""
    e = energization_mw(n, link)
    mw = np.asarray(mw, dtype=float)
    if e is None:
        return mw
    return np.where(np.isfinite(e), np.minimum(mw, np.clip(e, 0.0, None)), mw)


def firm_energized_mw(n, link: str) -> float | None:
    """The horizon minimum of the schedule (the MW firm in every period)."""
    e = energization_mw(n, link)
    if e is None or not np.isfinite(e).any():
        return None
    return float(np.nanmin(e))


def energized_mw_by_period(n, link: str, *, highest: bool = False) -> dict[str, float] | None:
    """{period: the schedule's minimum in it} (one entry, "all", on a
    single-period axis), or None without a schedule. ``highest``: its maximum,
    infinite where an hour has no value, which is not capped."""
    e = energization_mw(n, link)
    if e is None or not np.isfinite(e).any():
        return None
    of = (lambda x: float(np.where(np.isnan(x), np.inf, x).max())) if highest else (lambda x: float(np.nanmin(x)))
    if isinstance(n.snapshots, pd.MultiIndex):
        level = n.snapshots.get_level_values(0)
        return {str(p): of(e[level == p]) for p in pd.unique(level)
                if np.isfinite(e[level == p]).any()}
    return {"all": of(e)}


def has_flat_schedule(n) -> bool:
    """Whether ``n`` has one period and a connection schedule with a value: a stored availability of such a network
    says that it counted the schedule (`study_chain.record.SCHEDULE_KEY`)."""
    return not isinstance(n.snapshots, pd.MultiIndex) and any(
        energized_mw_by_period(n, link) for link in energized_links(n))


def _base_pu(n, link: str) -> np.ndarray:
    ts = n.links_t.p_max_pu
    if link in ts.columns:
        return ts[link].reindex(n.snapshots).to_numpy(dtype=float)
    return np.full(len(n.snapshots), float(n.links.at[link, "p_max_pu"]))


def _steps(n, link: str) -> list[str]:
    """The links `link` is split into for a solve when it has size bounds per period, one per period it may be built
    in (``<link>@<period>``, `vintage_service.apply_vintage_bounds`). Outside the solve there are none."""
    periods = getattr(n, "investment_periods", ())
    return [f"{link}@{p}" for p in periods if f"{link}@{p}" in n.links.index] if built_in_steps(n, link) else []


def built_in_steps(n, link: str) -> bool:
    """Whether the solve splits `link` into steps."""
    from services.vintage_service import get_all_bounds

    return isinstance(n.snapshots, pd.MultiIndex) and bool(get_all_bounds(n).get("Link", {}).get(link))


def apply_energization(n):
    """Write p_max_pu = min(own p_max_pu, E/p_nom) on every scheduled Link of
    a fixed size, for one solve. Returns the undo (idempotent). A Link whose
    p_nom is not positive is left alone; an hour without a schedule value
    keeps its own p_max_pu.

    E/p_nom composes with a rewritten fixed p_nom (the import_cap lever, the
    pack overlay, a firm agreement without a fee). A Link the solve sizes has
    no p_nom to divide by yet: `schedule_rows` limits it in MW (E8-12), and so
    it does the steps of a Link with size bounds per period, which would
    otherwise copy this per-unit limit from it."""
    saved: dict[str, pd.Series | None] = {}
    for link in energized_links(n):
        e = energization_mw(n, link)
        p_nom = float(n.links.at[link, "p_nom"])
        if e is None or not p_nom > 0 or bool(n.links.at[link, "p_nom_extendable"]) or built_in_steps(n, link):
            continue
        ts = n.links_t.p_max_pu
        saved[link] = ts[link].copy() if link in ts.columns else None
        base = _base_pu(n, link)
        limit = capped_mw(n, link, base * p_nom) / p_nom
        n.links_t.p_max_pu[link] = limit

    done = {"v": False}

    def undo() -> None:
        if done["v"]:
            return
        for link, prev in saved.items():
            if prev is None:
                if link in n.links_t.p_max_pu.columns:
                    n.links_t.p_max_pu = n.links_t.p_max_pu.drop(columns=[link])
            else:
                n.links_t.p_max_pu[link] = prev
        done["v"] = True

    return undo


#: The LP rows of `schedule_rows`, one block per Link: ``Energization-<link>``.
ROW = "Energization"


def scheduled_groups(n, snapshots) -> list[tuple[str, list[str], pd.Series]]:
    """``(link, members, E)`` of every schedule the LP must hold as a row: the Link and its steps, and E in MW on
    the ``snapshots`` that have a value. Read from the network as the LP is built, after the agreement, the frozen
    sizes and the split into steps. Left out where `apply_energization` already holds it: a fixed Link whose own
    limit is within E. A Link that became fixed since (a myopic run's earlier period) is held here."""
    out = []
    for link in energized_links(n):
        e = pd.Series(energization_mw(n, link), index=n.snapshots).reindex(snapshots).dropna().clip(lower=0.0)
        if e.empty:
            continue
        members = [link, *_steps(n, link)]
        if not n.links.loc[members, "p_nom_extendable"].astype(bool).any():
            own = sum(pd.Series(_base_pu(n, m), index=n.snapshots) * float(n.links.at[m, "p_nom"]) for m in members)
            if (own.reindex(e.index) <= e * (1 + 1e-9) + 1e-9).all():
                continue
        out.append((link, members, e))
    return out


def schedule_rows(n, snapshots) -> None:
    """Hold each Link the solve sizes to its schedule: the flow into it, summed over its steps, is at most E(t) MW
    in every hour with a value (E8-12). PyPSA's own limit, p_max_pu x size, stays beside it. The schedule is an
    import limit: a reverse flow is not limited by it, as on a fixed Link."""
    for link, members, e in scheduled_groups(n, snapshots):
        var = n.model.variables["Link-p"]
        # PyPSA leaves a Link out of service out of the model.
        members = [m for m in members if m in var.indexes["name"]]
        if not members:
            continue
        at = np.flatnonzero(pd.Index(var.indexes["snapshot"]).isin(e.index))
        flow = var.sel(name=members).isel(snapshot=at)
        limit = xr.DataArray(e.to_numpy(dtype=float), dims=["snapshot"], coords={"snapshot": flow.coords["snapshot"]})
        n.model.add_constraints(flow.sum("name") <= limit, name=f"{ROW}-{link}")


def add_schedule_duals(n) -> None:
    """Add the schedule rows' shadow prices of the solve just run to ``links_t.mu_upper``, so an hour the schedule
    limits reads as binding on a sized Link as it does on a fixed one, whose schedule is in PyPSA's own limit.
    Before any rescale of the duals. No-op without rows or duals (a mixed-integer solve has none). Not for a run
    solved in windows: only its last window's model is left, and a fixed Link has no price there either."""
    m = getattr(n, "model", None) if energized_links(n) else None
    if m is None:
        return
    for link in energized_links(n):
        name = f"{ROW}-{link}"
        if name not in m.constraints or "dual" not in m.constraints[name]:
            continue
        dual = m.constraints[name].dual.to_series()
        # On the Link alone: its steps' outputs are summed onto it when they are merged back.
        mu = n.links_t.mu_upper
        old = mu[link] if link in mu.columns else pd.Series(0.0, index=n.snapshots)
        n.links_t.mu_upper[link] = old.reindex(n.snapshots).add(dual.reindex(n.snapshots), fill_value=0.0)


def wrap_lp(network, user_fn):
    """Compose ``extra_functionality`` with `schedule_rows`; ``user_fn`` itself when no Link has a schedule."""
    if not energized_links(network):
        return user_fn

    def wrapper(n, snapshots):
        if user_fn is not None:
            user_fn(n, snapshots)
        schedule_rows(n, snapshots)

    return wrapper


# ── One period's MW (template-e2e 02b) ─────────────────────────────────────
#
# Guided section 3 edits the schedule as one MW value per investment period.
# A period is written flat across its snapshots, and only a period that is
# already flat: a shaped one (an uploaded ramp, say) is refused with its range
# named, never scaled. The frame is edited in place: no column is created, no
# row is added, and its index and dtype stay as they are.

#: The key of the one period of a single-period axis (`energized_mw_by_period`).
ALL = "all"
#: The refusals of an MW value (the UX review's plain sentences, label "Connection limit (MW)").
NOT_A_NUMBER = "Connection limit: enter a number."
NOT_ABOVE_ZERO = "Connection limit: must be above 0 MW."


class EnergizationEditError(ValueError):
    """A per-period edit refused before anything was written: ``error_kind``
    is the typed kind, the message says why in plain words."""

    def __init__(self, error_kind: str, message: str):
        super().__init__(message)
        self.error_kind = error_kind
        self.message = message


def _period_masks(index) -> list[tuple[str, np.ndarray]]:
    """``[(period key, row mask)]`` over the frame's own index: each level-0
    period of a MultiIndex, or the one ``"all"`` of a single axis."""
    if isinstance(index, pd.MultiIndex):
        level = index.get_level_values(0)
        return [(str(p), np.asarray(level == p)) for p in pd.unique(level)]
    return [(ALL, np.ones(len(index), dtype=bool))]


def by_period(n, link: str) -> dict | None:
    """The schedule per period of the frame's own index, as stored:
    ``{"by_period": {period: MW | {"min", "max"} | None}}``. A flat period
    reads its one value; one that varies inside it (or has hours without a
    value) reads its ``{"min", "max"}`` (the frontend's read-only "varies"
    row); a period with no value at all reads None. None when the link has no
    schedule. The one reading the flow row, the run's freeze and its
    admission take."""
    store = energization_frame(n)
    if store is None or link not in store.columns:
        return None
    values = pd.to_numeric(store[link], errors="coerce").to_numpy(dtype=float)
    out: dict[str, float | dict | None] = {}
    for key, mask in _period_masks(store.index):
        v = values[mask]
        finite = v[np.isfinite(v)]
        if not finite.size:
            out[key] = None
        elif finite.size == v.size and finite.min() == finite.max():
            out[key] = float(finite[0])
        else:
            out[key] = {"min": float(finite.min()), "max": float(finite.max())}
    return {"by_period": out}


def schedule_digest(n) -> str | None:
    """A digest of the whole schedule frame (its links, index and every MW
    value), or None when no link carries a value: the investment case's key
    part (template-e2e 02b W2), so a case is never keyed without it."""
    import hashlib

    store = energization_frame(n)
    if store is None or not store.notna().any().any():
        return None
    h = hashlib.sha256(repr([str(c) for c in store.columns]).encode())
    h.update(pd.util.hash_pandas_object(store, index=True).to_numpy().tobytes())
    return h.hexdigest()[:32]


def all_by_period(n) -> dict[str, dict]:
    """``{link: by_period}`` for every scheduled Link ({} without one)."""
    return {link: by_period(n, link) for link in energized_links(n)}


def _period_mask(store: pd.DataFrame, period) -> tuple[np.ndarray, str]:
    """The rows of ``period`` in the frame's own index, and its key. A
    multi-period axis takes a level-0 value (an int, numpy's included, or its digits); a single
    axis takes only ``"all"`` or None."""
    index = store.index
    if isinstance(index, pd.MultiIndex):
        masks = dict(_period_masks(index))
        # An int period may come from the index itself (np.int64); a float, bool or Decimal never.
        if isinstance(period, bool) or not isinstance(period, (int, np.integer, str)) or str(period) not in masks:
            raise EnergizationEditError(
                "energization_unknown_period",
                f"Choose one of the schedule's periods: {', '.join(masks)}.")
        return masks[str(period)], str(period)
    if period is not None and period != ALL:
        raise EnergizationEditError(
            "energization_unknown_period",
            "This network has one period: set the schedule for all of it (period \"all\").")
    return np.ones(len(index), dtype=bool), ALL


def plan_period_mw(n, link: str, period, mw) -> dict:
    """Check one period's edit without writing: EnergizationEditError, or what
    `set_period_mw` writes (``mask``, ``period``, ``mw``, ``previous_mw``,
    ``p_nom_mw``, ``note``)."""
    # bool first: True is an int, and would read as 1 MW.
    if isinstance(mw, bool) or not isinstance(mw, (int, float, np.integer, np.floating)):
        raise EnergizationEditError("energization_invalid_mw", NOT_A_NUMBER)
    value = float(mw)
    if not np.isfinite(value):
        raise EnergizationEditError("energization_invalid_mw", NOT_A_NUMBER)
    if value <= 0:
        raise EnergizationEditError("energization_invalid_mw", NOT_ABOVE_ZERO)
    store = energization_frame(n)
    if store is None or link not in store.columns or link not in n.links.index:
        # Never created here: a schedule is the template's, or an upload's.
        raise EnergizationEditError(
            "energization_no_schedule", f"The link {link} has no energization schedule to edit.")
    if store[link].dtype.kind != "f":
        raise EnergizationEditError(
            "energization_no_schedule",
            f"The energization schedule of {link} is not stored as MW numbers.")
    mask, key = _period_mask(store, period)
    current = store[link].to_numpy(dtype=float)[mask]
    finite = current[np.isfinite(current)]
    if finite.size and (finite.size != current.size or finite.min() != finite.max()):
        # Never scaled: the range is named and the network is where it is set.
        # A period flat apart from hours without a value says so, not "varies 15–15".
        label = "The period" if key == ALL else key
        shape = (f"varies {finite.min():g}–{finite.max():g} MW" if finite.min() != finite.max()
                 else f"has hours without a value ({finite.min():g} MW in the others)")
        raise EnergizationEditError("energization_period_not_flat", f"{label} {shape}: set it on the network.")
    p_nom = float(n.links.at[link, "p_nom"])
    note = None
    if value > p_nom:
        # The per-period value is the energized (study) limit; p_nom is the link's rating.
        note = f"This is above the link's rating ({p_nom:g} MW): it doesn't raise the link's capacity."
    return {"mask": mask, "period": key, "mw": value,
            "previous_mw": float(finite[0]) if finite.size else None,
            "p_nom_mw": p_nom, "note": note}


def set_period_mw(n, link: str, period, mw) -> dict:
    """Set ``link``'s schedule to ``mw`` MW in one period, flat across that
    period's snapshots (``period`` a level-0 value of a multi-period axis;
    ``"all"`` or None on a single one). Refused with EnergizationEditError
    and the frame untouched. The caller holds the network lock. Returns
    ``{link, period, mw, previous_mw, p_nom_mw, note, series}``; ``note``
    says when ``mw`` is above the link's ``p_nom``, which the schedule does
    not raise; ``series`` is the period's rows as written."""
    plan = plan_period_mw(n, link, period, mw)
    store = energization_frame(n)
    store.loc[plan["mask"], link] = plan["mw"]
    return {"link": link, **{k: plan[k] for k in ("period", "mw", "previous_mw", "p_nom_mw", "note")},
            "series": store.loc[plan["mask"], link].copy()}
