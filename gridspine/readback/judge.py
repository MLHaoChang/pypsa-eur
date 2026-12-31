"""
Automatic compliance judgment of a read-back test case (GC-07 part 3, TRGC 06/07).

``judge(frame, case, profile)`` judges one simulated or measured test, held in
a ``ChannelFrame``, against the grid-code profile's dynamic envelopes
(``templates/grid_codes.py``, ``DYNAMIC_ENVELOPES``). Each check is one row:

``{case_id, check, role, status, measured, limit, margin, at_s, unit,
quantity, clause, source, detail}``

``status`` is ``pass``, ``fail`` or ``unknown``; ``margin`` is positive
inside the limit; ``at_s`` is the time the measured value occurred. A check
whose envelope is not in the profile, or whose channel the case or the frame
does not carry, is ``unknown``, never ``pass``.

A row's ``role`` is ``obligation`` (what the plant must do) or ``validity``
(whether the test applied what the envelope covers). The case status reads
the obligation rows only: ``fail`` if one fails, else ``unknown`` if one is
unknown or there is none, else ``pass`` (``case_status``). So a case never
passes on a validity row alone.

The case: ``{id, kind, t_event, t_clear?, target?, pre_window_s?,
end_window_s?, channels: {role: channel name}}``. Kinds and their checks:

``lvrt`` / ``hvrt`` (fault ride-through; ``t_event`` the fault inception,
``t_clear`` its clearing)
    ``voltage_within_curve`` (validity): the voltage stays on or above the
    LVRT curve (on or below the HVRT curve) from ``t_event`` on; a trace on
    the curve passes; it fails at the first sample outside.
    ``stays_connected`` (obligation): the ``connected`` status channel is 1 at
    every sample from ``t_event`` while the voltage is within the curve. A
    trip after the voltage first leaves the curve is allowed. The first 0 is
    the trip, even if a later sample reads 1; with no 0, a sample not read
    (``channels.STATUS_NOT_READ``) makes it unknown. No status channel:
    unknown. A case of any other kind with ``connected_required: true`` gets
    the same row over every sample from ``t_event`` to the end (GC-12: a trip
    in any test case is a failure).
    ``reactive_current_rise`` (obligation): the reactive current change
    reaches ``target_pct`` of ``k_gain`` times the voltage deviation beyond
    the deadband (the deadband is subtracted) within ``rise_time_s`` of
    ``t_event`` and before ``t_clear``. The deviation is the pre-fault mean
    voltage less the mean voltage over the fault. ``iq`` is in pu of rated
    current, positive capacitive (over-excited): an undervoltage needs a
    positive change, an overvoltage a negative one, so the right magnitude
    with the wrong sign fails.
    ``active_power_recovery`` (obligation, LVRT): active power is back at
    ``recovery_pct`` of its pre-fault mean within ``time_s`` of ``t_clear``
    and stays there to the end of the record; a dip back below moves the
    recovery time to after the dip. ``active_power_ramp`` (obligation, when
    ``ramp_min_pu_per_s`` is set): the average rate from clearing to that
    recovery.
``setpoint_step`` (``t_event`` the step; ``target`` the commanded value)
    ``rise_time``: from the step to ``rise_level_pct`` of the change.
    ``settling_time``: from the step to the sample from which the response
    stays within ``settling_band_pct`` of the change around the target (a
    sample on the band edge is inside). ``overshoot``: the largest excursion
    past the target, in % of the change, in the step's direction. Without a
    ``target`` the final value is the mean over the last ``end_window_s`` of
    the record, and the rows say so, since that hides a steady-state error.
``frequency_step`` (``t_event`` the frequency step)
    ``droop``: the measured droop, ``-(df beyond the deadband / nominal_hz) /
    dP * 100``, from pre-step and end-of-record means, within
    ``tolerance_pct`` percentage points of ``droop_pct``. A frequency change
    inside the deadband is unknown; no power change, or one in the wrong
    direction, fails; neither yields an infinite or NaN droop. ``dP`` is in pu
    of the rated active power.

Channel roles: the voltage is ``v1`` (positive-sequence voltage at the PoC)
or ``v_ll_min`` (minimum phase-to-phase voltage at the PoC), one of them, in
pu; ``iq`` reactive current and ``p`` active power in pu; ``y`` the stepped
quantity; ``f`` frequency in Hz; ``connected`` a 0/1 status. Pre-fault and
pre-step values are means over ``pre_window_s`` (default
``PRE_WINDOW_S``) before ``t_event``.

A record with holes is judged only where its samples can show the verdict:
see "holes in the record" below.

numpy only.
"""

