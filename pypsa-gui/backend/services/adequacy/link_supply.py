"""
The adequacy loops' ONE sampled-fleet rule (adequacy loops 01, GK A (20)).

``snapshot_inputs`` builds the fleet from electrical Generators and storage.
A network whose supply reaches the electrical side through Links (a grid
connection, a fuel cell) had nothing to sample there. ``sampled_fleet`` adds
the Links that SUPPLY an electrical bus, in two roles:

* **Grid import** (AL-2, AL-9). The Links ``eh_stages.hub_fleet_scope``
  trusts as the boundary (``eh_role == grid_import`` or an ``eh_poc``
  endpoint; never the carrier fallback), and only when they separate the hub
  from the grid. The fleet and the demand are the HUB side; the grid side
  drops out, so a grid Generator is no longer netted as must-take on a copper
  plate (a double count). Each Link is a two-state unit at its hourly
  delivered cap, the ``mc_certify`` "sampled_unit" model. A Link without a
  chainable outage record is a firm block netted from the residual, and the
  inputs say so ("grid import taken as never failing: …").
* **Firm backup** (AL-1). A non-slack Link from a non-electrical bus0 into an
  electrical bus1 that is not a split storage's power Link, with a positive
  ``efficiency`` in some hour. It is credited only when EVERY bus it draws
  from (bus0, and each busN with a negative ``efficiencyN``) has an unlimited
  fuel: a non-slack Generator with no ``e_sum_max``, and no Store,
  StorageUnit, Load or other Link on that bus. A store-fed fuel cell is NOT
  credited (0 MW, with a note): full output in every hour overstates
  adequacy whenever the store is empty, and a storage model would
  double-count a store that also feeds an offtake. The fuel side must also be
  free of limits the unit's two states cannot carry, so each of these
  withholds the credit, with a note: a GlobalConstraint that caps the fuel
  Generator's carrier (``operational_limit`` on the carrier, or
  ``primary_energy`` on an attribute the carrier has), and outage data set
  on the fuel Generator itself (only the Link's outage is sampled; a carrier
  default is a plant-class figure and says nothing about a fuel supply, so
  it is not read). An input port on an electrical bus withholds it too.
  The credit is the delivered MW, never below zero.

Occurrence data comes from ``resolve_outage_params(n, "links")`` only; a rate
outside ``[0, 1)`` raises ``OutageRateError``. Units are ordered generators,
then import Links, then firm Links, each by sorted name (AL-4), so every
generator keeps its positional CRN substream. A network with no trusted
import Link and no firm-backup candidate gets ``snapshot_inputs``' result
unchanged (AL-5).

``assemble_fleet`` is the one builder of units, residual and notes;
``sampled_fleet`` (the loops) and ``eh_stages.freeze_fixed_plan`` both call
it, each with its own ``hub_fleet_scope``.

``nothing_to_sample`` is the refusal every loop site shares (AL-7).
"""

from __future__ import annotations

import dataclasses
import math
import re

import numpy as np

from services.adequacy.coupling import NOTHING_TO_SAMPLE

__all__ = [
    "NOTHING_TO_SAMPLE",
    "assemble_fleet",
    "firm_backup_units",
    "fleet_side",
    "grid_side_assets",
    "grid_side_refusal",
    "loop_scope",
    "nothing_to_sample",
    "sampled_fleet",
]


def _never_failing(model) -> str:
    """AL-2's disclosure for an import Link taken as a firm block."""
    if model.source == "missing":
        why = "no outage data"
    elif "sampling disabled" in str(getattr(model, "reason", "") or ""):
        why = "Link sampling disabled (firm-block comparison)"
    else:
        why = "no finite MTTR in its outage data"
    return f"grid import taken as never failing: {why} for {model.name}"


