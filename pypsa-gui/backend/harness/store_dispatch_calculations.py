"""Checked dispatch and energy of one named Store (assistant-assurance 09, S5).

PyPSA 1.1.2's Store energy balance (`define_store_constraints`), read from the
raw arrays only:

    e[t] = eff[t] x e[t-1] - w[t] x p[t]        p[t] > 0 discharges to the bus
    eff[t] = (1 - sl[t]) ** w[t]                 standing loss is per hour

`w` is `snapshot_weightings.stores`. `sl[t]` is `stores_t.standing_loss[store][t]`
where that column exists (a NaN there is missing data, never the static value),
else the static `stores.standing_loss`. The state before the window is:

- e[a-1] for a window that starts after the first snapshot;
- e[last] for an `e_cyclic` Store whose window starts at the first snapshot;
- `e_initial` for a non-cyclic Store whose window starts at the first
  snapshot. PyPSA applies no standing loss to `e_initial`: there eff is 1.

Over the exact window:

    store_charged_energy    = sum_t w[t] x max(0, -p[t])
    store_discharged_energy = sum_t w[t] x max(0,  p[t])
    store_net_energy        = discharged - charged       (net delivered to the bus)
    store_standing_loss     = sum_t (1 - eff[t]) x e[t-1]
    peak_store_charging     = max_t max(0, -p[t])        (every snapshot, weight 0 too)
    peak_store_discharging  = max_t max(0,  p[t])
    final_store_energy      = e[b]                       (the window's last snapshot)
    peak_store_fill         = 100 x max_t e[t] / e_nom_opt

Multi-period networks (investment periods) read the same figures. A snapshot is
labelled `<period>|<timestep>`, `scope["period"]` limits the window to one period,
and the energies are weighted by the same store weights (PyPSA scales only the
objective weights by the years a period represents, so these are the modelled
snapshots' energy, not scaled by period years). The state before a snapshot follows
PyPSA's `define_store_constraints`, with CP = e_cyclic_per_period and IP =
e_initial_per_period (CP wins over IP and over e_cyclic):

- the first snapshot of a period: CP -> e of that period's last active snapshot,
  with loss; else IP -> e_initial, no loss; else the previous snapshot, with loss;
- the first active snapshot of the horizon with neither CP nor IP: e_cyclic ->
  e of the last active snapshot, with loss; else e_initial, no loss;
- any other snapshot: the previous active snapshot, with loss.

Only snapshots where the Store is active (build_year/lifetime) count; a Store
inactive across the whole window is unavailable, never zero.

The fill divides by the optimised `e_nom_opt`, never `e_nom`, and is not
clamped: it stays below 100 % when e_max_pu < 1 and is negative when
e_min_pu < 0 lets e go below zero. Each window snapshot must satisfy the
balance within BALANCE_TOLERANCE x max(1, |e[t]|), and, where `e_nom_opt` is
usable, e_min_pu[t] x e_nom_opt <= e[t] <= e_max_pu[t] x e_nom_opt within the
same tolerance (the time-varying bounds where the Store has them).
"""

import math

from harness import answer_numbers, profile_common
from harness.derived import NEAR_ZERO
from services.period_utils import active_assets