from __future__ import annotations

import math

import numpy as np

from gridspine.readback.channels import STATUS_NOT_READ, ChannelFrame
from gridspine.schema.contracts import ContractError

PASS, FAIL, UNKNOWN = "pass", "fail", "unknown"
OBLIGATION, VALIDITY = "obligation", "validity"
#: Default length of the pre-event and end-of-record averaging windows, in s.
PRE_WINDOW_S = 0.1
END_WINDOW_S = 0.1
VOLTAGE_ROLES = {
    "v1": "positive-sequence voltage at the PoC",
    "v_ll_min": "minimum phase-to-phase voltage at the PoC",
}
ROLES = frozenset({*VOLTAGE_ROLES, "iq", "p", "y", "f", "connected"})
KINDS = ("lvrt", "hvrt", "setpoint_step", "frequency_step")
#: The unit each role must carry in the frame ("y" carries any).
_ROLE_UNITS = {
    "v1": "pu",
    "v_ll_min": "pu",
    "iq": "pu",
    "p": "pu",
    "f": "Hz",
    "connected": "status",
}


def case_status(rows) -> str:
    """
    ``fail`` if an obligation row fails, else ``unknown`` if one is unknown
    or there is none, else ``pass``.
    """
    statuses = [r["status"] for r in rows if r["role"] == OBLIGATION]
    if FAIL in statuses:
        return FAIL
    if not statuses or UNKNOWN in statuses:
        return UNKNOWN
    return PASS


def curve_at(points, tau):
    """
    The ride-through curve at times ``tau`` (s from the event): linear
    between distinct times, right-continuous at a repeated time, the first
    value before the first point and the last after the last.
    """
    ts = np.array([pt[0] for pt in points], dtype=float)
    vs = np.array([pt[1] for pt in points], dtype=float)
    tau = np.atleast_1d(np.asarray(tau, dtype=float))
    k = np.searchsorted(ts, tau, side="right") - 1  # the last point at or before tau
    out = np.empty_like(tau)
    for i, (ki, ti) in enumerate(zip(k, tau)):
        if ki < 0:
            out[i] = vs[0]
        elif ki == len(ts) - 1:
            out[i] = vs[-1]
        else:  # ts[ki] <= ti < ts[ki + 1], so the two times differ
            out[i] = np.interp(ti, ts[ki : ki + 2], vs[ki : ki + 2])
    return out