def loop_scope(n, *, keep_zero_capacity: bool = False):
    """The ``hub_fleet_scope`` every sampled-fleet site uses: no carrier
    fallback, so only a Link the network itself names is a boundary."""
    from models.energy_hub import ImportOverlaySpec
    from services.adequacy.eh_stages import hub_fleet_scope

    from services.adequacy.critical_feeders import loop_note

    scope = hub_fleet_scope(
        n,
        ImportOverlaySpec(import_carriers=[]),
        sample_links=True,
        keep_zero_capacity=keep_zero_capacity,
    )
    # GK A F8 (walkthrough 2026-11-17 issue 02): these views keep the copper
    # plate, so they say which must-stay-on feeders only certification adds.
    scope.loop_note = loop_note(scope.critical_feeders)
    return scope


def fleet_side(n, scope):
    """The network the fleet is read from: the hub side when ``scope`` splits
    the network at its import Link(s), else ``n`` itself."""
    if scope.mode != "hub_side":
        return n
    from services.adequacy.eh_stages import _hub_side_copy

    return _hub_side_copy(n, scope.excluded_buses)


def losses_matter(n) -> bool:
    """Whether some connection inside the site of ``n`` loses power (E4-41): only
    then do a study's figures from before that rule differ. An import Link's
    loss has always been counted."""
    from services.adequacy.losses import branch_shares
    from services.carrier_kind import electric_buses

    scope = loop_scope(n)
    split = scope.mode == "hub_side"
    away = set(scope.excluded_buses) if split else set()
    imports = {str(x) for x in scope.import_links} if split else set()
    inside = {str(b) for b in electric_buses(n)} - away
    shares = branch_shares(n, inside, lambda *_: float("inf"))
    return any(
        ((s > 0.0) & (s < 1.0)).any()
        for (comp, name), ways in shares.items()
        if not (comp == "links" and name in imports)
        for s in ways.values()
    )


def reach_matters(n) -> bool:
    """Whether some supply of ``n`` has no open path to a load in some hour, or
    loads lie apart, on either side of its import Links (E4-38): only then do a
    study's figures from before that rule differ. Read without a copy of the
    network, since the screens ask again and again."""
    from services.adequacy.connected import _targets, electrical_demand, opened_ways
    from services.adequacy.copt import must_take_generators, occurrence_units
    from services.adequacy.supply_reach import reach_through
    from services.carrier_kind import electric_buses
    from services.solver.storage_inventory import list_storages

    scope = loop_scope(n)
    if scope.reach_notes or any(
        m.model == "islanded" and m.reason for m in scope.link_models
    ):
        return True
    split = scope.mode == "hub_side"
    away = set(scope.excluded_buses) if split else set()
    without = [("links", x) for x in scope.import_links] if split else []
    loads = [
        (load, str(n.loads.at[load, "bus"]), mw > 0)
        for load, mw in electrical_demand(n)
        if (mw > 0).any()
    ]
    # Only what the study counts: a purchase of hydrogen or ore is no supply.
    gens = [
        *must_take_generators(n),
        *(name for name, _mw, _row in occurrence_units(n)),
    ]
    buses = electric_buses(n)
    supplies = {str(n.generators.at[g, "bus"]) for g in gens}
    supplies |= {str(e.bus) for e in list_storages(n)} & buses
    firm = firm_backup_units(n)[2]
    supplies |= {str(n.links.at[x, "bus1"]) for x in firm if x in n.links.index}
    always = np.ones(len(n.snapshots), dtype=bool)
    loads_here = [w for w in loads if w[1] not in away]
    sides = [(loads_here, supplies - away)]
    areas: dict = {}
    for m in scope.link_models:
        info = scope.link_grid.get(m.name)
        if split and info is not None and m.model not in ("islanded", "excluded"):
            areas.setdefault(info["comp"], []).append((m.name, info["bus"], always))
    sides += [
        (ports, supplies & set(map(str, scope.grid_components[c])))
        for c, ports in areas.items()
    ]
    opened = opened_ways(n, without)
    for wants, here in sides:
        if not wants:
            continue
        reached = reach_through(n, opened, _targets(wants))
        if not all(b in reached and reached[b].all() for b in here):
            return True
        stores = {str(e.bus) for e in list_storages(n)} & here
        every = all(
            when[x].all()
            for b in sorted({w[1] for w in wants} | stores)
            for when in [reach_through(n, opened, [b])]
            for x in here
        )
        if every and not stores:
            continue  # every supply reaches every load
        if wants is not loads_here:
            if every:
                continue
            return True
        # Whether that hides anything, or a store counted for too much, only the sizes say.
        try:
            # Which store reaches what does not depend on the plants' unit sizes.
            inputs = assemble_fleet(n, scope, island=None)
        except ValueError:
            return True  # the study refuses these inputs by itself
        if inputs.hidden is not None or any(
            s.chargeable is not None or s.limits for s in inputs.storage
        ):
            return True
    return False


