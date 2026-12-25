"""
The investment case's sensitivities (business-case 20; owner decision
TRIAGE-1201: a re-solve per step).

Five drivers, each stepped low and high from the base case, one driver at a
time; every step re-solves the dispatch of a copy of the saved project and
re-prices the investment case on it (`services.ic_sensitivity`, one
run-queue job per step, chained). This module holds what needs no network:

* `DRIVERS` — the drivers and their step sizes, stated on the record;
* the finance-input and contract steps (`ppa_step`, `discount_rate_step`,
  `degradation_step`) — the network steps (capex, opex) are in
  `services.ic_sensitivity`, which may read the solver;
* the record store, `<project>/investment_sensitivity.json`, read-modify-write
  under one lock and replaced atomically. A write names its run: a job of an
  older run never writes over a newer one (GK B (80) condition 4).

Like every `services.finance` module it never imports `services.results`,
`services.solver*`, `routers` or `services.pypsa_service`.
"""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from services.commercial.lp_bindings import same_party

RECORD_FILE = "investment_sensitivity.json"
SIDES = ("low", "high")


@dataclass(frozen=True)
class Driver:
    key: str
    label: str
    step: float
    # "relative": × (1 ± step); "points": + / − step on a rate (a fraction).
    mode: str
    # How the step is stated: "%" (relative), "pp" (a rate), "pp/yr" (a yearly rate).
    unit: str


DRIVERS: tuple[Driver, ...] = (
    Driver("ppa_price", "PPA price", 0.10, "relative", "%"),
    Driver("capex", "Capex", 0.15, "relative", "%"),
    Driver("opex", "Opex", 0.15, "relative", "%"),
    Driver("discount_rate", "Discount rate", 0.01, "points", "pp"),
    Driver("degradation", "Degradation", 0.0025, "points", "pp/yr"),
)
DRIVER_BY_KEY = {d.key: d for d in DRIVERS}
# The order the chain runs the steps in, and the record's step keys.
STEP_KEYS: tuple[str, ...] = tuple(f"{d.key}:{s}" for d in DRIVERS for s in SIDES)


class StepRefused(ValueError):
    """A step that cannot be taken on this case, with a plain reason."""

    def __init__(self, code: str, reason: str):
        super().__init__(reason)
        self.code = code
        self.reason = reason


def split_key(key: str) -> tuple[Driver, str]:
    driver, _, side = key.partition(":")
    if driver not in DRIVER_BY_KEY or side not in SIDES:
        raise ValueError(f"unknown sensitivity step: {key}")
    return DRIVER_BY_KEY[driver], side


def signed_step(key: str) -> float:
    """The step with its sign: −step for low, +step for high."""
    d, side = split_key(key)
    return -d.step if side == "low" else d.step


def factor(key: str) -> float:
    """A relative driver's multiplier, 1 ± step."""
    d, _ = split_key(key)
    if d.mode != "relative":
        raise ValueError(f"{d.key} is not a relative driver")
    return 1.0 + signed_step(key)


# ── the steps that need no network ─────────────────────────────────────────


def ppa_step(commercial: dict, owner: str, f: float) -> tuple[dict, list[str]]:
    """(the commercial config — JSON, as stored — with every PPA the owner is
    a party to priced × `f`, the ids of the contracts touched). A
    fixed-price PPA's `price` scales; a market-plus-premium PPA's
    `premium_eur_per_mwh` does (its price is the market's). Refused
    `no_ppa_contract` when the owner has no PPA, or only ones priced at zero."""
    touched: list[str] = []
    zero: list[str] = []
    contracts = []
    for c in commercial.get("contracts") or []:
        if c.get("type", "ppa") == "ppa" and (
            same_party(c.get("seller"), owner) or same_party(c.get("buyer"), owner)
        ):
            field = (
                "premium_eur_per_mwh"
                if c.get("pricing") == "market_plus_premium"
                else "price"
            )
            if c.get(field):  # a price of 0 stays 0: nothing to change
                c = {**c, field: float(c[field]) * f}
                touched.append(str(c.get("id")))
            elif c.get(field) is not None:
                zero.append("premium" if field != "price" else "price")
        contracts.append(c)
    if not touched and zero:
        raise StepRefused(
            "no_ppa_contract",
            f"the {zero[0]} of the owner's PPA is zero, so there is nothing to change",
        )
    if not touched:
        raise StepRefused(
            "no_ppa_contract", "the owner has no PPA with a price to change"
        )
    return {**commercial, "contracts": contracts}, touched


def discount_rate_step(finance: dict, delta: float) -> dict:
    """The finance inputs with the WACC (the NPV's discount rate) moved by
    `delta`. Refused below 0."""
    wacc = finance.get("wacc_nominal")
    if wacc is None:
        raise StepRefused(
            "no_discount_rate", "the finance inputs state no discount rate"
        )
    new = float(wacc) + delta
    if new < 0:
        raise StepRefused(
            "discount_rate_negative", "the lower discount rate would be below 0 %"
        )
    return {**finance, "wacc_nominal": new}