class _Case:
    """A validated case bound to its frame."""

    def __init__(self, frame, case):
        if not isinstance(frame, ChannelFrame):
            raise ContractError(
                f"judge needs a ChannelFrame, got {type(frame).__name__}"
            )
        if not isinstance(case, dict):
            raise ContractError(f"a case must be a mapping, got {type(case).__name__}")
        self.id = case.get("id")
        if not isinstance(self.id, str) or not self.id.strip():
            raise ContractError(f"a case needs an id, got {self.id!r}")
        where = f"case {self.id!r}"
        self.where = where
        self.kind = case.get("kind")
        if self.kind not in KINDS:
            raise ContractError(f"{where}: kind {self.kind!r}; allowed {list(KINDS)}")
        self.frame = frame
        self.t_event = self._time(case, "t_event", required=True)
        if not frame.time[0] < self.t_event < frame.time[-1]:
            raise ContractError(
                f"{where}: t_event {self.t_event!r} s is not inside the record "
                f"{frame.time[0]!r}..{frame.time[-1]!r} s"
            )
        self.t_clear = self._time(
            case, "t_clear", required=self.kind in ("lvrt", "hvrt")
        )
        if (
            self.t_clear is not None
            and not self.t_event < self.t_clear <= frame.time[-1]
        ):
            raise ContractError(
                f"{where}: t_clear {self.t_clear!r} s must be after t_event and inside the record"
            )
        self.pre_window = self._window(case, "pre_window_s", PRE_WINDOW_S)
        self.end_window = self._window(case, "end_window_s", END_WINDOW_S)
        if (
            self.kind in ("setpoint_step", "frequency_step")
            and frame.time[-1] - self.end_window <= self.t_event
        ):
            raise ContractError(
                f"{where}: end_window_s {self.end_window!r} s reaches back to t_event; "
                "the end-of-record mean must lie after the event"
            )
        self.target = case.get("target")
        if self.target is not None and (
            isinstance(self.target, bool)
            or not isinstance(self.target, (int, float))
            or not math.isfinite(self.target)
        ):
            raise ContractError(
                f"{where}: target must be a finite number, got {self.target!r}"
            )
        channels = case.get("channels", {})
        if not isinstance(channels, dict):
            raise ContractError(
                f"{where}: channels must be a mapping of role to channel name"
            )
        bad = sorted(set(channels) - ROLES)
        if bad:
            raise ContractError(
                f"{where}: unknown channel role(s) {bad}; allowed {sorted(ROLES)}"
            )
        voltage = [r for r in VOLTAGE_ROLES if r in channels]
        if len(voltage) > 1:
            raise ContractError(
                f"{where}: give one voltage role, v1 or v_ll_min, not both"
            )
        self.voltage_role = voltage[0] if voltage else None
        self.channels = channels
        for role, name in channels.items():
            if not isinstance(name, str):
                raise ContractError(
                    f"{where}: channel for role {role!r} must be a name, got {name!r}"
                )
            unit = _ROLE_UNITS.get(role)
            if name in frame and unit is not None and frame.units[name] != unit:
                raise ContractError(
                    f"{where}: role {role!r} needs {unit!r}; channel {name!r} is in "
                    f"{frame.units[name]!r}"
                )

    def _time(self, case, key, required=False):
        v = case.get(key)
        if v is None:
            if required:
                raise ContractError(
                    f"{self.where}: {key} is required for kind {self.kind!r}"
                )
            return None
        if (
            isinstance(v, bool)
            or not isinstance(v, (int, float))
            or not math.isfinite(v)
            or v < 0
        ):
            raise ContractError(
                f"{self.where}: {key} must be a finite time from 0, got {v!r}"
            )
        return float(v)

    def _window(self, case, key, default):
        v = self._time(case, key)
        if v == 0:
            raise ContractError(f"{self.where}: {key} must be above zero")
        return default if v is None else v

    def missing(self, *roles):
        """Why a role's channel cannot be read, or None."""
        for role in roles:
            if role not in self.channels:
                return f"the case maps no channel to role {role!r}"
            if self.channels[role] not in self.frame:
                return f"{self.frame.source} has no channel {self.channels[role]!r} ({role})"
        return None

    def values(self, role):
        return self.frame.channels[self.channels[role]]

    def pre_mean(self, role):
        t = self.frame.time
        sel = (t >= self.t_event - self.pre_window) & (t < self.t_event)
        if not sel.any():
            raise ContractError(
                f"{self.where}: no sample in the {self.pre_window!r} s before t_event"
            )
        return float(np.mean(self.values(role)[sel]))

    def end_mean(self, role):
        t = self.frame.time
        return float(np.mean(self.values(role)[t >= t[-1] - self.end_window]))


def _row(
    case,
    check,
    role,
    envelope,
    status,
    measured=None,
    limit=None,
    margin=None,
    at_s=None,
    unit="",
    quantity="",
    detail="",
):
    return {
        "case_id": case.id,
        "check": check,
        "role": role,
        "status": status,
        "measured": measured,
        "limit": limit,
        "margin": margin,
        "at_s": at_s,
        "unit": unit,
        "quantity": quantity,
        "clause": (envelope or {}).get("clause", ""),
        "source": (envelope or {}).get("source", ""),
        "detail": detail,
    }


def _judged(
    case, check, env, measured, limit, margin, at_s, unit, detail="", quantity=""
):
    """An obligation row that passes when ``margin`` (positive inside the limit) is from 0."""
    status = PASS if margin >= 0 else FAIL
    return _row(
        case,
        check,
        OBLIGATION,
        env,
        status,
        measured,
        limit,
        margin,
        at_s,
        unit,
        quantity,
        detail,
    )


def _at_most(case, check, env, measured, limit, at_s, unit, detail="", quantity=""):
    """An obligation row that passes when ``measured`` is at most ``limit``."""
    return _judged(
        case,
        check,
        env,
        measured,
        limit,
        limit - measured,
        at_s,
        unit,
        detail,
        quantity,
    )


def _unknown(case, check, role, envelope, detail, key=None, **kw):
    if envelope is None:
        detail = f"{key} not in profile"
    return _row(case, check, role, envelope, UNKNOWN, detail=detail, **kw)