_KIND_FRAMES = {
    "generator": ("generators",),
    "vre": ("generators",),
    "storage_unit": ("storage_units", "stores"),
}


def grid_side_assets(n, scope, frames=("generators", "storage_units", "stores")):
    """The assets in ``frames`` on the grid side of the import Link(s)
    ``scope`` splits at; empty when it does not split."""
    if scope.mode != "hub_side":
        return frozenset()
    ex = set(scope.excluded_buses)
    out: set[str] = set()
    for attr in frames:
        df = getattr(n, attr, None)
        if df is None or df.empty or "bus" not in df.columns:
            continue
        out.update(str(i) for i in df.index if str(df.at[i, "bus"]) in ex)
    return frozenset(out)


def grid_side_refusal(n, scope, kind: str, name: str) -> str | None:
    """Why an asset asked for by name is not in the hub-side fleet: it sits
    on the grid side of the import Link(s) ``scope`` splits at. ``None`` when
    the network is not split or the asset is not on the grid side."""
    if name not in grid_side_assets(n, scope, _KIND_FRAMES.get(kind, ())):
        return None
    links = ", ".join(sorted(str(x) for x in scope.import_links))
    return (
        f"{name} is on the grid side of import Link(s) {links}: the "
        "study samples the hub side, where the grid reaches the hub "
        "only through the Link, so the asset is not in the fleet and "
        "its capacity credit is not priced"
    )


def sampled_fleet(
    n,
    *,
    keep_zero_capacity: bool = False,
    cfg=None,
    demand_scaled_in_place: bool = False,
    vre_assets=(),
    island=None,
):
    """``MCInputs`` for the loops and the MC study: ``snapshot_inputs`` plus
    the supplying Links (module docstring). Call under the PyPSAService lock.
    Joint failures of a plant's units are at their average: a loop puts them
    at the bad case itself, once the lock is free (``joint_ends.at_bad_ends``)."""
    return assemble_fleet(
        n,
        loop_scope(n, keep_zero_capacity=keep_zero_capacity),
        keep_zero_capacity=keep_zero_capacity,
        cfg=cfg,
        demand_scaled_in_place=demand_scaled_in_place,
        vre_assets=vre_assets,
        island=island,
    )


