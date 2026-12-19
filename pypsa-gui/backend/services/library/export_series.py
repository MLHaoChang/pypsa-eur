"""
A flat export price series in the Library (IC U1 follow-up, item e; plan "one engine, two
faces" §4 rule C3).

IC prices export only through `CommercialConfig.export_price_ref`, a Library series in the
org. A constant export price (the guided study's, or a defaults-pack tariff's
`meta.export.price_per_mwh`) is minted here as a flat series ON THE PROJECT'S SNAPSHOT AXIS,
so `commercial.binding.bind_commercial` aligns it one to one and covers every snapshot:

    ref = put_flat_export_series(db, org_id, f"study_{sid}_export", 40.0,
                                 snapshots=n.snapshots, source=pack.stamp)
    commercial["export_price_ref"] = ref.model_dump()

The series is stored naive when the snapshots are naive, which `align_to_snapshots` reads on
the snapshot clock in both timezone modes (with `commercial.timezone` set, naive snapshots are
UTC; without it they are the site clock), so a flat price is never shifted. A multi-period
snapshot MultiIndex contributes its UNIQUE timestamps (a weather year repeated in every
investment period is minted once), which must be increasing.

With the price's `currency` (the tariff's, which the flat price is in) and an axis whose
timezone and step can be read (a tz-aware index with one regular step), the series is also
bound to a semantic manifest (LG-03): `{currency}/MWh`, product `other`, period-start labels.
Anything not derivable binds nothing (no guessed timezone, step or currency) and the ref
stays semantics-free, as before.

Minting is idempotent on content (`put_series`): the same price on the same axis returns the
same version; a changed price is the next version. `put_series` ROLLS BACK `db` on a version
race, so the caller must not hold other unsaved work in the same session.
"""

from __future__ import annotations

import math
import re
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from uuid import UUID

import numpy as np
import pandas as pd
from sqlalchemy.orm import Session as DBSession

from models.commercial import PriceSeriesRef
from services.library import series_store

__all__ = ["FLAT_EXPORT_NOTE", "put_flat_export_series"]

FLAT_EXPORT_NOTE = "flat_export_price"


def _axis(snapshots) -> pd.DatetimeIndex:
    if isinstance(snapshots, pd.MultiIndex):
        # A multi-period network may repeat one weather year in every period
        # (`set_investment_periods([2030, 2040])`): mint each timestamp ONCE.
        # `align_to_snapshots` maps the deduplicated series onto every repeat.
        idx = pd.DatetimeIndex(snapshots.get_level_values(-1)).unique()
    else:
        idx = pd.DatetimeIndex(snapshots)
    if len(idx) == 0:
        raise ValueError(
            "snapshots are empty: a flat export series needs the axis it covers"
        )
    if not idx.is_monotonic_increasing or idx.has_duplicates:
        raise ValueError("snapshots must be strictly increasing timestamps")
    return idx


_NS = {"D": 86_400_000_000_000, "H": 3_600_000_000_000, "M": 60_000_000_000}


def _resolution(idx: pd.DatetimeIndex) -> str | None:
    """The ISO-8601 step of a regular axis (PT15M, PT1H, P1D), else None."""
    if len(idx) < 2:
        return None
    steps = np.unique(np.diff(idx.asi8))
    if len(steps) != 1:
        return None
    step = int(steps[0])
    for unit, ns in _NS.items():
        if step % ns == 0:
            return f"P{step // ns}D" if unit == "D" else f"PT{step // ns}{unit}"
    return None


def _timezone(idx: pd.DatetimeIndex) -> str | None:
    """The IANA name of a tz-aware axis' zone, else None (naive, or a fixed offset)."""
    if idx.tz is None:
        return None
    name = str(idx.tz)  # a zoneinfo or pytz zone prints its IANA name
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return None
    return name


def _semantic_fields(
    idx: pd.DatetimeIndex, price: float, currency: str | None, source: str
) -> dict | None:
    """The manifest fields of a flat price on `idx`, or None when any is not derivable."""
    resolution, tz = _resolution(idx), _timezone(idx)
    if not (currency and re.fullmatch(r"[A-Z]{3}", currency) and resolution and tz):
        return None
    return {
        "unit": f"{currency}/MWh",
        "currency": currency,
        "product": "other",
        "interval_label": "period_start",
        "resolution": resolution,
        "timezone": tz,
        "revision": {"source_id": source, "edition": f"{price:g} {currency}/MWh"},
    }


def put_flat_export_series(
    db: DBSession,
    org_id: UUID,
    name: str,
    eur_per_mwh: float,
    *,
    snapshots,
    source: str = "flat export price",
    vintage_year: int | None = None,
    description: str | None = None,
    currency: str | None = None,
    created_by: UUID | None = None,
    root: Path | None = None,
) -> PriceSeriesRef:
    """Store `eur_per_mwh` (EUR/MWh, the unit `ic_export_price` is in; may be negative)
    at every timestamp of `snapshots` as Library series `name`, and return the ref
    `CommercialConfig.export_price_ref` takes. Refuses a non-finite or non-numeric price
    and an empty or unordered axis BEFORE anything is written. `currency`: the ISO code the
    price is in; with a derivable axis the ref also carries its semantic manifest."""
    if isinstance(eur_per_mwh, bool) or not isinstance(
        eur_per_mwh, (int, float, np.number)
    ):
        raise TypeError(
            f"eur_per_mwh must be a number, got {type(eur_per_mwh).__name__}"
        )
    price = float(eur_per_mwh)
    if not math.isfinite(price):
        raise ValueError(f"eur_per_mwh must be finite, got {eur_per_mwh!r}")
    idx = _axis(snapshots)
    series = pd.Series(np.full(len(idx), price), index=idx, name=name)
    # The stored unit names the price's own currency when one is stated (LG-03),
    # so the Library meta never contradicts the bound manifest; else EUR, as before.
    money = currency if currency and re.fullmatch(r"[A-Z]{3}", currency) else "EUR"
    meta = {
        "source": source,
        "vintage_year": vintage_year,
        "unit": f"{money}/MWh",
        "label": f"Flat export price {price:g} {money}/MWh",
        "description": description,
        "notes": [FLAT_EXPORT_NOTE],
    }
    ref = series_store.put_series(
        db, org_id, name, series, meta, created_by=created_by, root=root
    )
    fields = _semantic_fields(idx, price, currency, source)
    if fields is None:
        return ref
    from services.library import series_semantics

    return series_semantics.bind(
        db, org_id, ref, fields, created_by=created_by, root=root
    )