def _ride_through(case, profile):
    key = "lvrt_curve" if case.kind == "lvrt" else "hvrt_curve"
    env = profile.get(key)
    vrole = case.voltage_role or "v1"
    quantity = VOLTAGE_ROLES[vrole]
    why = case.missing(vrole)
    if env is None or why:
        return [
            _unknown(
                case, "voltage_within_curve", VALIDITY, env, why, key, quantity=quantity
            ),
            _unknown(
                case, "stays_connected", OBLIGATION, env, why, key, quantity=quantity
            ),
        ]
    t = case.frame.time
    after = t >= case.t_event
    v = case.values(vrole)[after]
    t_after = t[after]
    curve = curve_at(env["points"], t_after - case.t_event)
    margin = v - curve if case.kind == "lvrt" else curve - v
    outside = np.flatnonzero(margin < 0)
    if outside.size:
        k = int(outside[0])
        t_exit = float(t_after[k])
        vrow = _row(
            case,
            "voltage_within_curve",
            VALIDITY,
            env,
            FAIL,
            float(v[k]),
            float(curve[k]),
            float(margin[k]),
            t_exit,
            "pu",
            quantity,
            f"the voltage leaves the {key.split('_')[0].upper()} curve at {t_exit:g} s",
        )
    else:
        k = int(np.argmin(margin))
        t_exit = None
        vrow = _row(
            case,
            "voltage_within_curve",
            VALIDITY,
            env,
            PASS,
            float(v[k]),
            float(curve[k]),
            float(margin[k]),
            float(t_after[k]),
            "pu",
            quantity,
            "closest approach to the curve",
        )
    ended = (
        f"; the obligation ended at {t_exit:g} s when the voltage left the curve"
        if t_exit is not None
        else ""
    )
    held = after & (t < t_exit) if t_exit is not None else after
    crow = _stays_connected(
        case,
        env,
        quantity,
        held,
        ended,
        " with the voltage within the curve",
        "the voltage is outside the curve from fault inception; no sample to judge",
    )
    return [vrow, crow]


def _stays_connected(case, env, quantity, window, ended="", within="", empty=""):
    """
    The ``stays_connected`` obligation over the samples in ``window``.

    The first 0 is the trip (fail at its time), even if a later sample reads
    1 or another is not read. With no 0, a sample not read
    (``STATUS_NOT_READ``) makes it unknown; pass only when every sample in the
    window is 1. Any other value is refused, naming its time.
    """
    why = case.missing("connected")
    if why:
        return _row(
            case,
            "stays_connected",
            OBLIGATION,
            env,
            UNKNOWN,
            quantity=quantity,
            detail=why + ended,
        )
    t = case.frame.time
    status = case.values("connected")
    bad = ~np.isin(status, (0.0, 1.0, STATUS_NOT_READ))
    if bad.any():
        raise ContractError(
            f"{case.where}: the connected channel {case.channels['connected']!r} must be 0 or 1, "
            f"got {float(status[bad][0])!r} at {float(t[bad][0]):g} s"
        )
    if not window.any():
        return _row(
            case,
            "stays_connected",
            OBLIGATION,
            env,
            UNKNOWN,
            quantity=quantity,
            detail=empty or "no sample after the event to judge",
        )
    tripped = np.flatnonzero(status[window] == 0)
    if tripped.size:
        at = float(t[window][tripped[0]])
        return _row(
            case,
            "stays_connected",
            OBLIGATION,
            env,
            FAIL,
            0.0,
            1.0,
            None,
            at,
            "status",
            quantity,
            f"disconnected at {at:g} s{within}",
        )
    unread = np.flatnonzero(status[window] == STATUS_NOT_READ)
    if unread.size:
        at = float(t[window][unread[0]])
        return _row(
            case,
            "stays_connected",
            OBLIGATION,
            env,
            UNKNOWN,
            None,
            1.0,
            None,
            at,
            "status",
            quantity,
            f"status poll failed at t={at:g} s" + ended,
        )
    return _row(
        case,
        "stays_connected",
        OBLIGATION,
        env,
        PASS,
        1.0,
        1.0,
        None,
        None,
        "status",
        quantity,
        "connected throughout" + ended,
    )