def assemble_fleet(
    n,
    scope,
    *,
    keep_zero_capacity: bool = False,
    cfg=None,
    demand_scaled_in_place: bool = False,
    vre_assets=(),
    side=None,
    island=None,
):
    """``MCInputs`` for ``scope`` (a ``hub_fleet_scope`` result): the units in
    AL-4 order, the residual net of the firm-block imports, and the notes.
    The one assembly behind the loops and ``freeze_fixed_plan``, so the same
    network and scope give both the same fleet and the same CRN substreams.
    ``vre_assets`` is ``snapshot_inputs``' (the must-take profiles kept for
    ELCC); ``side`` is ``fleet_side(n, scope)`` when the caller already has
    it, so the hub side is copied once."""
    from services.adequacy.connected import connected
    from services.adequacy.eh_stages import SENDS_AWAY, site_assumed_note
    from services.adequacy.demand import loads_off, loads_off_note, refuse_no_load
    from services.adequacy.lossy_run import site_parts, with_losses_in_limits
    from services.adequacy.mc import snapshot_inputs
    from services.adequacy.start_failures import with_starts

    notes: list[str] = []
    imports_out: list[str] = []
    if getattr(scope, "loop_note", None):
        notes.append(scope.loop_note)
    candidates: list[str] = []
    import_units: list = []
    firm = None
    if side is None:
        side = fleet_side(n, scope)
    refuse_no_load(side)
    off = tuple(loads_off(side))
    if off:
        notes.append(loads_off_note(off))
    if scope.mode == "hub_side":
        candidates += sorted(str(x) for x in scope.import_links)
        import_units = sorted(scope.import_units, key=lambda u: u.name)
        firm = np.asarray(scope.import_firm_mw, dtype=np.float64)
        notes += [site_assumed_note(row) for row in scope.site_assumed or ()]
        for m in scope.link_models:
            if m.reason == SENDS_AWAY:
                notes.append(f"import Link {m.name}: {m.reason}; not counted")
            elif m.model == "firm_block":
                notes.append(_never_failing(m))
            elif m.model == "islanded":
                if m.reason:
                    imports_out.append(
                        f"Import link “{m.name}” is not counted in any time step: {m.reason}."
                    )
                    notes.append(imports_out[-1])
                else:
                    notes.append(
                        f"import Link {m.name}: no capacity in any hour; not counted"
                    )
            elif m.model == "excluded":
                notes.append(f"import Link {m.name}: not counted — {m.reason}")
        notes += scope.reach_notes
        imports_out += scope.reach_notes
    elif scope.import_links:
        # AL-6: a trusted Link that does not separate the sides is a
        # branch inside the copper plate, not supply.
        notes.append(scope.note)
    seen = connected(side, cfg, demand_scaled_in_place=demand_scaled_in_place)
    firm_units, firm_notes, firm_cands = firm_backup_units(
        side,
        keep_zero_capacity=keep_zero_capacity,
        cfg=cfg,
        island=island,
        seen=seen,
    )
    beside, netted = _beside(n, scope, side, firm_units), {}
    inputs = snapshot_inputs(
        side,
        vre_assets=vre_assets,
        keep_zero_capacity=keep_zero_capacity,
        cfg=cfg,
        demand_scaled_in_place=demand_scaled_in_place,
        beside=beside,
        netted_mw=netted,
        firm_aside={
            m.name: mw
            for m in scope.link_models
            if m.model == "firm_block"
            and (mw := scope.link_grid.get(m.name, {}).get("aside")) is not None
        },
        island=island,
    )
    inputs = with_starts(side, inputs)
    never_fail = {m.name for m in scope.link_models if m.model == "firm_block"}
    all_units = (*inputs.units, *import_units, *firm_units)
    parts, lost = site_parts(side, dataclasses.replace(inputs, units=all_units), seen,
                             netted, beside, never_fail, cfg)  # fmt: skip
    notes += lost
    inputs = with_losses_in_limits(side, dataclasses.replace(inputs, parts=parts), seen)
    if firm is None and not candidates and not firm_cands and not notes:
        # AL-5: byte-equal but for the sets that must start (E4-40)
        return _with_connections(n, scope, side, inputs)
    residual = inputs.residual
    if firm is not None:
        residual = np.ascontiguousarray(residual - firm)
    inputs = dataclasses.replace(
        inputs,
        units=tuple(inputs.units) + tuple(import_units) + tuple(firm_units),
        residual=residual,
        fleet_notes=tuple(notes + firm_notes) + tuple(inputs.fleet_notes),
        reach=tuple(
            ("left_out", x)
            for x in [
                *imports_out,
                *(x for x in firm_notes if x.startswith("Supply “")),
            ]
        )
        + tuple(inputs.reach),
        supply_links=tuple(candidates + firm_cands),
        site_assumed=tuple(scope.site_assumed or ()),
        loads_off=off,
    )
    return _with_connections(n, scope, side, inputs)