PROFILE = "store-dispatch/1"
REFUSALS = frozenset(
    {
        "unknown_store",
        "unsupported_snapshot_scope",
        "unknown_period",
        "ambiguous_snapshot_period",
    }
)
# |e[t] - (eff x e[t-1] - w x p[t])| above this times max(1, |e[t]|) is not a
# solved Store's balance; the same slack applies to the energy bounds.
BALANCE_TOLERANCE = 1e-6
# Every reason a slot can carry; pinned by exact set equality in the tests.
REASONS = frozenset(
    {
        "unverified_solve",
        "invalid_or_missing_raw_data",
        "unsupported_standing_loss",
        "inconsistent_store_balance",
        "store_bound_violation",
        "negative_store_energy_with_losses",
        "no_store_capacity",
        "store_inactive_in_window",
    }
)
METRICS = {
    "store_charged_energy": {
        "formula_id": "store-charged-energy/1",
        "unit": "MWh",
        "label": "Energy charged into the store",
    },
    "store_discharged_energy": {
        "formula_id": "store-discharged-energy/1",
        "unit": "MWh",
        "label": "Energy discharged from the store",
    },
    "store_net_energy": {
        "formula_id": "store-net-delivered-energy/1",
        "unit": "MWh",
        "label": "Net energy delivered to the bus",
    },
    "store_standing_loss": {
        "formula_id": "store-standing-loss/1",
        "unit": "MWh",
        "label": "Standing loss in the store",
    },
    "peak_store_charging": {
        "formula_id": "store-peak-charging/1",
        "unit": "MW",
        "label": "Peak charging power",
    },
    "peak_store_discharging": {
        "formula_id": "store-peak-discharging/1",
        "unit": "MW",
        "label": "Peak discharging power",
    },
    "final_store_energy": {
        "formula_id": "store-final-energy/1",
        "unit": "MWh",
        "label": "Stored energy at the window's end",
    },
    "peak_store_fill": {
        "formula_id": "store-peak-fill-of-optimised-capacity/1",
        "unit": "%",
        "label": "Peak fill of the optimised capacity",
    },
}
DISCLOSURE = (
    "Store power follows the model's sign convention. Positive power is discharge to the bus and negative power is charging. "
    "Energies are weighted by the store time-step weights. "
    "The standing loss is one minus the standing efficiency over the step, applied to the energy held before each time step. "
    "Where the store has a time-varying standing loss, that is used. "
    "The window starts from the energy before it. "
    "For a cyclic store this is the energy at the last time step. "
    "For a store that is not cyclic it is the initial energy, with no standing loss. "
    "Peak fill divides the largest energy by the optimised energy capacity and is not clamped. "
    "A store whose energy does not follow its balance or leaves its bounds withholds the figures. "
    "With investment periods the energies are those of the modelled snapshots, not scaled by the years each period represents. "
    "Only time steps where the store is active count."
)


def _dynamic(n, attribute, entity, index):
    """The Store's series where it has one (NaN stays missing), else the static value."""
    from harness.calculations import _number

    frame = n.stores_t.get(attribute)
    if frame is not None and entity in frame.columns:
        return "series", [_number(v) for v in frame[entity].reindex(index)]
    return "static", [_number(n.stores.at[entity, attribute])] * len(index)


def _series(frame, name, index):
    from harness.calculations import _number

    if frame is None or name not in frame.columns:
        return None
    return [_number(v) for v in frame[name].reindex(index)]


def source(ctx, entity):
    """Called under the network lock: the Store's raw arrays; arithmetic in calculate."""
    from harness.calculations import _number

    n = ctx.network
    stores = n.stores
    if entity not in stores.index:
        raise ValueError("unknown_store")
    index, periods = profile_common.multi_period_index(n)
    row = stores.loc[entity]
    loss_source, standing_loss = _dynamic(n, "standing_loss", entity, index)
    extra = {}
    if periods is None:
        stamps = [v.isoformat() for v in index]
    else:
        stamps = [
            profile_common.label(p, v.isoformat())
            for p, v in zip(periods, index.get_level_values(-1))
        ]
        extra = {
            "cyclic_per_period": bool(row["e_cyclic_per_period"]),
            "initial_per_period": bool(row["e_initial_per_period"]),
            "active": _active(n, entity, periods),
        }
    return {
        "version": 1,
        "profile": PROFILE,
        "entity_id": entity,
        "index": stamps,
        "energy_weight": [
            _number(v) for v in n.snapshot_weightings["stores"].reindex(index)
        ],
        "bus": str(row["bus"]),
        "cyclic": bool(row["e_cyclic"]),
        "e_initial": _number(row["e_initial"]),
        "p": _series(n.stores_t.get("p"), entity, index),
        "e": _series(n.stores_t.get("e"), entity, index),
        "standing_loss_source": loss_source,
        "standing_loss": standing_loss,
        "e_min_pu": _dynamic(n, "e_min_pu", entity, index)[1],
        "e_max_pu": _dynamic(n, "e_max_pu", entity, index)[1],
        "e_nom_opt": _number(row["e_nom_opt"])
        if "e_nom_opt" in stores.columns
        else None,
        "valid_solve": profile_common.lp_outputs_live(ctx),
        **extra,
    }