def _reactive_current(case, profile):
    key = "reactive_current_injection"
    env = profile.get(key)
    vrole = case.voltage_role or "v1"
    quantity = VOLTAGE_ROLES[vrole]
    why = case.missing(vrole, "iq")
    if env is None or why:
        return [
            _unknown(
                case,
                "reactive_current_rise",
                OBLIGATION,
                env,
                why,
                key,
                unit="s",
                quantity=quantity,
            )
        ]
    t = case.frame.time
    v, iq = case.values(vrole), case.values("iq")
    v_pre, iq_pre = case.pre_mean(vrole), case.pre_mean("iq")
    fault = (t >= case.t_event) & (t < case.t_clear)
    if not fault.any():
        return [
            _row(
                case,
                "reactive_current_rise",
                OBLIGATION,
                env,
                UNKNOWN,
                unit="s",
                quantity=quantity,
                detail=f"no sample between t_event {case.t_event:g} s and t_clear "
                f"{case.t_clear:g} s; the fault voltage cannot be measured",
            )
        ]
    dv = v_pre - float(np.mean(v[fault]))  # > 0 for an undervoltage
    beyond = abs(dv) - env["deadband_pu"]
    if beyond <= 0:
        return [
            _row(
                case,
                "reactive_current_rise",
                OBLIGATION,
                env,
                UNKNOWN,
                unit="s",
                quantity=quantity,
                detail=f"voltage deviation {abs(dv):g} pu is inside the {env['deadband_pu']:g} pu deadband; "
                "no reactive current is required",
            )
        ]
    sign = (
        1.0 if dv > 0 else -1.0
    )  # capacitive for an undervoltage, inductive for an overvoltage
    need = env["target_pct"] / 100 * env["k_gain"] * beyond
    reached = np.flatnonzero(fault & (sign * (iq - iq_pre) >= need))
    limit = env["rise_time_s"]
    side = "capacitive" if sign > 0 else "inductive"
    detail = (
        f"{side} change of {need:g} pu needed ({env['target_pct']:g} % of {env['k_gain']:g} x "
        f"{beyond:g} pu beyond the deadband; voltage deviation {dv:g} pu, the pre-fault mean over "
        f"{case.pre_window:g} s less the mean over the fault)"
    )
    if not reached.size:
        return [
            _row(
                case,
                "reactive_current_rise",
                OBLIGATION,
                env,
                FAIL,
                None,
                limit,
                None,
                None,
                "s",
                quantity,
                detail=detail + "; not reached before clearing",
            )
        ]
    at = float(t[reached[0]])
    rise = at - case.t_event
    return [
        _at_most(
            case,
            "reactive_current_rise",
            env,
            rise,
            limit,
            at,
            "s",
            detail=detail,
            quantity=quantity,
        )
    ]


def _p_recovery(case, profile):
    key = "active_power_recovery"
    env = profile.get(key)
    why = case.missing("p")
    if env is None or why:
        return [
            _unknown(case, "active_power_recovery", OBLIGATION, env, why, key, unit="s")
        ]
    t = case.frame.time
    p = case.values("p")
    p_pre = case.pre_mean("p")
    if p_pre <= 0:
        return [
            _row(
                case,
                "active_power_recovery",
                OBLIGATION,
                env,
                UNKNOWN,
                unit="s",
                detail=f"pre-fault active power {p_pre:g} pu is not above 0; nothing to recover to",
            )
        ]
    level = env["recovery_pct"] / 100 * p_pre
    after = np.flatnonzero(t >= case.t_clear)
    below = after[p[after] < level]
    limit = env["time_s"]
    detail = (
        f"{env['recovery_pct']:g} % of the pre-fault {p_pre:g} pu (mean over {case.pre_window:g} s) "
        f"is {level:g} pu"
    )
    if below.size and below[-1] == len(t) - 1:
        rows = [
            _row(
                case,
                "active_power_recovery",
                OBLIGATION,
                env,
                FAIL,
                None,
                limit,
                None,
                None,
                "s",
                detail=detail + "; still below at the end of the record",
            )
        ]
        t_rec = None
    else:
        k = int(below[-1]) + 1 if below.size else int(after[0])
        t_rec = float(t[k])
        took = t_rec - case.t_clear
        rows = [
            _at_most(
                case,
                "active_power_recovery",
                env,
                took,
                limit,
                t_rec,
                "s",
                detail=detail + "; held to the end of the record",
            )
        ]
    if "ramp_min_pu_per_s" in env:
        ramp_min = env["ramp_min_pu_per_s"]
        if t_rec is None:
            rows.append(
                _row(
                    case,
                    "active_power_ramp",
                    OBLIGATION,
                    env,
                    FAIL,
                    None,
                    ramp_min,
                    None,
                    None,
                    "pu/s",
                    detail="active power did not recover",
                )
            )
        elif t_rec <= case.t_clear:
            rows.append(
                _row(
                    case,
                    "active_power_ramp",
                    OBLIGATION,
                    env,
                    UNKNOWN,
                    None,
                    ramp_min,
                    unit="pu/s",
                    detail="already recovered at clearing; no ramp to measure",
                )
            )
        else:
            p_clear = float(np.interp(case.t_clear, t, p))
            ramp = (level - p_clear) / (t_rec - case.t_clear)
            rows.append(
                _judged(
                    case,
                    "active_power_ramp",
                    env,
                    ramp,
                    ramp_min,
                    ramp - ramp_min,
                    t_rec,
                    "pu/s",
                    detail="average rate from clearing to recovery",
                )
            )
    return rows