def _with_connections(n, scope, side, inputs):
    """``inputs`` with the site's grid connections, what hides one from the app
    and each battery's stated control (BATTERY-RELIEF-2); unchanged without a
    battery."""
    from services.adequacy.grid_connection import battery_uses, not_fed, unknown_causes
    from services.adequacy.mc import connection_names

    names = {u.name for u in scope.import_units}
    unknown = unknown_causes(n, scope)
    inputs = dataclasses.replace(
        inputs,
        import_idx=tuple(i for i, u in enumerate(inputs.units) if u.name in names),
        import_firm=tuple(
            (m.name, scope.link_grid[m.name]["delivered"])
            for m in scope.link_models
            if m.model == "firm_block"
        ),
        connection_unknown=unknown,
    )
    in_use = [
        name
        for name, size in zip(
            connection_names(inputs),
            [inputs.units[i].capacity_mw for i in inputs.import_idx]
            + [float(mw.max()) for _name, mw in inputs.import_firm],
        )
        if size > 0.0
    ]
    storage, uses = battery_uses(
        n,
        side,
        inputs.storage,
        in_use,
        [str(x) for x in scope.import_links],
        unknown,
        not_fed(scope),
    )
    return dataclasses.replace(inputs, storage=storage, battery_uses=uses)


def _beside(n, scope, side, firm_units) -> list[tuple]:
    """``(name, bus, MW)`` of what ``snapshot_inputs`` doesn't see on ``side``:
    the imports at the bus where they land, and the firm Links."""
    out = []
    if scope.mode == "hub_side":
        for lk, info in scope.link_grid.items():
            ends = [str(n.links.at[lk, c]) for c in ("bus0", "bus1")]
            out.append(
                (lk, next(b for b in ends if b != info["bus"]), info["delivered"])
            )
    for u in firm_units:
        name = u.name.removeprefix("link:")
        mw = u.capacity_mw if u.capacity_series is None else u.capacity_series
        out.append((name, side.links.at[name, "bus1"], mw))
    return out


def _gen_series(n, name: str, attr: str, default: float) -> np.ndarray:
    """A Generator's per-snapshot ``attr`` (its series when it has one)."""
    frame = getattr(getattr(n, "generators_t", None), attr, None)
    if frame is not None and name in getattr(frame, "columns", []):
        return frame[name].reindex(n.snapshots).fillna(default).to_numpy(float)
    try:
        v = float(n.generators.at[name, attr])
    except (KeyError, TypeError, ValueError):
        v = default
    return np.full(len(n.snapshots), v if math.isfinite(v) else default, dtype=float)


def _energy_cap_on(n, carrier: str) -> list[str]:
    """The GlobalConstraints that cap the energy of ``carrier``: an
    ``operational_limit`` on the carrier itself, or a ``primary_energy`` on a
    carrier attribute this carrier has. A ``>=`` constraint is a floor."""
    gcs = getattr(n, "global_constraints", None)
    if gcs is None or gcs.empty or not carrier:
        return []
    carriers = getattr(n, "carriers", None)
    out: list[str] = []
    for gc in gcs.index:
        if str(gcs.at[gc, "sense"]).strip() == ">=":
            continue
        kind = str(gcs.at[gc, "type"])
        attr = str(gcs.at[gc, "carrier_attribute"])
        if kind == "operational_limit":
            hit = attr == carrier
        elif kind == "primary_energy":
            try:
                hit = float(carriers.at[carrier, attr]) > 0.0
            except (AttributeError, KeyError, TypeError, ValueError):
                hit = False
        else:
            hit = False
        if hit:
            out.append(str(gc))
    return sorted(out)


def _input_ports(n, lk: str) -> list[tuple[str, str, np.ndarray]]:
    """``(port, bus, draw)`` for every bus the Link draws from: bus0 at 1 per
    MW sent, and each busN (N >= 2) whose ``efficiencyN`` is negative in some
    hour, at ``-efficiencyN`` per MW sent. Ports on one bus are one entry
    (named for the first) whose draw is their sum, so that bus's fuel is
    divided once."""
    from services.adequacy.eh_stages import _series

    ldf = n.links
    ports = [("bus0", str(ldf.at[lk, "bus0"]), np.ones(len(n.snapshots)))]
    for col in sorted(
        c for c in ldf.columns if re.fullmatch(r"bus([2-9]|[1-9]\d+)", c)
    ):
        bus = ldf.at[lk, col]
        if not isinstance(bus, str) or not bus:
            continue
        draw = np.clip(-_series(n, lk, "efficiency" + col[3:], 1.0), 0.0, None)
        if draw.max(initial=0.0) <= 0.0:
            continue
        same = next((i for i, x in enumerate(ports) if x[1] == bus), None)
        if same is None:
            ports.append((col, bus, draw))
        else:
            ports[same] = (ports[same][0], bus, ports[same][2] + draw)
    return ports