def _active(n, entity, periods):
    """Per snapshot, whether the Store is active in its investment period."""
    by_period = {
        str(p): bool(active_assets(n, "Store", p).get(entity, True))
        for p in n.investment_periods
    }
    return [by_period[p] for p in periods]


def _capacity(raw):
    capacity = raw["e_nom_opt"]
    if capacity is None or not math.isfinite(capacity) or capacity <= NEAR_ZERO:
        return None
    return capacity


def _states(raw):
    """Per snapshot position: (energy before it, whether the standing loss applies to it), or None.

    None marks a snapshot where the Store is inactive. The rules are PyPSA's
    `define_store_constraints` (see the module docstring)."""
    count = len(raw["index"])
    active = raw.get("active") or [True] * count
    periods = [profile_common.split_label(v)[0] for v in raw["index"]]
    energy = raw["e"] or [None] * count
    live = [i for i in range(count) if active[i]]
    per_period = raw.get("cyclic_per_period") or raw.get("initial_per_period")
    states = [None] * count
    for k, i in enumerate(live):
        first_of_period = i == 0 or periods[i] != periods[i - 1]
        if per_period and first_of_period:
            if raw.get("cyclic_per_period"):
                last = [j for j in live if periods[j] == periods[i]][-1]
                states[i] = (energy[last], True)
            else:
                states[i] = (raw["e_initial"], False)
        elif per_period or k:
            states[i] = (energy[live[k - 1]], True)
        elif raw["cyclic"]:
            states[i] = (energy[live[-1]], True)
        else:
            states[i] = (raw["e_initial"], False)
    return states


def _window(raw, scope):
    """The window's positions and the active ones among them."""
    a, b = profile_common.period_window(raw["index"], scope)
    active = raw.get("active") or [True] * len(raw["index"])
    return a, b, [i for i in range(a, b + 1) if active[i]]


def _guard(raw, positions, capacity):
    """The first reason no figure can stand, or None."""
    if not positions:
        return "store_inactive_in_window"
    take = lambda name: [raw[name][i] for i in positions]  # noqa: E731
    weights = take("energy_weight")
    if not raw["valid_solve"] or not profile_common.finite(weights) or min(weights) < 0:
        return "unverified_solve"
    if raw["p"] is None or raw["e"] is None:
        return "invalid_or_missing_raw_data"
    p, e, sl = take("p"), take("e"), take("standing_loss")
    bounds = (take("e_min_pu"), take("e_max_pu"))
    states = _states(raw)
    previous = [states[i][0] for i in positions]
    if not all(map(profile_common.finite, (p, e, sl, previous))) or (
        capacity is not None and not all(map(profile_common.finite, bounds))
    ):
        return "invalid_or_missing_raw_data"
    if any(not 0.0 <= x < 1.0 for x in sl):
        return "unsupported_standing_loss"
    for i, w, x, now, loss, before in zip(positions, weights, p, e, sl, previous):
        eff = (1.0 - loss) ** w if states[i][1] else 1.0
        if abs(now - (eff * before - w * x)) > BALANCE_TOLERANCE * max(1.0, abs(now)):
            return "inconsistent_store_balance"
    if capacity is not None and any(
        now < low * capacity - BALANCE_TOLERANCE * max(1.0, abs(now))
        or now > high * capacity + BALANCE_TOLERANCE * max(1.0, abs(now))
        for now, low, high in zip(e, *bounds)
    ):
        return "store_bound_violation"
    return None