def _step(case, profile):
    key = "setpoint_step_response"
    env = profile.get(key)
    checks = ("rise_time", "settling_time", "overshoot")
    why = case.missing("y")
    if env is None or why:
        return [_unknown(case, c, OBLIGATION, env, why, key) for c in checks]
    t = case.frame.time
    y = case.values("y")
    y0 = case.pre_mean("y")
    if case.target is not None:
        yf, basis = float(case.target), "commanded target"
    else:
        yf, basis = (
            case.end_mean("y"),
            f"no target given: final value {case.end_mean('y'):g} is the mean of the last "
            f"{case.end_window:g} s",
        )
    change = yf - y0
    if change == 0:
        return [
            _row(
                case,
                c,
                OBLIGATION,
                env,
                UNKNOWN,
                detail=f"no change to judge ({basis})",
            )
            for c in checks
        ]
    after = np.flatnonzero(t >= case.t_event)
    frac = (
        y[after] - y0
    ) / change  # 0 before the step, 1 at the final value, in the step's direction
    rows = []
    limit = env["rise_time_s"]
    hit = np.flatnonzero(frac >= env["rise_level_pct"] / 100)
    if hit.size:
        at = float(t[after[hit[0]]])
        rise = at - case.t_event
        rows.append(
            _at_most(
                case,
                "rise_time",
                env,
                rise,
                limit,
                at,
                "s",
                detail=f"0 to {env['rise_level_pct']:g} % of the change; {basis}",
            )
        )
    else:
        rows.append(
            _row(
                case,
                "rise_time",
                OBLIGATION,
                env,
                FAIL,
                None,
                limit,
                unit="s",
                detail=f"never reached {env['rise_level_pct']:g} % of the change; {basis}",
            )
        )
    limit = env["settling_time_s"]
    band = env["settling_band_pct"] / 100 * abs(change)
    out = np.flatnonzero(np.abs(y[after] - yf) > band)
    if out.size and out[-1] == after.size - 1:
        rows.append(
            _row(
                case,
                "settling_time",
                OBLIGATION,
                env,
                FAIL,
                None,
                limit,
                unit="s",
                detail=f"outside the ±{env['settling_band_pct']:g} % band at the end of the record; {basis}",
            )
        )
    else:
        k = after[out[-1] + 1] if out.size else after[0]
        at = float(t[k])
        settle = at - case.t_event
        rows.append(
            _at_most(
                case,
                "settling_time",
                env,
                settle,
                limit,
                at,
                "s",
                detail=f"within ±{env['settling_band_pct']:g} % of the change "
                f"from here on; {basis}",
            )
        )
    limit = env["overshoot_max_pct"]
    k = int(np.argmax(frac))
    over = max(0.0, (float(frac[k]) - 1.0) * 100)
    if not math.isfinite(over):
        rows.append(
            _row(
                case,
                "overshoot",
                OBLIGATION,
                env,
                FAIL,
                None,
                limit,
                unit="%",
                detail=f"change {change:g} is too small to give a finite overshoot; {basis}",
            )
        )
        return rows
    rows.append(
        _at_most(
            case,
            "overshoot",
            env,
            over,
            limit,
            float(t[after[k]]),
            "%",
            detail=f"peak past the final value; {basis}",
        )
    )
    return rows


def _droop(case, profile):
    key = "frequency_droop"
    env = profile.get(key)
    why = case.missing("f", "p")
    if env is None or why:
        return [_unknown(case, "droop", OBLIGATION, env, why, key, unit="%")]
    df = case.end_mean("f") - case.pre_mean("f")
    dp = case.end_mean("p") - case.pre_mean("p")
    beyond = abs(df) - env["deadband_hz"]
    limit = env["droop_pct"]
    if beyond <= 0:
        return [
            _row(
                case,
                "droop",
                OBLIGATION,
                env,
                UNKNOWN,
                unit="%",
                detail=f"frequency change {df:g} Hz is inside the {env['deadband_hz']:g} Hz deadband",
            )
        ]
    df_eff = math.copysign(beyond, df)
    if dp == 0 or (dp > 0) == (df_eff > 0):
        return [
            _row(
                case,
                "droop",
                OBLIGATION,
                env,
                FAIL,
                None,
                limit,
                unit="%",
                detail=f"active power change {dp:g} pu does not oppose the {df:g} Hz frequency change",
            )
        ]
    droop = -(df_eff / env["nominal_hz"]) / dp * 100
    if not math.isfinite(droop):
        return [
            _row(
                case,
                "droop",
                OBLIGATION,
                env,
                FAIL,
                None,
                limit,
                unit="%",
                detail=f"active power change {dp:g} pu is too small to give a finite droop",
            )
        ]
    margin = env["tolerance_pct"] - abs(droop - limit)
    return [
        _judged(
            case,
            "droop",
            env,
            droop,
            limit,
            margin,
            None,
            "%",
            detail=f"within ±{env['tolerance_pct']:g} percentage points of the set droop",
        )
    ]