def _fuel_exclusions(
    n, lk: str, bus: str, port: str = "bus0", fuel_outage=None
) -> tuple[list[str], list[str]]:
    """``(why_not, fuel_generators)`` for one input ``port`` of a firm Link.
    ``why_not`` lists EVERY failed condition of the unlimited-fuel rule (each
    test reads its own words, #1257 F1a); empty means the port is fine."""
    from services.adequacy.assumed_ranges import SOURCE as RANGE_SOURCE
    from services.adequacy.slack import slack_generator_mask

    why: list[str] = []
    for attr, label in (
        ("stores", "a Store (energy-limited)"),
        ("storage_units", "a StorageUnit (energy-limited)"),
        ("loads", "a Load"),
    ):
        df = getattr(n, attr, None)
        if df is not None and not df.empty and "bus" in df.columns:
            on = sorted(str(i) for i in df.index if str(df.at[i, "bus"]) == bus)
            if on:
                why.append(f"{port} {bus} carries {label}: {', '.join(on)}")
    ldf = n.links
    feeders = sorted(
        str(i) for i in ldf.index if str(i) != lk and str(ldf.at[i, "bus1"]) == bus
    )
    if feeders:
        why.append(f"{port} {bus} is fed by another Link: {', '.join(feeders)}")
    # The fuel is credited whole to one Link, so a second Link drawing on the
    # same bus (any port but bus1, named above) would count it twice.
    ports = [c for c in ldf.columns if c.startswith("bus") and c != "bus1"]
    sharers = sorted(
        str(i)
        for i in ldf.index
        if str(i) != lk and any(str(ldf.at[i, c]) == bus for c in ports)
    )
    if sharers:
        why.append(f"{port} {bus} is shared with another Link: {', '.join(sharers)}")
    gens = getattr(n, "generators", None)
    fuel: list[str] = []
    if gens is not None and not gens.empty:
        slack = slack_generator_mask(gens)
        for g in gens.index:
            if str(gens.at[g, "bus"]) != bus or bool(slack.get(g, False)):
                continue
            try:
                cap = (
                    float(gens.at[g, "e_sum_max"])
                    if "e_sum_max" in gens.columns
                    else math.inf
                )
            except (TypeError, ValueError):
                cap = math.inf
            if math.isnan(cap) or cap == math.inf:
                fuel.append(str(g))
    if not fuel:
        why.append(
            f"{port} {bus} has no fuel Generator without an energy cap (e_sum_max)"
        )
    for g in fuel:
        carrier = str(gens.at[g, "carrier"]) if "carrier" in gens.columns else ""
        caps = _energy_cap_on(n, carrier)
        if caps:
            why.append(
                f"{port} {bus} fuel Generator {g} (carrier {carrier}) is under "
                f"an energy cap (GlobalConstraint {', '.join(caps)})"
            )
        if fuel_outage is not None and str(fuel_outage.at[g, "source"]) in (
            "asset",
            RANGE_SOURCE,
        ):
            why.append(
                f"{port} {bus} fuel Generator {g} has its own outage data, "
                "which the Link's outage does not carry"
            )
    return why, fuel


def _fills_a_store(n, seen, bus, mw) -> bool:
    from services.adequacy.supply_reach import reach_through
    from services.solver.storage_inventory import list_storages

    ways = [{way: m > 0 for way, m in b.items()} for _name, b in seen.ways]
    paths = reach_through(n, ways, {str(e.bus) for e in list_storages(n)})
    return bool((paths[str(bus)] & (mw > 0)).any())