def calculate(raw, scope):
    """The energies, peaks and fill, or the slots unavailable with the first failing reason."""
    if (
        raw.get("version") != 1
        or raw.get("profile") != PROFILE
        or raw["entity_id"] != scope["entity_id"]
    ):
        raise ValueError("store_dispatch_source_identity")
    a, b, positions = _window(raw, scope)
    capacity = _capacity(raw)
    reason = _guard(raw, positions, capacity)
    available, reasons = {}, {}
    if reason is not None:
        reasons = dict.fromkeys(METRICS, reason)
    else:
        weights, p, e, sl = (
            [raw[k][i] for i in positions]
            for k in ("energy_weight", "p", "e", "standing_loss")
        )
        charged = math.fsum(w * max(0.0, -x) for w, x in zip(weights, p))
        discharged = math.fsum(w * max(0.0, x) for w, x in zip(weights, p))
        available = {
            "store_charged_energy": charged,
            "store_discharged_energy": discharged,
            "store_net_energy": discharged - charged,
            "peak_store_charging": max(max(0.0, -x) for x in p),
            "peak_store_discharging": max(max(0.0, x) for x in p),
            "final_store_energy": e[-1],
        }
        states = _states(raw)
        terms = [
            (1.0 - (1.0 - loss) ** w if states[i][1] else 0.0, states[i][0])
            for i, w, loss in zip(positions, weights, sl)
        ]
        if any(share > 0.0 and before < -NEAR_ZERO for share, before in terms):
            reasons["store_standing_loss"] = "negative_store_energy_with_losses"
        else:
            available["store_standing_loss"] = math.fsum(s * x for s, x in terms)
        if capacity is None:
            reasons["peak_store_fill"] = "no_store_capacity"
        else:
            available["peak_store_fill"] = 100.0 * max(e) / capacity
    return profile_common.facts_and_slots(scope, METRICS, available, reasons, b - a + 1)


def _start_text(raw, a, state):
    """How the window's first active snapshot gets its starting energy, in words."""
    labelled = raw.get("active") is not None
    if state is None:
        return None
    if a > 0 and state[1] and not (labelled and _first_of_period(raw, a)):
        return "the energy at the time step before the window"
    if not state[1]:
        return "the initial energy, with no standing loss applied"
    if raw.get("cyclic_per_period") and labelled:
        return "the energy at the last time step of its period, because the store cycles within each period"
    if raw["cyclic"] and not labelled:
        return "the energy at the last time step, because the store is cyclic"
    if raw["cyclic"] and a > 0:
        return "the energy at the time step before the window"
    if raw["cyclic"]:
        return "the energy at the last time step of the horizon, because the store is cyclic"
    return "the energy at the time step before the window"


def _first_of_period(raw, i):
    periods = [profile_common.split_label(v)[0] for v in raw["index"]]
    return i == 0 or periods[i] != periods[i - 1]


def notes(raw, scope, label):
    """Always-shown scope lines: the sign, the start state, the loss read and the capacity."""
    a, _, positions = _window(raw, scope)
    first = positions[0] if positions else a
    states = _states(raw)
    before = _start_text(raw, first, states[first])
    periods = list(
        dict.fromkeys(profile_common.split_label(v)[0] for v in raw["index"])
    )
    covered = list(
        dict.fromkeys(profile_common.split_label(raw["index"][i])[0] for i in positions)
    )
    extra = []
    if periods != [None]:
        extra.append(
            f"The window covers the investment period{'s' if len(covered) > 1 else ''} {', '.join(covered)}. "
            "Energies are those of the modelled time steps, not scaled by the years each period represents."
        )
    loss = (
        "time-varying standing loss"
        if raw["standing_loss_source"] == "series"
        else "static standing loss"
    )
    capacity = _capacity(raw)
    shown = (
        "not available" if capacity is None else answer_numbers.figure(capacity, "MWh")
    )
    return extra + [
        f"Store at {label(raw['bus'])}. Positive power is discharge to the bus and negative power is charging. It uses the {loss}.",
        f"The window starts from {before}."
        if positions
        else "The store has no active time step in the window.",
        f"Fill is against the optimised energy capacity of {shown}."
        if capacity is not None
        else "Fill is against the optimised energy capacity, which is not available.",
    ]