# --- holes in the record ---------------------------------------------------------------------------------------
#
# A check passes only on what the samples can show. It is held to half of the
# shortest curve segment or time limit a hole overlaps (a hole that long is
# already too long: an excursion can hide at each end); a mean to samples no
# more than a quarter of its window apart and at least MEAN_SAMPLES of them.

MEAN_SAMPLES = 5
#: A time or ramp is read at the first sample showing the state, so it is already
#: the longest (lowest) possible one and a pass stands. For a fail, the sample
#: spacing in front counts from this share of its limit: it can turn a fail into
#: unknown, never into a pass. Every time here starts at t_event or t_clear; one
#: starting at a moment read from samples would need the spacing in front of the
#: start too.
FRONT_SHARE = 0.1


def _hole(t, a, b, hold):
    """Why the samples leave ``[a, b]`` unread for ``hold`` s or more, or ""."""
    b = min(b, float(t[-1]))
    if b <= a:
        return ""
    edges = np.concatenate(([a], t[(t > a) & (t < b)], [b]))
    k = int(np.argmax(np.diff(edges)))
    x, y = float(edges[k]), float(edges[k + 1])
    if y - x < hold * (1 - 1e-6):
        return ""
    return f"no sample from {x:g} to {y:g} s ({y - x:g} s); this check needs less than {hold:g} s there"


def _thin_mean(t, a, b, what):
    """Why the mean over ``[a, b]`` rests on too few samples, or ""."""
    n = int(np.count_nonzero((t >= a - 1e-9) & (t <= b + 1e-9)))
    if n < MEAN_SAMPLES:
        return f"{what}: {n} samples from {a:g} to {b:g} s; a mean needs at least {MEAN_SAMPLES}"
    why = _hole(t, a, b, (b - a) / 4 * (1 + 3e-6))
    return f"{what}: {why}" if why else ""


def _means(case, check):
    """Why a mean ``check`` rests on is not shown by the samples, or ""."""
    t = case.frame.time
    pre = (case.t_event - case.pre_window, case.t_event, "pre-event mean")
    end = (float(t[-1]) - case.end_window, float(t[-1]), "end-of-record mean")
    windows = {
        "reactive_current_rise": [
            pre,
            (case.t_event, case.t_clear, "mean over the fault"),
        ],
        "active_power_recovery": [pre],
        "active_power_ramp": [pre],
        "rise_time": [pre],
        "settling_time": [pre],
        "overshoot": [pre],
        "droop": [pre, end],
    }.get(check, [])
    if case.kind == "setpoint_step" and case.target is None and windows:
        windows = [*windows, end]
    for a, b, what in windows:
        why = _thin_mean(t, a, b, what)
        if why:
            return why
    return ""


def _curve_hole(case, env, end):
    """
    A hole in a curve segment, up to ``end``: each segment holds its own. The
    curve's last value applies to the end of the record, held like its last segment.
    """
    times = [case.t_event + p[0] for p in env["points"]]
    spans = [(a, b, b - a) for a, b in zip(times, times[1:]) if b > a]
    if spans:
        spans.append((times[-1], end, spans[-1][2]))
    for a, b, length in spans:
        why = _hole(case.frame.time, a, min(b, end), length / 2)
        if why:
            return why
    return ""


def _connected_hold(case, profile):
    """
    ``stays_connected`` has no limit of its own: half the ride-through curve's
    shortest segment; without a curve, half the shortest time limit of the
    case's other checks, or of the profile where they have none (droop).
    """
    if case.kind in ("lvrt", "hvrt"):
        points = profile["lvrt_curve" if case.kind == "lvrt" else "hvrt_curve"][
            "points"
        ]
        lengths = [b[0] - a[0] for a, b in zip(points, points[1:]) if b[0] > a[0]]
    else:
        step = (
            profile.get("setpoint_step_response")
            if case.kind == "setpoint_step"
            else None
        )
        envs = [step] if step else [e for e in profile.values() if isinstance(e, dict)]
        lengths = [
            e[k]
            for e in envs
            for k in ("rise_time_s", "settling_time_s", "time_s")
            if e.get(k, 0) > 0
        ]
    return min(lengths) / 2 if lengths else None