def degradation_step(
    finance: dict, delta: float, *, storages: Collection[str] = ()
) -> tuple[dict, list[str]]:
    """(the finance inputs with every stated degradation rate moved by
    `delta`, floored at 0; the assets whose rate the floor held). A list of
    yearly steps moves entry by entry. Refused `no_degradation` when no
    asset states one. A 0 stated for one of `storages` stays: its capacity follows the
    wear curve, not a rate (E5-23), and a rate would replace that curve."""
    rates = finance.get("degradation_by_asset") or {}
    curve = {a for a, v in rates.items() if a in storages and v == 0}
    if not set(rates) - curve:
        raise StepRefused("no_degradation", "no asset states a degradation rate")
    floored: list[str] = []
    out: dict[str, Any] = {}

    def move(v: float, asset: str) -> float:
        got = float(v) + delta
        if got < 0:
            if asset not in floored:
                floored.append(asset)
            return 0.0
        return got

    for asset, v in rates.items():
        out[asset] = (
            v
            if asset in curve
            else (
                [move(x, asset) for x in v] if isinstance(v, list) else move(v, asset)
            )
        )
    return {**finance, "degradation_by_asset": out}, floored


# ── the record ─────────────────────────────────────────────────────────────

_LOCK = threading.RLock()


def record_path(storage_dir: str | os.PathLike) -> Path:
    return Path(storage_dir) / RECORD_FILE


def read_record(storage_dir) -> dict | None:
    p = record_path(storage_dir)
    with _LOCK:
        try:
            return json.loads(p.read_text())
        except FileNotFoundError:
            return None
        except (OSError, ValueError):
            return None


def _write(storage_dir, rec: dict) -> None:
    p = record_path(storage_dir)
    tmp = p.with_name(f".{p.name}.{uuid.uuid4().hex}.tmp")
    tmp.write_text(json.dumps(rec, sort_keys=True))
    os.replace(tmp, p)


def restore(storage_dir, prev: dict | None) -> None:
    """Put back the record a refused start replaced (None: no record)."""
    with _LOCK:
        if prev is None:
            record_path(storage_dir).unlink(missing_ok=True)
        else:
            _write(storage_dir, prev)


def steps_stated() -> list[dict]:
    """The drivers and their step sizes, as the record and the view state them."""
    return [
        {"key": d.key, "label": d.label, "step": d.step, "mode": d.mode, "unit": d.unit}
        for d in DRIVERS
    ]


def new_record(storage_dir, base: dict) -> dict:
    """Start a run: a fresh `run_id`, every step queued. Replaces any earlier
    record (a job of that run then finds its run gone and writes nothing)."""
    rec = {
        "run_id": uuid.uuid4().hex,
        "status": "running",
        "started_at": time.time(),
        "finished_at": None,
        "base": base,
        "drivers": steps_stated(),
        "steps": {k: {"status": "queued"} for k in STEP_KEYS},
        "stale_reason": None,
    }
    with _LOCK:
        _write(storage_dir, rec)
    return rec


def update(storage_dir, run_id: str, mutate) -> dict | None:
    """Apply `mutate(rec)` under the lock when the stored record is run
    `run_id`; returns the record written, or None (another run, or none)."""
    with _LOCK:
        rec = read_record(storage_dir)
        if rec is None or rec.get("run_id") != run_id:
            return None
        if mutate(rec) is False:
            return None
        _write(storage_dir, rec)
        return rec


def set_step(storage_dir, run_id: str, key: str, **fields) -> bool:
    """Write a step's fields while run `run_id` is still running; False when
    the run is gone, stopped or stale (no partial write after a stop)."""

    def m(rec):
        if rec.get("status") != "running":
            return False
        rec["steps"][key] = {**rec["steps"].get(key, {}), **fields}
        return None

    return update(storage_dir, run_id, m) is not None


def next_step(rec: dict) -> str | None:
    """The first queued step, None when none is left."""
    return next(
        (k for k in STEP_KEYS if rec["steps"].get(k, {}).get("status") == "queued"),
        None,
    )


def finish_if_done(storage_dir, run_id: str) -> dict | None:
    """Mark the run done when no step is queued or running."""

    def m(rec):
        if rec.get("status") != "running":
            return False
        if any(s.get("status") in ("queued", "running") for s in rec["steps"].values()):
            return False
        rec["status"] = "done"
        rec["finished_at"] = time.time()
        return None

    return update(storage_dir, run_id, m)


def stop(
    storage_dir, run_id: str, *, status: str, reason: str | None = None
) -> dict | None:
    """End a running run as `status` ("aborted" or "stale"): every step not
    finished reads `stopped` (or `stale`), with no value."""
    word = "stopped" if status == "aborted" else "stale"

    def m(rec):
        if rec.get("status") != "running":
            return False
        rec["status"] = status
        rec["finished_at"] = time.time()
        rec["stale_reason"] = reason
        for k, s in rec["steps"].items():
            if s.get("status") in ("queued", "running"):
                rec["steps"][k] = {"status": word}
        return None

    return update(storage_dir, run_id, m)
