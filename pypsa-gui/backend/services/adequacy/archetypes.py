"""
Energy Hub archetype packs — apply / undo network overlays + SolverConfig patch.

Design: docs/superpowers/specs/2026-09-14-eh-reference-design.md §3, §6
Plan: Phase 1 (no SCR; import overlays + DSR preflight only).
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from typing import Any
from collections.abc import Callable

from models.energy_hub import ArchetypePack, ImportOverlaySpec
try:
    from gridspine.drivers.process_chain import truthy as _truthy
except ImportError:  # a build without gridspine: the one pinned fallback, not a new copy
    from services.solver.process_uc import _fallback_truthy as _truthy


class ArchetypePackError(ValueError):
    """Pack cannot be applied (missing import Links, invalid overlay, …)."""


@dataclass
class ApplyResult:
    undo: Callable[[], None]
    pack_hash: str
    archetype: str
    import_links: list[str]
    warnings: list[str]


def pack_hash(pack: ArchetypePack) -> str:
    payload = pack.model_dump(mode="json")
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def select_import_links_with_rule(
        n, overlay: ImportOverlaySpec) -> tuple[list[str], str]:
    """Spec §6 selection, returning which rule matched.

    Rule names: ``"eh_role"`` (1), ``"eh_poc"`` (2), ``"carrier"`` (3), or
    ``"none"`` when nothing matched.
    """
    if n.links is None or n.links.empty:
        return [], "none"

    links = n.links
    # 1) eh_role == grid_import
    if "eh_role" in links.columns:
        role_hits = [
            str(i) for i in links.index
            if str(links.at[i, "eh_role"]) == "grid_import"
        ]
        if role_hits:
            return role_hits, "eh_role"

    # 2) either endpoint bus tagged eh_poc
    poc_buses = _poc_buses(n)
    if poc_buses:
        hits = []
        for i in links.index:
            b0 = str(links.at[i, "bus0"]) if "bus0" in links.columns else ""
            b1 = str(links.at[i, "bus1"]) if "bus1" in links.columns else ""
            if b0 in poc_buses or b1 in poc_buses:
                hits.append(str(i))
        if hits:
            return hits, "eh_poc"

    # 3) carrier ∈ import_carriers
    carriers = {str(c) for c in (overlay.import_carriers or [])}
    if carriers and "carrier" in links.columns:
        hits = [
            str(i) for i in links.index
            if str(links.at[i, "carrier"]) in carriers
        ]
        if hits:
            return hits, "carrier"

    return [], "none"


def select_import_links(n, overlay: ImportOverlaySpec) -> list[str]:
    """Spec §6 selection order: eh_role → eh_poc bus → carrier fallback."""
    return select_import_links_with_rule(n, overlay)[0]


def _poc_buses(n) -> set[str]:
    if n.buses is None or n.buses.empty or "eh_poc" not in n.buses.columns:
        return set()
    return {str(b) for b in n.buses.index if _truthy(n.buses.at[b, "eh_poc"])}


def dsr_double_count_warnings(n, *, dsr_buses: list[str]) -> list[str]:
    """Mirror validation_service._check_dsr_coherence double-count messages."""
    out: list[str] = []
    su_buses: set[str] = set()
    if n.storage_units is not None and not n.storage_units.empty \
            and "bus" in n.storage_units.columns:
        su_buses = set(n.storage_units["bus"].astype(str))
    link_buses: set[str] = set()
    if n.links is not None and not n.links.empty:
        for col in ("bus0", "bus1"):
            if col in n.links.columns:
                link_buses |= set(n.links[col].astype(str))
    for bus in dsr_buses:
        bus = str(bus)
        if n.buses is None or bus not in n.buses.index:
            out.append(f"DSR opt-in bus '{bus}' does not exist on the network.")
            continue
        if bus in su_buses or bus in link_buses:
            out.append(
                f"Bus '{bus}' is opted into demand response but already "
                "hosts modelled flexibility (a storage unit or link). The "
                "DSR slack would count the same flexibility twice — either "
                "remove the opt-in or accept the deliberate double count."
            )
    return out


def solver_config_patch(pack: ArchetypePack) -> dict[str, Any]:
    """SolverConfig field patch derived from the pack (DSR stays off here)."""
    patch: dict[str, Any] = {}
    avail = pack.availability
    if avail.ens_cap_permyriad is not None:
        patch["ens_cap_permyriad"] = float(avail.ens_cap_permyriad)
    # DSR never silently global — callers must use solver_config_patch_with_preflight
    # with explicit buses to enable the tier.
    return patch


def solver_config_patch_with_preflight(
        pack: ArchetypePack, *, network,
        dsr_buses: list[str] | None = None,
        dsr_price_eur_per_mwh: float = 100.0,
        dsr_share_of_load: float = 0.1,
) -> tuple[dict[str, Any], list[str]]:
    """Patch + warnings. Enables DSR only when dsr_opt_in and buses provided.

    P17: also orients and sets the energy import cap (pack-only cfg fields);
    raises ``ArchetypePackError`` where the cap cannot be honestly metered.
    """
    patch = solver_config_patch(pack)
    warnings: list[str] = []
    energy_patch, energy_notes = import_energy_patch(network, pack)
    patch.update(energy_patch)
    warnings.extend(energy_notes)
    if not pack.dsr_opt_in:
        return patch, warnings
    buses = [str(b) for b in (dsr_buses or [])]
    if not buses:
        warnings.append(
            "weak_flexible pack has dsr_opt_in=True but no dsr_buses were "
            "supplied — DSR stays OFF (never applied globally; double-count "
            "hazard on networks that already model flexibility)."
        )
        return patch, warnings
    warnings.extend(dsr_double_count_warnings(network, dsr_buses=buses))
    patch["dsr_price_eur_per_mwh"] = float(dsr_price_eur_per_mwh)
    patch["dsr_share_of_load"] = float(dsr_share_of_load)
    patch["dsr_buses"] = buses
    return patch, warnings


def min_p_min_pu(network, lid: str) -> float:
    """Lowest ``p_min_pu`` a Link can take, static and time series. A NaN
    static value reads as 0 (PyPSA's default) so it cannot mask a negative
    series (``min(nan, x)`` is nan, and ``nan < 0`` is False)."""
    import math

    links = network.links
    lo = 0.0
    if "p_min_pu" in links.columns:
        try:
            v = float(links.at[lid, "p_min_pu"])
            lo = v if math.isfinite(v) else 0.0
        except (TypeError, ValueError):
            lo = 0.0
    p_min_t = getattr(getattr(network, "links_t", None), "p_min_pu", None)
    if p_min_t is not None and lid in getattr(p_min_t, "columns", []):
        series = p_min_t[lid].astype(float)
        if series.notna().any():
            lo = min(lo, float(series.min(skipna=True)))
    return lo


def metered_import_links(network, pack: ArchetypePack) -> tuple[list[str], list[str]]:
    """Import Links oriented grid → hub (P17), plus notes.

    The hub side comes from the P11 boundary rule (``hub_boundary_copy``);
    a Link with ``bus0`` beyond and ``bus1`` inside the hub is metered as
    ``η·p0`` delivered. A one-way hub → grid Link can only export and is
    left out with a note. Raises ``ArchetypePackError`` for an unorientable
    boundary, a bidirectional Link, or no grid → hub Link at all.
    """
    try:
        _copy, info = hub_boundary_copy(network, pack)
    except HubBoundaryError as exc:
        raise ArchetypePackError(
            "energy import cap needs the hub side of the import boundary: "
            f"{exc}") from exc
    hub = set(info.get("hub_buses") or [])
    links = network.links
    metered: list[str] = []
    notes: list[str] = []
    for lid in info.get("import_links") or []:
        lid = str(lid)
        b0, b1 = str(links.at[lid, "bus0"]), str(links.at[lid, "bus1"])
        lo = min_p_min_pu(network, lid)
        if lo < 0:
            raise ArchetypePackError(
                f"energy import cap: import Link {lid!r} is bidirectional "
                f"(p_min_pu {lo:g} < 0); capping only its import direction is "
                "not supported in v1")
        if b1 in hub and b0 not in hub:
            metered.append(lid)
        elif b0 in hub and b1 not in hub:
            notes.append(
                f"energy import cap: Link {lid!r} runs hub → grid (one-way), "
                "so it can only export — left out of the cap")
        else:
            notes.append(
                f"energy import cap: Link {lid!r} does not cross the hub "
                "boundary — left out of the cap")
    if not metered:
        raise ArchetypePackError(
            "energy import cap: no selected import Link runs grid → hub "
            "(bus0 beyond the hub, bus1 inside it)")
    return sorted(metered), notes


def import_energy_patch(network, pack: ArchetypePack) -> tuple[dict[str, Any], list[str]]:
    """The pack-only energy-cap cfg fields (spec §6 P17 amendment)."""
    energy = pack.import_overlay.import_energy_mwh_per_year
    wants_lever = bool(getattr(pack.levers, "import_energy", False))
    if energy is None and not wants_lever:
        return {}, []
    if pack.archetype != "weak_flexible":
        raise ArchetypePackError(
            "import_energy_mwh_per_year / the import_energy lever apply only "
            f"to weak_flexible; {pack.archetype} "
            + ("imports freely" if pack.archetype == "strong_grid"
               else "imports nothing"))
    if network is None:
        raise ArchetypePackError("energy import cap needs the network to orient")
    links, notes = metered_import_links(network, pack)
    patch: dict[str, Any] = {"import_energy_links": links}
    if energy is not None:
        patch["import_energy_cap_mwh_per_year"] = float(energy)
        notes = [f"energy import cap {float(energy):,.0f} MWh/yr on "
                 f"{', '.join(links)} (η·p0 at the hub)"] + notes
    return patch, notes


def _save_link_power(n, name: str) -> dict[str, float]:
    row: dict[str, object] = {
        "p_nom": float(n.links.at[name, "p_nom"]),
    }
    if "p_nom_max" in n.links.columns:
        try:
            row["p_nom_max"] = float(n.links.at[name, "p_nom_max"])
        except (TypeError, ValueError):
            pass
    if "p_max_pu" in n.links.columns:
        row["p_max_pu"] = float(n.links.at[name, "p_max_pu"])
    if "p_min_pu" in n.links.columns:
        row["p_min_pu"] = float(n.links.at[name, "p_min_pu"])
    return row


def _restore_link_power(n, name: str, saved: dict[str, float]) -> None:
    for col, val in saved.items():
        if col.startswith("t_"):
            attr = col[2:]
            ts = getattr(getattr(n, "links_t", None), attr, None)
            if ts is not None and name in getattr(ts, "columns", []):
                ts[name] = val
            continue
        if col in n.links.columns:
            n.links.at[name, col] = val


def _mw(v: float) -> str:
    """Display only: the compare that decides a change is always exact."""
    return "unlimited" if v == float("inf") else f"{v:,.6g} MW"


def _link_float(n, name: str, col: str) -> float | None:
    if col not in n.links.columns:
        return None
    try:
        return float(n.links.at[name, col])
    except (TypeError, ValueError):
        return None


def _require_mw(n, selected: list[str]) -> None:
    """The weak-grid cap is in MW: refuse an import Link whose grid side
    counts in another unit (review-gk unit rule), never a silent mix."""
    from services.process_products import bus_unit

    for name in selected:
        bus = str(n.links.at[name, "bus0"])
        unit = bus_unit(n, bus)
        if unit not in ("", "MWh"):
            raise ArchetypePackError(
                f"the grid connection is measured in {unit}, not MW; the "
                "weak-grid study's import cap cannot be applied to it")


def _connection_shares(n, selected: list[str], total: float) -> dict[str, float]:
    """Each import Link's part of the weak-grid cap, in proportion to its
    ``p_nom``: with its ``p_max_pu`` kept, the Links then bring the share of the
    limit that readiness shows (an even split gave a derated Link more). The
    network's own summed rating keeps every ``p_nom``, to the last digit."""
    if len(selected) == 1:
        return {selected[0]: float(total)}
    own = {s: float(n.links.at[s, "p_nom"]) for s in selected}
    rating = sum(own.values())
    if not rating > 0:
        raise ArchetypePackError(
            "your grid connections have a total size of 0 MW, so the weak-grid "
            "study cannot share its cap between them: give each a size first")
    if math.isclose(float(total), rating, rel_tol=1e-12):
        return own
    return {s: float(total) * v / rating for s, v in own.items()}


def _connection_writes(n, pack: ArchetypePack, selected: list[str],
                       *, keep_connection: bool) -> list[dict[str, Any]]:
    """Every write the pack overlay makes to a user value, before it is made:
    ``{link, attr, before, after}`` (a ``t_`` attr is a time series written
    whole; its ``before`` is None). The one source for both
    `apply_archetype_pack_detailed` and `planned_changes`, so the preview never
    drifts from the apply. Compares are exact; text rounds for display only."""
    writes: list[dict[str, Any]] = []

    def put(link, attr, before, after):
        if before != after:                 # a series' None always differs
            writes.append({"link": link, "attr": attr,
                           "before": before, "after": after})

    if pack.archetype == "off_grid":
        # Class-B discipline: zero flow via p_max_pu/p_min_pu, keep p_nom > 0
        # so validation's link_p_nom_invalid does not fire.
        for name in selected:
            for attr in ("p_max_pu", "p_min_pu"):
                cur = _link_float(n, name, attr)
                if cur is not None:
                    put(name, attr, cur, 0.0)
            for attr in ("p_max_pu", "p_min_pu"):
                ts = getattr(getattr(n, "links_t", None), attr, None)
                if ts is not None and name in getattr(ts, "columns", []) \
                        and not (ts[name] == 0.0).all():
                    put(name, f"t_{attr}", None, 0.0)
    elif pack.archetype == "weak_flexible":
        # Keep or accept, a weak-grid study reads the connection in MW.
        _require_mw(n, selected)
        if keep_connection:
            return writes
        total = pack.import_overlay.import_p_nom_mw
        if total is None:
            raise ArchetypePackError(
                "the weak-grid study needs a grid connection cap in MW")
        shares = _connection_shares(n, selected, total)
        for name in selected:
            each = shares[name]
            put(name, "p_nom", float(n.links.at[name, "p_nom"]), each)
            cur = _link_float(n, name, "p_nom_max")
            # Only an existing max is tightened (inf included); NaN is left.
            if cur is not None and cur == cur:
                put(name, "p_nom_max", cur, each)
    return writes


_KIND_OF = {"p_nom": "connection_limit", "p_nom_max": "expansion_limit",
            "p_max_pu": "connection_closed", "p_min_pu": "connection_closed",
            "t_p_max_pu": "connection_closed", "t_p_min_pu": "connection_closed"}


def _expansion_text(cap: str, limit: str, before: float, after: float,
                    k: int) -> str:
    if after == float("inf"):
        # Some Links keep no bound, so the connection as a whole stays
        # unlimited; say what the study does bound.
        return (f"The study {limit} how far some of your {k} grid connections "
                "can be expanded; the connection as a whole stays unlimited.")
    return (f"The study {cap} how far your grid connection can be expanded "
            f"at {_mw(after)} (your project: {_mw(before)}).")


def _rows(n, pack: ArchetypePack, selected: list[str],
          writes: list[dict[str, Any]], *,
          off_grid_chosen: bool) -> list[dict[str, Any]]:
    by_kind: dict[str, list[dict[str, Any]]] = {}
    for w in writes:
        by_kind.setdefault(_KIND_OF[w["attr"]], []).append(w)
    rows: list[dict[str, Any]] = []
    k = len(selected)
    many = f" over its {k} connections" if k > 1 else ""

    def limit(v: float | None) -> float:
        # A missing or NaN bound is no bound: unlimited, never "nan MW".
        return float("inf") if v is None or v != v else v

    def total_after(attr: str, ws: list[dict[str, Any]]) -> float:
        new = {w["link"]: w["after"] for w in ws}
        ends = [limit(new.get(s, _link_float(n, s, attr))) for s in selected]
        cap = pack.import_overlay.import_p_nom_mw
        if pack.archetype == "weak_flexible" and cap is not None and ends == list(
                _connection_shares(n, selected, cap).values()):
            # Every Link ends at its share: the summed limit is the pack's
            # cap itself (no float drift from summing the shares).
            return float(cap)
        return sum(ends)

    if "connection_limit" in by_kind:
        before = sum(float(n.links.at[s, "p_nom"]) for s in selected)
        after = total_after("p_nom", by_kind["connection_limit"])
        def say(v: str) -> str:
            return (f"The study {v} your grid connection limit to "
                    f"{_mw(after)}{many} (your project: {_mw(before)}).")
        text = (say("would set"), say("set"))
        rows.append({"kind": "connection_limit", "before_mw": before,
                     "after_mw": after, "needs_accept": True, "text": text[0],
                     "done": text[1], "writes": by_kind["connection_limit"]})
    if "expansion_limit" in by_kind:
        ws = by_kind["expansion_limit"]
        # Summed over every import Link, as the limit is; unlimited when one is.
        before = sum(limit(_link_float(n, s, "p_nom_max")) for s in selected)
        after = total_after("p_nom_max", ws)
        rows.append({
            "kind": "expansion_limit", "before_mw": before, "after_mw": after,
            "needs_accept": True,
            "text": _expansion_text("would cap", "would limit", before, after, k),
            "done": _expansion_text("capped", "limited", before, after, k),
            "writes": ws})
    if "connection_closed" in by_kind:
        before = sum(float(n.links.at[s, "p_nom"]) for s in selected)
        rows.append({
            "kind": "connection_closed", "before_mw": before, "after_mw": 0.0,
            "needs_accept": not off_grid_chosen,
            "text": (f"The off-grid study would close your {_mw(before)} grid "
                     "connection: no power is imported."),
            "done": (f"The off-grid study closed your {_mw(before)} grid "
                     "connection: no power is imported."),
            "writes": by_kind["connection_closed"]})
    return rows


def planned_changes(n, pack: ArchetypePack, *, keep_connection: bool = False,
                    off_grid_chosen: bool = False) -> list[dict[str, Any]]:
    """What the study pack would change in the user's network, listed before
    Run (template-e2e 10, owner decision TE2E-10-ASK-1). Reads only.

    One row per kind (``connection_limit``, ``expansion_limit``,
    ``connection_closed``): ``before_mw``, ``after_mw``, ``needs_accept``,
    plain ``text`` with no raw ids, and the exact per-Link ``writes`` that
    `apply_archetype_pack_detailed` makes with the same ``keep_connection``.
    ``off_grid_chosen``: off_grid is the user's own saved site type, which
    counts as the accept for closing the connection (GK A); otherwise that
    row needs an accept too."""
    selected = select_import_links(n, pack.import_overlay)
    if not selected:
        return []
    writes = _connection_writes(n, pack, selected, keep_connection=keep_connection)
    return _rows(n, pack, selected, writes, off_grid_chosen=off_grid_chosen)


def apply_archetype_pack(n, pack: ArchetypePack) -> Callable[[], None]:
    return apply_archetype_pack_detailed(n, pack).undo


def apply_archetype_pack_detailed(n, pack: ArchetypePack, *,
                                  keep_connection: bool = False) -> ApplyResult:
    """Apply import overlay (spec §6). Returns undo + metadata.

    ``keep_connection`` (template-e2e 10): a weak_flexible pack leaves the
    user's connection limit and expansion bound as built; the study's cap is
    then the user's own limit. The writes are `planned_changes`' writes."""
    overlay = pack.import_overlay
    selected = select_import_links(n, overlay)
    warnings: list[str] = []

    if pack.archetype in ("weak_flexible", "off_grid") and not selected:
        raise ArchetypePackError(
            f"archetype {pack.archetype!r} requires identifiable import "
            "Links (eh_role=grid_import, eh_poc bus, or import_carriers); "
            "none matched"
        )
    if pack.archetype not in ("strong_grid", "weak_flexible", "off_grid"):
        raise ArchetypePackError(f"unknown archetype {pack.archetype}")

    saved: dict[str, dict[str, object]] = {
        name: _save_link_power(n, name) for name in selected
    }
    writes = _connection_writes(n, pack, selected,
                                keep_connection=keep_connection)
    before = n.meta.get(META_DRAWN)
    n.meta[META_DRAWN] = _drawn_ends(n, selected)
    rows = _rows(n, pack, selected, writes, off_grid_chosen=True)
    for w in writes:
        name, attr = w["link"], w["attr"]
        if attr.startswith("t_"):
            ts = getattr(n.links_t, attr[2:])
            saved[name][attr] = ts[name].copy()
            ts[name] = w["after"]
        else:
            n.links.at[name, attr] = w["after"]
    warnings.extend(r["done"] for r in rows)
    if pack.archetype == "weak_flexible":
        if keep_connection:
            limit = sum(float(n.links.at[s, "p_nom"]) for s in selected)
            warnings.append(
                f"The study kept your grid connection limit of {_mw(limit)}.")
        else:
            # The apply has written the shares, so each p_nom now is one.
            over = [(f, float(n.links.at[s, "p_nom"])) for s in selected
                    if (f := _link_float(n, s, "p_nom_min")) is not None and f == f]
            over = [(f, each) for f, each in over if f > each + 1e-9]
            if over:
                floor, each = max(over)
                warnings.append(
                    f"Your grid connection has a minimum size of "
                    f"{_mw(floor)}, above the study's cap of {_mw(each)}"
                    f"{' on that connection' if len(selected) > 1 else ''}; the "
                    "study may find no solution.")

    def undo() -> None:
        n.meta.pop(META_DRAWN, None)
        if before is not None:
            n.meta[META_DRAWN] = before
        for name, vals in saved.items():
            if name in n.links.index:
                _restore_link_power(n, name, vals)

    return ApplyResult(
        undo=undo,
        pack_hash=pack_hash(pack),
        archetype=pack.archetype,
        import_links=list(selected),
        warnings=warnings,
    )


# ── P11: hub boundary for MC certification ──────────────────────────────────

class HubBoundaryError(ValueError):
    """The hub side of the import boundary cannot be established."""


# Synthetic MC unit standing in for an import Link that carries its own
# outage data (spec §4 amendment / Q7). Not a slack name or carrier, so the
# MC fleet builder treats it as an ordinary two-state electrical unit.
IMPORT_UNIT_PREFIX = "eh_import_unit_"
IMPORT_UNIT_CARRIER = "eh_grid_import"


def _branch_edges(n, *, exclude_links: set[str]) -> list[tuple[str, str]]:
    edges: list[tuple[str, str]] = []
    for attr in ("lines", "transformers"):
        df = getattr(n, attr, None)
        if df is None or df.empty:
            continue
        for b0, b1 in zip(df["bus0"].astype(str), df["bus1"].astype(str)):
            edges.append((b0, b1))
    links = getattr(n, "links", None)
    if links is not None and not links.empty:
        bus_cols = [c for c in links.columns
                    if c.startswith("bus") and c[3:].isdigit()]
        for name in links.index:
            if str(name) in exclude_links:
                continue
            ends = [str(links.at[name, c]) for c in bus_cols
                    if str(links.at[name, c]).strip() not in ("", "nan", "None")]
            for other in ends[1:]:
                edges.append((ends[0], other))
    return edges


def _components(buses: list[str], edges) -> list[set[str]]:
    adj: dict[str, set[str]] = {b: set() for b in buses}
    for a, b in edges:
        if a in adj and b in adj:
            adj[a].add(b)
            adj[b].add(a)
    seen: set[str] = set()
    comps: list[set[str]] = []
    for b in buses:
        if b in seen:
            continue
        stack, comp = [b], set()
        while stack:
            x = stack.pop()
            if x in comp:
                continue
            comp.add(x)
            stack.extend(adj[x] - comp)
        seen |= comp
        comps.append(comp)
    return comps


def _refuse_loads_off(n, buses: set[str]) -> None:
    """The buses carry no load because every one on them is switched off:
    that, and not the boundary tags, is what to say."""
    from services.adequacy.demand import NoLoadInService, refuse_no_load

    if n.loads is None or "bus" not in n.loads.columns:
        return
    try:
        refuse_no_load(n, [i for i, b in n.loads["bus"].items() if str(b) in buses])
    except NoLoadInService as exc:
        raise HubBoundaryError(str(exc)) from exc


def _component_load(n, comp: set[str]) -> float:
    if n.loads is None or n.loads.empty or "bus" not in n.loads.columns:
        return 0.0
    from services.adequacy.demand import loads_in_service

    names = [str(l) for l in loads_in_service(n) if str(n.loads.at[l, "bus"]) in comp]
    if not names:
        return 0.0
    w = n.snapshot_weightings.generators
    total = 0.0
    p_set_t = getattr(n.loads_t, "p_set", None)
    for l in names:
        if p_set_t is not None and l in getattr(p_set_t, "columns", []):
            total += float((p_set_t[l].clip(lower=0) * w).sum())
        else:
            try:
                total += max(float(n.loads.at[l, "p_set"]), 0.0) * float(w.sum())
            except (TypeError, ValueError):
                pass
    return total


def _import_capacity_to_hub(n, link: str, far: set[str]) -> float:
    """MW an import Link can deliver INTO the hub (static + time-series pu)."""
    row = n.links.loc[link]
    p_nom = float(row.get("p_nom", 0.0) or 0.0)
    if bool(row.get("p_nom_extendable", False)):
        opt = row.get("p_nom_opt")
        try:
            if opt is not None and float(opt) == float(opt) and n.is_solved:
                p_nom = float(opt)
        except (TypeError, ValueError):
            pass

    def _pu(attr: str, default: float) -> float:
        ts = getattr(getattr(n, "links_t", None), attr, None)
        if ts is not None and link in getattr(ts, "columns", []):
            return float(ts[link].mean())
        try:
            return float(row.get(attr, default))
        except (TypeError, ValueError):
            return default

    # A two-state unit has ONE capacity: time-varying pu is averaged over the
    # horizon (neither its peak nor its trough stands for the whole study).
    if str(row.get("bus0")) in far:          # grid → hub: forward flow
        eff = float(row.get("efficiency", 1.0) or 1.0)
        forward = p_nom * _pu("p_max_pu", 1.0)
        # A connection energized in steps is firm only at its horizon minimum
        # (`energization.firm_energized_mw`), never at a horizon mean.
        from services.adequacy.energization import firm_energized_mw

        firm = firm_energized_mw(n, link)
        if firm is not None:
            forward = min(forward, firm)
        return max(forward, 0.0) * eff
    # hub → grid: only a reverse flow (p_min_pu < 0) imports
    return max(-p_nom * _pu("p_min_pu", 0.0), 0.0)


def unconnected_loads(n) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """``(electrical, others)``, each ``(load, bus)``: the loads with demand in a
    part of the network as drawn that neither the site nor the grid touches, when
    ``eh_role`` marks the import Links. The boundary would take such a part for
    the grid side, and its load would drop out of the certification (E4-52). A
    branch that is shut or not built still connects (E4-38 counts by the hour).
    Under the other rules such a part stays on the hub side."""
    from services.adequacy.demand import loads_in_service
    from services.carrier_kind import electric_loads

    if n.links.empty or "eh_role" not in n.links.columns or n.loads.empty:
        return [], []
    imports = [str(x) for x in n.links.index[n.links["eh_role"] == "grid_import"]]
    if not imports:
        return [], []
    buses = [str(b) for b in n.buses.index]
    touched = {str(n.links.at[x, c]) for x in imports for c in ("bus0", "bus1")}
    joined = set().union(*(c for c in _components(buses, _branch_edges(n, exclude_links=set()))
                           if c & touched))
    power = set(electric_loads(n))
    out: tuple[list, list] = ([], [])
    for load in loads_in_service(n):
        bus = str(n.loads.at[load, "bus"])
        if bus not in joined and _draws(n, load):
            out[str(load) not in power].append((str(load), bus))
    return out


#: ``n.meta``: which ends of each import Link got power before the pack shut or
#: capped it (``_brings_power``).
META_DRAWN = "eh_import_ends_before_pack"


class _DrawnEnds(dict):
    """The type marks what the pack itself wrote: a copy of the network keeps it, while a mark from a file
    reads as a plain dict and is ignored."""


def _drawn_ends(n, links) -> _DrawnEnds:
    out = _DrawnEnds()
    for link in links:
        try:
            out[link] = _brings_power(n, link)
        except _UNREADABLE:  # left out: the check of the loads then refuses
            continue
    return out


#: What reading a damaged network raises: a bus that does not exist, text or a list for a number, 10**400.
_UNREADABLE = (AttributeError, IndexError, KeyError, OverflowError, TypeError, ValueError)
UNREADABLE_COPY = ("The study can't read a load, a grid connection or the bus of one of them. Check that each stands on a "
                   "bus that exists and has numbers for its power, then run the study again.")


def _brings_power(n, link: str) -> list[bool]:
    """Whether an import Link can bring power to its ``bus0`` and to its ``bus1``."""
    b0, b1 = str(n.links.at[link, "bus0"]), str(n.links.at[link, "bus1"])
    return [_import_capacity_to_hub(n, link, {far}) > 0 for far in (b1, b0)]


def _role_hub(n, comps: list[set[str]], crit: set[str]) -> set[str]:
    """The hub's component under the ``eh_role`` rule (``hub_boundary_copy``)."""
    crit_comps = [c for c in comps if c & crit]
    if len(crit_comps) == 1:
        return crit_comps[0]
    if len(crit_comps) > 1:
        raise HubBoundaryError(
            "hub side ambiguous: eh_critical buses lie on both sides of the "
            "import Links — tag eh_poc on the grid-side bus")
    loads = sorted(((_component_load(n, c), i) for i, c in enumerate(comps)), reverse=True)
    if loads and loads[0][0] <= 0:
        _refuse_loads_off(n, set().union(*comps))
    if len(loads) > 1 and abs(loads[0][0] - loads[1][0]) <= 1e-9:
        raise HubBoundaryError(
            "hub side ambiguous: no eh_critical bus and two components "
            "carry the same load — tag eh_poc on the grid-side bus")
    return comps[loads[0][1]]


def _critical_buses(n) -> set[str]:
    if "eh_critical" not in n.buses.columns:
        return set()
    return {str(b) for b in n.buses.index if _truthy(n.buses.at[b, "eh_critical"])}


def loads_on_other_parts(n) -> tuple[list[tuple[str, str]], bool]:
    """``([(load, bus)], unsure)``: the electrical loads with demand on a part of the
    site that has an import Link of its own and no connection to the hub, and whether
    some of them may be the customers of a grid. ``eh_role`` marks the Links, and the
    boundary would take such a part for the grid side. Empty where the hub itself
    can't be told (``hub_boundary_copy`` refuses that)."""
    from services.adequacy.demand import loads_in_service
    from services.carrier_kind import electric_loads

    if n.links.empty or "eh_role" not in n.links.columns or n.loads.empty:
        return [], False
    imports = [str(x) for x in n.links.index[n.links["eh_role"] == "grid_import"]]
    if not imports:
        return [], False
    buses = [str(b) for b in n.buses.index]
    comps = _components(buses, _branch_edges(n, exclude_links=set(imports)))
    comp_of = {b: i for i, c in enumerate(comps) for b in c}
    try:
        hub = comps.index(_role_hub(n, comps, _critical_buses(n)))
    except HubBoundaryError:
        return [], False
    ends = {x: (comp_of[str(n.links.at[x, "bus0"])], comp_of[str(n.links.at[x, "bus1"])]) for x in imports}
    grid = {c for pair in ends.values() if hub in pair for c in pair} - {hub}
    parts: set[int] = set()
    either: set[int] = set()
    marked, drawn = _poc_buses(n), n.meta.get(META_DRAWN)
    if not isinstance(drawn, _DrawnEnds):
        drawn = {}
    for link, (a, b) in ends.items():
        if hub in (a, b) or a == b:
            continue
        # The site is the end without the point of connection (``eh_poc``), else the
        # end the Link can bring power to, as it was before the pack. Open both ways
        # or shut, it may be either. The hub's own grid is never one.
        ends_of = [c for c in (a, b) if c not in grid and not comps[c] & marked]
        if len(ends_of) == 1 and not {a, b} & grid:
            parts.add(ends_of[0])
            continue
        to_a, to_b = drawn.get(link) or _brings_power(n, link)
        found = {c for c, brings in ((a, to_a), (b, to_b)) if c in ends_of and (brings or to_a == to_b)}
        parts |= found
        if to_a == to_b:
            either |= found
    power = set(electric_loads(n))
    out = [(str(x), bus) for x in loads_in_service(n)
           if str(x) in power and comp_of[bus := str(n.loads.at[x, "bus"])] in parts and _draws(n, x)]
    return out, any(comp_of[bus] in either for _load, bus in out)


def _draws(n, load) -> bool:
    """Whether the load needs something in some hour."""
    series = n.loads_t.p_set
    mw = series[load] if load in series.columns else n.loads.loc[[load], "p_set"]
    return bool((mw.astype(float) > 0).any())


#: How many loads a sentence or a list of notes names; the rest are counted.
_LOADS_NAMED = 5


def _load_on_bus(load, bus) -> str:
    from services.adequacy.scope_statements import shown_name

    return f"“{shown_name(load)}” on bus “{shown_name(bus)}”"


def _left_out_notes(loads, one: str, more: str) -> list[str]:
    """A note for each of the first loads (``one`` follows its name), and one that counts the rest."""
    notes = [f"Load {_load_on_bus(load, bus)} {one}" for load, bus in loads[:_LOADS_NAMED]]
    if (k := len(loads) - _LOADS_NAMED) > 0:
        notes.append(f"1 more load {one}" if k == 1 else f"{k} more loads {more}")
    return notes


def unconnected_refusal(n) -> str | None:
    """Why a site with a load apart from the hub can't be certified, naming up to five of each kind:
    those with no connection at all, and those on a part with an import of its own. A network that
    can't be read is refused too: such a load would drop out without a word."""
    try:
        return _unconnected_refusal(n)
    except _UNREADABLE:
        return UNREADABLE_COPY


def _unconnected_refusal(n) -> str | None:
    def named(loads):
        said = [_load_on_bus(load, bus) for load, bus in loads[:_LOADS_NAMED]]
        if len(loads) > _LOADS_NAMED:
            said.append(f"{len(loads) - _LOADS_NAMED} more")
        return said[0] if len(said) == 1 else f"{', '.join(said[:-1])} and {said[-1]}"

    out = []
    if apart := unconnected_loads(n)[0]:
        one = len(apart) == 1
        out.append(f"Load{'' if one else 's'} {named(apart)} {'has' if one else 'have'} no connection to the site or to "
                   "the grid. " + ("Connect it, switch it off or delete it" if one else
                                   "Connect them, switch them off or delete them") + ", then run the study again.")
    parts, unsure = loads_on_other_parts(n)
    if parts:
        out.append(f"{f'Load {named(parts)} is' if len(parts) == 1 else f'Loads {named(parts)} are'} on a part of the "
                   "site that no connection joins to the rest. Connect the parts, or study them as two projects." + (
                       " If a load named here is a customer of the grid, tick “Grid point of connection (PoC)” on the "
                       "grid's bus." if unsure else "") + " The study can only check the reliability of one connected site.")
    return " ".join(out) or None


def hub_boundary_copy(n, pack: ArchetypePack):
    """A copy of ``n`` holding only the hub side of the import boundary.

    The MC/COPT engine is copper-plate and network-free: without this, a
    generator on the grid side of an islanded import Link counts as local
    firm capacity (plan P11 / B1, R1). Returns ``(copy, info)``; raises
    ``HubBoundaryError`` when the hub side cannot be established.

    Hub side, by the §6 rule that selected the import Links:

    * ``eh_poc`` — components holding a PoC bus are the far side; the hub is
      every other component (none left → ambiguous).
    * ``eh_role`` — the component holding the ``eh_critical`` buses, else the
      one with the largest weighted load (tie or critical buses split across
      components → ambiguous).
    * ``carrier`` fallback — refused: it also matches internal hub Links.
    * no import Links — the whole network is the hub.

    Always refused (``HubBoundaryError``), whatever the rule — each would let
    the copper-plate MC sample the grid's fleet as local capacity:

    * a selected import Link whose endpoints stay connected through another
      Line/Link (it does not separate the grid from the hub);
    * a load that no branch joins to the site or to the grid
      (``unconnected_loads``), or one on a part of the site with an import of
      its own (``loads_on_other_parts``);
    * an ``eh_critical`` bus beyond the boundary (tags point the wrong way);
    * a hub side that serves no load.

    Import Links carrying their OWN outage data enter as one two-state unit
    of their hub-side capacity (decision 6: import is firm only when its
    outages are modelled); the rest are excluded.
    """
    from services.adequacy.assumed_ranges import SOURCE as RANGE_SOURCE
    from services.adequacy.occurrence import resolve_outage_params

    links, rule = select_import_links_with_rule(n, pack.import_overlay)
    # A solved network with its solver model attached cannot be copied.
    model = getattr(n, "model", None)
    if model is not None and getattr(model, "solver_model", None) is not None:
        model.solver_model = None
    mc = n.copy()
    info: dict[str, Any] = {
        "rule": rule, "import_links": list(links), "hub_buses": [],
        "removed_buses": [], "removed_generators": [],
        "import_units": [], "excluded_import_links": [],
    }
    if rule == "none":
        info["hub_buses"] = sorted(str(b) for b in mc.buses.index)
        return mc, info
    if rule == "carrier":
        raise HubBoundaryError(
            "import Links were selected only by carrier (spec §6 rule 3), which "
            "also matches internal hub Links — the hub side cannot be "
            "established; tag the grid-side Link eh_role=grid_import or the "
            "grid-side bus eh_poc to check the goal on the hub side")

    if refusal := unconnected_refusal(mc):
        raise HubBoundaryError(refusal)
    if others := unconnected_loads(mc)[1]:
        info["loads_left_out"] = _left_out_notes(
            others, "has no connection to the site or to the grid. The outage study leaves it out.",
            "have no connection to the site or to the grid. The outage study leaves them out.")
    buses = [str(b) for b in mc.buses.index]
    comps = _components(buses, _branch_edges(mc, exclude_links=set(links)))
    comp_of = {b: i for i, c in enumerate(comps) for b in c}
    # Every selected import Link must SEPARATE its endpoints: if a parallel
    # Line/Link still connects both sides, removing the far side is
    # impossible and the copper-plate MC would count the grid as local.
    bus_cols = [c for c in mc.links.columns
                if c.startswith("bus") and c[3:].isdigit()]
    for link in links:
        ends = {str(mc.links.at[link, c]) for c in bus_cols
                if str(mc.links.at[link, c]).strip() not in ("", "nan", "None")}
        if len({comp_of.get(b) for b in ends}) <= 1:
            raise HubBoundaryError(
                f"import Link {link!r} does not separate the hub from the "
                "grid — another Line/Link still connects both sides; tag "
                "every grid-side connection eh_role=grid_import (or tag the "
                "grid-side bus eh_poc) so the grid can be excluded")
    crit = _critical_buses(mc)
    if rule == "eh_poc":
        poc = _poc_buses(mc)
        hub_comps = [c for c in comps if not (c & poc)]
        if not hub_comps:
            raise HubBoundaryError(
                "hub side ambiguous: every connected component holds an eh_poc "
                "bus — tag eh_poc on the grid-side bus only")
        hub = set().union(*hub_comps)
    else:  # eh_role
        hub = _role_hub(mc, comps, crit)

    far = set(buses) - hub
    # Sanity of the chosen side: a critical bus beyond the boundary, or a hub
    # that serves no load, means the tags point the wrong way — certifying
    # would sample the grid's fleet against nothing (gate probe P4).
    if crit & far:
        raise HubBoundaryError(
            "hub side inverted: eh_critical bus(es) "
            f"{sorted(crit & far)} lie beyond the import boundary — eh_poc "
            "must tag the GRID-side bus")
    if _component_load(mc, hub) <= 0:
        _refuse_loads_off(mc, hub)
        raise HubBoundaryError(
            "hub side has no load — the boundary tags probably point the "
            "wrong way (eh_poc must tag the GRID-side bus)")
    info["hub_buses"] = sorted(hub)
    info["removed_buses"] = sorted(far)
    from services.adequacy.demand import loads_in_service
    from services.carrier_kind import electric_loads
    power = set(electric_loads(mc))
    try:
        theirs = [(load, mc.loads.at[load, "bus"]) for load in loads_in_service(mc)
                  if str(load) in power and str(mc.loads.at[load, "bus"]) in far and _draws(mc, load)]
    except _UNREADABLE as exc:
        raise HubBoundaryError(UNREADABLE_COPY) from exc
    if theirs:
        info["loads_left_out"] = info.get("loads_left_out", []) + _left_out_notes(
            theirs, "is on the grid side of the connection and isn't counted.",
            "are on the grid side of the connection and aren't counted.")

    # Import units (Q7) — computed on the pack-applied network, before removal.
    params = resolve_outage_params(mc, "links") if links else None
    units: list[dict[str, Any]] = []
    energy_budget = pack.import_overlay.import_energy_mwh_per_year
    for link in links:
        src = params.at[link, "source"] if params is not None else "missing"
        if energy_budget is not None:
            # P17 gate: the LP may import at most E MWh/yr; a full-power
            # two-state unit available all year would certify on imports
            # the plan was not allowed to use.
            info["excluded_import_links"].append(
                {"link": link, "reason": (
                    f"energy budget of {float(energy_budget):,.0f} MWh/yr — an "
                    "energy-limited import is not firm capacity in the MC")})
            continue
        if src not in ("asset", RANGE_SOURCE):
            info["excluded_import_links"].append(
                {"link": link, "reason": "no outage data on the Link — import "
                 "is a planning limit, not firm capacity (decision 6)"})
            continue
        cap = _import_capacity_to_hub(mc, link, far)
        if cap <= 0:
            info["excluded_import_links"].append(
                {"link": link, "reason": "closed by the pack (0 MW into the hub)"})
            continue
        b0, b1 = str(mc.links.at[link, "bus0"]), str(mc.links.at[link, "bus1"])
        hub_bus = b1 if b0 in far else b0
        from services.adequacy.energization import firm_energized_mw

        from services.adequacy.energization import energized_mw_by_period

        firm = firm_energized_mw(mc, link)
        by_period = energized_mw_by_period(mc, link)
        units.append({
            "link": link, "bus": hub_bus, "capacity_mw": cap,
            "rate": float(params.at[link, "rate"]),
            "basis": str(params.at[link, "basis"]),
            "mttr_hours": float(params.at[link, "mttr_hours"]),
            **({"capacity_note": (
                f"energized in steps: credited at the horizon minimum ({firm:g} MW) as one "
                "two-state unit; energized by period: "
                + ", ".join(f"{p} {v:g} MW" for p, v in (by_period or {}).items()))}
               if firm is not None else {}),
        })

    def _drop(component: str, attr: str, mask_fn) -> list[str]:
        df = getattr(mc, attr, None)
        if df is None or df.empty:
            return []
        names = [str(i) for i in df.index if mask_fn(df, i)]
        if names:
            mc.remove(component, names)
        return names

    def _on_far(df, i) -> bool:
        return str(df.at[i, "bus"]) in far

    def _branch_far(df, i) -> bool:
        cols = [c for c in df.columns if c.startswith("bus") and c[3:].isdigit()]
        return any(str(df.at[i, c]) in far for c in cols)

    info["removed_generators"] = _drop("Generator", "generators", _on_far)
    _drop("Load", "loads", _on_far)
    _drop("StorageUnit", "storage_units", _on_far)
    _drop("Store", "stores", _on_far)
    _drop("Link", "links",
          lambda df, i: str(i) in set(links) or _branch_far(df, i))
    _drop("Line", "lines", _branch_far)
    _drop("Transformer", "transformers", _branch_far)
    if far:
        mc.remove("Bus", sorted(far))

    for u in units:
        name = f"{IMPORT_UNIT_PREFIX}{u['link']}"
        mc.add("Generator", name, bus=u["bus"], p_nom=u["capacity_mw"],
               p_nom_extendable=False, marginal_cost=0.0,
               carrier=IMPORT_UNIT_CARRIER)
        for col, key in (("outage_rate_value", "rate"),
                         ("outage_rate_basis", "basis"),
                         ("mttr_hours", "mttr_hours")):
            if col not in mc.generators.columns:
                mc.generators[col] = (float("nan") if col != "outage_rate_basis"
                                      else "")
            mc.generators.at[name, col] = u[key]
        info["import_units"].append({**u, "unit": name})
    return mc, info