def firm_link_candidates(n) -> list[str]:
    """The Links that can supply an electrical bus in the firm-backup role, sorted; not yet whether each is credited."""
    from services.adequacy.eh_stages import _series
    from services.adequacy.slack import is_slack_carrier, is_slack_name
    from services.carrier_kind import electric_buses
    from services.solver.storage_inventory import list_storages

    ldf = getattr(n, "links", None)
    if ldf is None or ldf.empty:
        return []
    elec = electric_buses(n)
    split = {x for e in list_storages(n) for x in (e.charger, e.discharger) if x}
    cands: list[str] = []
    for lk in ldf.index:
        carrier = ldf.at[lk, "carrier"] if "carrier" in ldf.columns else ""
        role = str(ldf.at[lk, "eh_role"]) if "eh_role" in ldf.columns else ""
        if is_slack_name(lk) or is_slack_carrier(carrier) or role == "grid_import":
            continue
        if str(lk) in split:
            continue
        if str(ldf.at[lk, "bus1"]) not in elec or str(ldf.at[lk, "bus0"]) in elec:
            continue
        # A Link that never delivers (efficiency <= 0 in every hour) is a
        # consumer on bus1, not supply.
        if np.any(_series(n, lk, "efficiency", 1.0) > 0.0):
            cands.append(str(lk))
    return sorted(cands)