def _gap_reason(case, profile, row, rows):
    """Why the holes in the record leave ``row``'s verdict open, or ""."""
    check, status = row["check"], row["status"]
    t = case.frame.time
    if status not in (PASS, FAIL):
        return ""
    why = _means(case, check)
    if why:  # a mean decides a fail as much as a pass
        return why
    if check in ("voltage_within_curve", "stays_connected"):
        if status == FAIL:  # a sample shows it
            return ""
        curve = case.kind in ("lvrt", "hvrt")
        end = float(t[-1])
        if curve:
            left = [
                r["at_s"]
                for r in rows
                if r["check"] == "voltage_within_curve" and r["status"] == FAIL
            ]
            end = left[0] if left else end
        if check == "voltage_within_curve":
            return _curve_hole(
                case,
                profile["lvrt_curve" if case.kind == "lvrt" else "hvrt_curve"],
                end,
            )
        hold = _connected_hold(case, profile)
        if hold is None:
            return "no curve segment or time limit says how close the samples must be"
        return _hole(t, case.t_event, end, hold)
    if check == "droop":
        return ""
    if check == "overshoot":
        if status == FAIL:
            return ""
        env = profile["setpoint_step_response"]
        return _hole(
            t, case.t_event, float(t[-1]), env["rise_time_s"] / 2
        )  # a peak counts to the end
    # a time (or the ramp read off the recovery time)
    if check in ("active_power_recovery", "active_power_ramp"):
        start, limit = case.t_clear, profile["active_power_recovery"]["time_s"]
    elif check == "reactive_current_rise":
        start, limit = (
            case.t_event,
            profile["reactive_current_injection"]["rise_time_s"],
        )
    else:
        start, limit = case.t_event, profile["setpoint_step_response"][f"{check}_s"]
    until = start + limit
    if check == "reactive_current_rise":
        until = min(until, case.t_clear)
    measured, at = row["measured"], row["at_s"]
    if measured is None or at is None:  # never reached, never settled
        if check == "settling_time" or (
            check.startswith("active_power") and t[-1] >= until
        ):
            return ""  # the last samples show it
        return _hole(t, start, until, limit / 2)
    if status == PASS:
        # settled and recovered mean held to the end of the record, so a hole behind the limit counts
        held = check == "settling_time" or check.startswith("active_power")
        return _hole(t, start, float(t[-1]) if held else until, limit / 2)
    k = int(np.searchsorted(t, at - 1e-12))
    front = float(t[k] - t[k - 1]) if k > 0 else 0.0
    if front < limit * FRONT_SHARE:
        return ""
    late = f"the time is known only to within the {front:g} s before the sample at {at:g} s"
    if check == "active_power_ramp":
        took = at - start
        return (
            late
            if front >= took or measured * took / (took - front) >= row["limit"]
            else ""
        )
    return late if measured - front <= limit * (1 + 1e-9) else ""


def _hold_gaps(case, profile, rows):
    """``rows`` with each verdict the samples cannot show made unknown."""
    reasons = [_gap_reason(case, profile, row, rows) for row in rows]
    for row, why in zip(rows, reasons):
        if why:
            row["status"] = UNKNOWN
            row["detail"] = f"{why}; {row['detail']}" if row["detail"] else why
    return rows


def judge(frame: ChannelFrame, case: dict, profile: dict) -> dict:
    """``{case_id, kind, status, rows}`` for one case (see the module docstring)."""
    c = _Case(frame, case)
    if not isinstance(profile, dict):
        raise ContractError(
            f"a profile must be a mapping, got {type(profile).__name__}"
        )
    if c.kind in ("lvrt", "hvrt"):
        rows = _ride_through(c, profile) + _reactive_current(c, profile)
        if c.kind == "lvrt":
            rows += _p_recovery(c, profile)
    elif c.kind == "setpoint_step":
        rows = _step(c, profile)
    else:
        rows = _droop(c, profile)
    if c.kind not in ("lvrt", "hvrt") and case.get("connected_required") is True:
        rows.append(
            _stays_connected(c, None, "PoC breaker status", c.frame.time >= c.t_event)
        )
    rows = _hold_gaps(c, profile, rows)
    return {"case_id": c.id, "kind": c.kind, "status": case_status(rows), "rows": rows}