def firm_backup_units(
    n, *, keep_zero_capacity: bool = False, cfg=None, island=None, seen=None
):
    """``(units, notes, candidates)`` for the firm-backup role (AL-1, AL-3).
    ``seen``: ``connected``'s answer; a Link counts in the hours in which the
    bus it feeds reaches a load (E4-38)."""
    from services.adequacy.activity import ActivityContext, period_blocks
    from services.adequacy.connected import supply_notes
    from services.adequacy.copt import CoptUnit, split_plants
    from services.adequacy.eh_stages import _series
    from services.adequacy.energization import capped_mw
    from services.carrier_kind import electric_buses
    from services.adequacy.occurrence import (
        OutageRateError,
        basis_refusal,
        rate_is_usable,
        refuse_bases,
        resolve_outage_params,
    )

    cands = firm_link_candidates(n)
    if not cands:
        return [], [], []
    ldf = n.links
    elec = electric_buses(n)
    params = resolve_outage_params(n, "links")
    fuel_outage = resolve_outage_params(n, "generators")
    blocks = period_blocks(n.snapshots)
    lctx = ActivityContext(n, "links", blocks)
    gctx = ActivityContext(n, "generators", blocks)
    H = len(n.snapshots)
    units: list = []
    notes: list[str] = []
    bad: list[str] = []
    bad_basis: list[str] = []
    rated: dict[str, float] = {}
    for lk in cands:
        ports = _input_ports(n, lk)
        why: list[str] = []
        fuels: list[tuple[list[str], np.ndarray]] = []
        for port, bus, draw in ports:
            if bus in elec:
                why.append(f"{port} {bus} is an electrical bus the Link draws from")
                continue
            port_why, fuel = _fuel_exclusions(n, lk, bus, port, fuel_outage)
            why += port_why
            fuels.append((fuel, draw))
        if why:
            notes.append(f"firm Link {lk}: not credited (0 MW) — {'; '.join(why)}")
            continue
        occ = params.loc[lk]
        src = str(occ["source"])
        if src == "missing":
            notes.append(f"firm Link {lk}: not credited (0 MW) — no outage data")
            continue
        if (why := basis_refusal(occ)) is not None:
            bad_basis.append(f"{lk} ({why})")
            continue
        if not rate_is_usable(occ["rate"]):
            bad.append(f"{lk} (rate {float(occ['rate']):g})")
            continue
        mttr = float(occ["mttr_hours"])
        if not (math.isfinite(mttr) and mttr > 0):
            notes.append(
                f"firm Link {lk}: not credited (0 MW) — no finite MTTR in its outage data"
            )
            continue
        cap_max, series = lctx.capacity_series(lk, ldf.loc[lk])
        cap = cap_max if series is None else series
        eff = _series(n, lk, "efficiency", 1.0)
        sending = capped_mw(
            n, lk, cap * np.clip(_series(n, lk, "p_max_pu", 1.0), 0.0, None)
        )
        for fuel, draw in fuels:
            fuel_mw = np.zeros(H, dtype=float)
            for g in fuel:
                g_max, g_series = gctx.capacity_series(g, n.generators.loc[g])
                g_cap = g_max if g_series is None else g_series
                fuel_mw += g_cap * np.clip(
                    _gen_series(n, g, "p_max_pu", 1.0), 0.0, None
                )
            # The port takes `draw` per MW sent, so its fuel bounds the MW sent.
            sending = np.minimum(
                sending,
                np.divide(fuel_mw, draw, out=np.full(H, np.inf), where=draw > 0.0),
            )
        # Never below zero: a negative efficiency in some hour is no delivery
        # then, not a load the unit adds while it is up.
        delivered = np.clip(sending * eff, 0.0, None)
        when = None if seen is None else seen.at(ldf.at[lk, "bus1"])
        aside = None if when is None else np.where(when, 0.0, delivered)
        if when is not None:
            notes += supply_notes(
                n,
                seen,
                [(lk, ldf.at[lk, "bus1"], float(delivered.max()) if H else 0.0)],
            )
            delivered = delivered * when
        c_max = float(delivered.max()) if H else 0.0
        # One that only fills a store behind a shut connection stays (``aside``).
        fills = aside is not None and _fills_a_store(n, seen, ldf.at[lk, "bus1"], aside)
        if c_max <= 0.0 and not keep_zero_capacity and not fills:
            continue
        constant = c_max <= 0.0 or bool(np.all(delivered == delivered[0]))
        units.append(
            CoptUnit(
                name=f"link:{lk}",
                capacity_mw=max(c_max, 0.0),
                q=float(occ["rate"]),
                basis=str(occ["basis"] or "FOR"),
                mttr_hours=mttr,
                source=src,
                mttr_source=str(occ["mttr_source"]),
                capacity_series=None if constant else delivered.copy(),
                aside=aside,
                # Its size over the periods is the only thing that changes.
                builds_up=series is not None
                and np.allclose(delivered * cap_max, c_max * series),
            )
        )
        rated[lk] = float(cap_max)
    refuse_bases(bad_basis, "firm Link(s)")
    if bad:
        raise OutageRateError(
            f"outage rate outside [0, 1) on firm Link(s): {', '.join(bad)}. "
            "An outage rate is a probability-like unavailability; fix the "
            "value (or clear it) before running an adequacy engine on this "
            "network."
        )
    return split_plants(units, n, "Link", rated, cfg, island), notes, cands


def nothing_to_sample(inputs) -> str | None:
    """The shared refusal (AL-7): ``None`` when the fleet samples something,
    else the message, decided on the fleet the caller samples (GK A (20)).
    It names only what that fleet's walk established (#1318 F1): each
    supplying Link's own reason when the Link walk built it, nothing about
    Links otherwise."""
    if inputs.units:
        return None
    links = tuple(getattr(inputs, "supply_links", ()) or ())
    clause = ""
    if links:
        # Only a fleet the Link walk built names Links; a generator-only
        # fleet (mc_loop's `snapshot_inputs`) claims nothing about them.
        about = [
            s
            for s in (getattr(inputs, "fleet_notes", ()) or ())
            if any(re.search(rf"(?<![\w-]){re.escape(lk)}(?![\w-])", s) for lk in links)
        ]
        clause = (
            " — and no Link supplying an electrical bus is sampled ("
            + ("; ".join(about) if about else ", ".join(links))
            + ")"
        )
    return (
        f"{NOTHING_TO_SAMPLE} (unavailability + MTTR), so the sampled "
        f"fleet is empty{clause}. An empty fleet would report the entire "
        "horizon as loss of load, which is a statement about missing "
        "input data, not about the system"
    )
