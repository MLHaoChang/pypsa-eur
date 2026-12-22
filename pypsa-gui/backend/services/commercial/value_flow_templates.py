"""
Value-flow templates: the five participant structures of spec §7 (Edge
Investment Case P3 WP3.2) and the sector templates (site-commercial-ux 04,
K6: data centre, C&I, e-mobility, IPP).

Plan: docs/superpowers/plans/2026-09-29-edge-investment-case-p3.md WP3.2.

`build(name, n, commercial, *, dsr_buses=())` → `TemplateResult(config,
draft_contracts, notes)`. Nothing is saved: the caller shows the config and the
drafts and saves them through the solver-config and value-flows routes. The
builders

  * never change `site_party` — the participant with that id gets the
    template's role (its hash is in `contracts_record` / `ppa_dispatch_hash`);
  * never invent a saved contract — a structure that needs one the config does
    not have gets an unsaved DRAFT whose money fields are `null`, so it cannot
    be saved (or solved) until the user prices it (`draft_needs:<id>:<fields>`);
  * own only site-side assets (`participants.classify_buses`), never a
    product slack (a `process_role` Generator: an LP term); grid-side
    assets are the market's; meter Links and network branches stay with the
    site party (a tenant carries the connection);
  * list every party the contracts name that is not a participant as an
    external, and never keep a participant among the externals — so the
    config passes the value-flows route on a config that has contracts;
  * pin a `template_version`; the fixture pins the versions and a hash of this
    module and the classifier code it relies on, so a change without a
    version bump fails a test.

`template_status` reports `template_edited` (the config changed since it was
built), `template_stale` (the site's assets, contracts or PoC changed) and
`template_outdated` (built by an older version of the builder).

Pure service: imports neither routers nor `solver_service`.
"""
from __future__ import annotations

import hashlib
import inspect
import json
import sys
from dataclasses import dataclass, field
from typing import Callable

from models.commercial import CommercialConfig, ValueFlowConfig
from models.process_unit import bus_values, product_roles
from services.commercial import participants as P
from services.commercial.contracts import is_financial_ppa
from services.commercial.lp_bindings import same_party

_FRAMES = (("Generator", "generators"), ("StorageUnit", "storage_units"),
           ("Store", "stores"), ("Link", "links"), ("Line", "lines"),
           ("Transformer", "transformers"))
_DEFAULT_EXTERNALS = tuple(ValueFlowConfig().externals)


class TemplateRefused(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass
class TemplateResult:
    config: ValueFlowConfig
    draft_contracts: list[dict] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


@dataclass
class _Site:
    """What a builder reads from the network."""

    assets: list[tuple[str, str]]              # site-side (component, name)
    generators: list[str]                      # site-side, not fuel supplies
    storage: list[tuple[str, str]]             # site-side StorageUnits and Stores
    loads: list[str]                           # loads on site-side buses
    load_bus: dict[str, str]
    meter_links: set[str]
    member_assets: dict[str, list[tuple[str, str]]]   # group member Link → its assets
    dsr_buses: tuple[str, ...]
    # Site-side Links with an end on the PoC side of a meter Link: the grid
    # connection, never a charger (K6c).
    connection_links: frozenset[str] = frozenset()


@dataclass
class Template:
    name: str
    version: str
    builder: Callable[[CommercialConfig, _Site], TemplateResult]


def code_sha() -> str:
    """Hash of everything a template's output depends on: this module and the
    classifier code in `participants` (WP3.2 review #7)."""
    parts = [inspect.getsource(sys.modules[__name__])]
    parts += [inspect.getsource(f) for f in (P.classify_buses, P.asset_side, P.is_fuel_supply,
                                             P.branch_edges, P._bfs)]
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()[:16]


def _digest(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"),
                                     default=str).encode()).hexdigest()[:16]


def _canonical(dump: dict) -> dict:
    for key, sort_key in (("participants", lambda x: x["id"].strip().casefold()),
                          ("asset_owners", lambda x: (x["component"], x["asset_id"])),
                          ("hub_members", lambda x: x["link"]),
                          ("tariff_payees", lambda x: json.dumps(x, sort_keys=True))):
        if key in dump:
            dump[key] = sorted(dump[key], key=sort_key)
    if "externals" in dump:
        dump["externals"] = sorted(e.strip().casefold() for e in dump["externals"])
    return dump


def config_digest(vf: ValueFlowConfig) -> str:
    """The digest a built config is stamped with: defaults left out (nested
    ones too, and a top-level value equal to its default in any order) and
    lists in canonical order, so a reordering or a new defaulted field is not
    an edit (WP3.2 review #8); its own `built_digest` left out, and the party
    board's splits (K4: the ledger reads `participants.template_view`), so a
    template's own split (`data_centre`) is not an edit either."""
    dump = _canonical(vf.model_dump(mode="json", exclude_defaults=True))
    default = _canonical(ValueFlowConfig().model_dump(mode="json"))
    dump = {k: v for k, v in dump.items()
            if k not in ("built_digest", "splits") and default.get(k) != v}
    return _digest(dump)


def _site(n, commercial: CommercialConfig, dsr_buses=()) -> _Site:
    sides = P.classify_buses(n, commercial)
    assets = []
    slacks = product_roles(n)
    for comp, frame in _FRAMES:
        for name in getattr(n, frame).index:
            if comp == "Generator" and str(name) in slacks:
                continue
            if P.asset_side(n, comp, str(name), sides)[0] == "site":
                assets.append((comp, str(name)))
    gens = [name for comp, name in assets
            if comp == "Generator" and not P.is_fuel_supply(n, commercial, name)]
    storage = [(c, a) for c, a in assets if c in ("StorageUnit", "Store")]
    load_bus = {str(ld): str(n.loads.at[ld, "bus"]) for ld in n.loads.index}
    loads = [ld for ld, b in load_bus.items() if b in sides.site]
    members: dict[str, list[tuple[str, str]]] = {}
    if commercial.group_members:
        edges = P.branch_edges(n, sides.meter_links)
        region = {m: set(P._bfs({str(n.links.at[m, "bus1"])}, edges))
                  for m in commercial.group_members if m in n.links.index}
        for comp, name in assets:
            if comp == "Link" and name in sides.meter_links:
                continue
            frame = getattr(n, dict(_FRAMES)[comp])
            cols = ["bus"] if comp in ("Generator", "StorageUnit", "Store") else \
                [c for c in ("bus0", "bus1", "bus2", "bus3", "bus4") if c in frame.columns]
            buses = {str(frame.at[name, c]) for c in cols if str(frame.at[name, c]) not in ("", "nan")}
            hits = [m for m, reg in region.items() if buses & reg]
            if len(hits) == 1:
                members.setdefault(hits[0], []).append((comp, name))
    poc = {str(n.links.at[m, c]) for m in sides.meter_links for c in ("bus0", "bus1")
           if m in n.links.index and str(n.links.at[m, c]) in sides.site}
    connection = frozenset(
        name for comp, name in assets if comp == "Link" and name not in sides.meter_links
        and {str(n.links.at[name, c]) for c in ("bus0", "bus1")} & poc)
    return _Site(assets=assets, generators=gens, storage=storage, loads=loads,
                 load_bus=load_bus, meter_links=sides.meter_links, member_assets=members,
                 dsr_buses=tuple(dsr_buses or ()), connection_links=connection)


_PARTY_KEYS = ("seller", "buyer", "sleeving_party", "lessor", "lessee", "counterparty",
               "provider", "customer", "retailer", "generator_owner")


def _contract_key(d: dict):
    """What a builder reads of one contract (a saved one dumped, or a draft):
    type, id, parties, assets, loads — never money fields, which a draft
    leaves for the user to fill."""
    return (d.get("type"), d.get("id"),
            sorted(str(d[k]) for k in _PARTY_KEYS if d.get(k) is not None),
            sorted(d.get("asset_ids") or []), sorted(d.get("load_ids") or []))


def inputs_digest(n, commercial: CommercialConfig, drafts=()) -> str:
    """What a builder reads: the site-side assets, the contracts' parties and
    assets, the PoC (WP3.2 review #9). A build stamps it with its own drafts
    counted as saved, so the normal flow — save the drafts once priced — is
    not stale; a changed party, asset or load of a draft is."""
    site = _site(n, commercial)
    contracts = sorted(
        [_contract_key(c.model_dump(mode="json")) for c in commercial.contracts]
        + [_contract_key(d) for d in drafts], key=json.dumps)
    return _digest({"assets": sorted(site.assets), "contracts": contracts,
                    "poc": commercial.poc_link, "group": list(commercial.group_members)})


def _free_id(commercial: CommercialConfig, base: str) -> str:
    taken = {c.id for c in commercial.contracts}
    cid, i = base, 1
    while cid in taken:
        i += 1
        cid = f"{base}_{i}"
    return cid


def _owned(assets, owner, skip=()) -> list[dict]:
    return [{"asset_id": name, "component": comp, "owner": owner}
            for comp, name in assets if (comp, name) not in skip]


def _participant(pid, name, role):
    return {"id": pid, "name": name, "role": role}


def _single_owner(commercial: CommercialConfig, site: _Site) -> TemplateResult:
    me = commercial.site_party
    notes = [] if site.assets else ["no_site_side_assets"]
    return TemplateResult(config=ValueFlowConfig.model_validate({
        "participants": [_participant(me, me, "site_owner")],
        "asset_owners": _owned(site.assets, me)}), notes=notes)


def _btm_ppas(commercial: CommercialConfig) -> list:
    """The saved PPAs the site buys behind the meter from another party."""
    me = commercial.site_party
    return [c for c in commercial.contracts if c.type == "ppa"
            and c.kind in ("as_consumed_btm", "pay_as_produced")
            and same_party(c.buyer, me) and not same_party(c.seller, me)]


def _refuse_a_contract_over(commercial: CommercialConfig, kind: str, assets, code: str,
                            message: str, keep=()) -> None:
    """Refuse when a saved contract of `kind` (other than those in `keep`)
    names one of `assets`, which the template would place itself."""
    kept = {c.id for c in keep}
    covered = {a for c in commercial.contracts if c.type == kind and c.id not in kept
               for a in c.asset_ids}
    if covered & set(assets):
        raise TemplateRefused(code, message)


def _refuse_a_ppa_over(commercial: CommercialConfig, site: _Site, message: str,
                       keep=()) -> None:
    """Refuse when a saved PPA (other than those in `keep`) covers a site-side
    generator the template would put on a contract of its own."""
    _refuse_a_contract_over(commercial, "ppa", site.generators, "template_conflicting_ppa",
                            message, keep=keep)


def _site_ppa(commercial: CommercialConfig, site: _Site, name: str, default_seller: str,
              notes: list[str], drafts: list[dict], skip=()) -> tuple[str, list[str], bool]:
    """The seller of the site's behind-the-meter PPA and the site-side
    generators it covers, and whether a saved one was found: the first saved
    one the site buys, else a draft with no price over every site-side
    generator not in `skip` (none drafted without one)."""
    me = commercial.site_party
    eligible = _btm_ppas(commercial)
    if len(eligible) > 1:
        notes.append("several_btm_ppas_first_used:" + ",".join(c.id for c in eligible))
    ppa = eligible[0] if eligible else None
    if ppa is not None:
        developer = ppa.seller
        if any(same_party(developer, e) for e in _DEFAULT_EXTERNALS):
            # Its default-payee tariff items become internal flows to the developer.
            notes.append(f"developer_is_default_external:{developer}")
        assets = [a for a in ppa.asset_ids if a in site.generators]
        off = [a for a in ppa.asset_ids if a not in site.generators]
        if off:
            notes.append(f"ppa_assets_not_on_site:{ppa.id}:" + ",".join(off))
        return developer, assets, True
    _refuse_a_ppa_over(commercial, site,
                       "a PPA not bought by the site already covers the site's generation; "
                       f"{name} would draft a second one on the same assets")
    assets = [g for g in site.generators if g not in skip]
    if assets:
        cid = _free_id(commercial, "ppa_draft")
        drafts.append({"type": "ppa", "id": cid, "kind": "as_consumed_btm", "price": None,
                       "tenor_years": 15, "seller": default_seller, "buyer": me,
                       "asset_ids": assets})
        notes.append(f"draft_needs:{cid}:price")
    return default_seller, assets, False


def _btm_ppa(commercial: CommercialConfig, site: _Site) -> TemplateResult:
    me = commercial.site_party
    notes: list[str] = []
    drafts: list[dict] = []
    developer, assets, found = _site_ppa(commercial, site, "btm_ppa", "developer", notes, drafts)
    if not found and not assets:
        raise TemplateRefused("template_needs_site_generation",
                              "btm_ppa needs a site-side generator to sell as consumed")
    dev_owned = [("Generator", a) for a in assets]
    kept = [name for _c, name in site.storage]
    if kept:
        # M5 deviation: no EaaS draft — the site keeps its storage; a developer
        # owning it needs an EaaS or lease contract (stated, not drafted).
        notes.append("site_keeps_assets_developer_needs_eaas_or_lease:" + ",".join(kept))
    return TemplateResult(config=ValueFlowConfig.model_validate({
        "participants": [_participant(me, me, "offtaker"),
                         _participant(developer, developer, "developer")],
        "asset_owners": _owned(dev_owned, developer) + _owned(site.assets, me, skip=dev_owned),
        "export_revenue_to": "asset_owner"}), draft_contracts=drafts, notes=notes)


def _landlord_tenant(commercial: CommercialConfig, site: _Site) -> TemplateResult:
    me = commercial.site_party
    notes: list[str] = ["connection_costs_on_tenant"]
    drafts: list[dict] = []
    lease = next((c for c in commercial.contracts if c.type == "lease"
                  and same_party(c.lessee, me) and not same_party(c.lessor, me)), None)
    landlord = lease.lessor if lease is not None else "landlord"
    candidates = [("Generator", g) for g in site.generators] + list(site.storage)
    if lease is not None:
        names = set(lease.asset_ids)
        leased = [(c, a) for c, a in site.assets if a in names]
        off = sorted(names - {a for _c, a in leased})
        if off:
            notes.append(f"lease_assets_not_on_site:{lease.id}:" + ",".join(off))
    else:
        leased = candidates
        if not leased:
            raise TemplateRefused("template_needs_site_assets",
                                  "landlord_tenant needs a site-side asset to lease")
        cid = _free_id(commercial, "lease_draft")
        drafts.append({"type": "lease", "id": cid, "lessor": landlord, "lessee": me,
                       "annual_payment": None, "tenor_years": 10,
                       "asset_ids": [name for _c, name in leased]})
        notes.append(f"draft_needs:{cid}:annual_payment")
    return TemplateResult(config=ValueFlowConfig.model_validate({
        "participants": [_participant(landlord, landlord, "landlord"),
                         _participant(me, me, "tenant")],
        "asset_owners": _owned(leased, landlord) + _owned(site.assets, me, skip=leased)}),
        draft_contracts=drafts, notes=notes)


def _dso_developer(commercial: CommercialConfig, site: _Site) -> TemplateResult:
    me = commercial.site_party
    notes: list[str] = []
    drafts: list[dict] = []
    drs = [c for c in commercial.contracts if c.type == "dr"]
    # Only a counterparty that IS a DSO (named "dso", or not one of the other
    # default externals) becomes the DSO participant (WP3.2 review #6).
    dso_dr = next((c for c in drs if c.counterparty and not same_party(c.counterparty, me)
                   and (same_party(c.counterparty, "dso")
                        or not any(same_party(c.counterparty, e) for e in _DEFAULT_EXTERNALS))),
                  None)
    dso = dso_dr.counterparty if dso_dr is not None else "dso"
    for c in drs:
        if c is dso_dr:
            continue
        notes.append(f"dr_without_counterparty:{c.id}" if not c.counterparty
                     else f"dr_counterparty_not_a_dso:{c.id}:{c.counterparty}")
    loads = list(dso_dr.load_ids) if dso_dr is not None else list(site.loads)
    if not drs:
        if not site.loads:
            raise TemplateRefused("template_needs_site_load",
                                  "dso_developer needs a site-side load for demand response")
        cid = _free_id(commercial, "dr_draft")
        drafts.append({"type": "dr", "id": cid, "availability_eur_per_mw_year": None,
                       "activation_eur_per_mwh": None, "contracted_mw": None,
                       "load_ids": loads, "counterparty": dso})
        notes.append(f"draft_needs:{cid}:availability_eur_per_mw_year,"
                     "activation_eur_per_mwh,contracted_mw")
    elif dso_dr is not None and dso_dr.contracted_mw is None:
        notes.append(f"dr_needs_contracted_mw:{dso_dr.id}")
    no_dsr = sorted({site.load_bus[ld] for ld in loads if ld in site.load_bus
                     and site.load_bus[ld] not in site.dsr_buses})
    if no_dsr:
        # DR activation settles on the DSR dispatch of the load's bus.
        notes.append("dsr_not_enabled:" + ",".join(no_dsr))
    return TemplateResult(config=ValueFlowConfig.model_validate({
        "participants": [_participant(me, me, "developer"), _participant(dso, dso, "dso")],
        "asset_owners": _owned(site.assets, me)}), draft_contracts=drafts, notes=notes)


def _energy_hub(commercial: CommercialConfig, site: _Site) -> TemplateResult:
    me = commercial.site_party
    if commercial.group_contract is None:
        raise TemplateRefused("template_needs_group_contract",
                              "energy_hub needs a group contract (group_members, group_cap_mw)")
    participants = [_participant(me, me, "site_owner")]
    members, owners = [], []
    claimed: set[tuple[str, str]] = set()
    taken = [me]
    for link in commercial.group_members:
        pid, i = f"member_{link}", 1
        while any(same_party(pid, t) for t in taken):
            i += 1
            pid = f"member_{link}_{i}"
        taken.append(pid)
        participants.append(_participant(pid, f"Member {link}", "hub_member"))
        members.append({"link": link, "participant": pid})
        mine = site.member_assets.get(link, [])
        owners += _owned(mine, pid)
        claimed |= set(mine)
    shared = [a for a in site.assets if a not in claimed]
    shown = [name for c, name in shared if not (c == "Link" and name in site.meter_links)]
    notes = ["assets_shared_by_members_owned_by_hub:" + ",".join(shown)] if shown else []
    return TemplateResult(config=ValueFlowConfig.model_validate({
        "participants": participants, "hub_members": members,
        "asset_owners": owners + _owned(shared, me),
        "allocation": {"basis": "energy"}}), notes=notes)


def _free_party(taken: list[str], base: str) -> str:
    pid, i = base, 1
    while any(same_party(pid, t) for t in taken):
        i += 1
        pid = f"{base}_{i}"
    return pid


def _named_parties(commercial: CommercialConfig) -> list[str]:
    """The site party and every party a saved contract names: a party a
    template adds takes an id none of them has."""
    return [commercial.site_party] + [
        p for c in commercial.contracts for _r, p in P._contract_parties(c) if p]


def _data_centre(commercial: CommercialConfig, site: _Site) -> TemplateResult:
    """K6-PARTIES-1: the operator (the site party) owns every site-side asset;
    the IT tenant pays it the whole import bill as pass-through power (a
    `bill` split; connection fees and export revenue stay with the operator)."""
    me = commercial.site_party
    tenant = _free_party(_named_parties(commercial), "it_tenant")
    notes = ["it_tenant_pays_bill_pass_through"]
    if not site.assets:
        notes.append("no_site_side_assets")
    return TemplateResult(config=ValueFlowConfig.model_validate({
        "participants": [_participant(me, me, "site_owner"),
                         _participant(tenant, "IT tenant", "tenant")],
        "asset_owners": _owned(site.assets, me),
        "splits": [{"stream": "bill", "shares": {tenant: 1.0}}]}), notes=notes)


def _c_and_i(commercial: CommercialConfig, site: _Site) -> TemplateResult:
    """K6-PARTIES-1: the occupier (the site party) buys behind the meter; an
    energy service company owns the site's generation on a behind-the-meter
    PPA and its batteries (StorageUnits) on an energy-as-a-service contract.
    A missing contract is an unpriced draft."""
    me = commercial.site_party
    notes: list[str] = []
    drafts: list[dict] = []
    if not site.generators and not any(c == "StorageUnit" for c, _a in site.storage):
        raise TemplateRefused("template_needs_site_generation_or_storage",
                              "c_and_i needs a site-side generator or battery for the ESCO")
    ppas = _btm_ppas(commercial)
    services = [c for c in commercial.contracts if c.type == "eaas"
                and same_party(c.customer, me) and not same_party(c.provider, me)]
    esco = ppas[0].seller if ppas else services[0].provider if services else \
        _free_party(_named_parties(commercial), "esco")
    by_name = {name: (c, name) for c, name in site.assets}
    owned: set[tuple[str, str]] = set()
    under_service: set[str] = set()
    for c in services:
        under_service |= set(c.asset_ids)
        if same_party(c.provider, esco):
            owned |= {by_name[a] for a in c.asset_ids if a in by_name}
        else:
            notes.append(f"eaas_of_another_party_site_keeps:{c.id}:{c.provider}")
    for c in commercial.contracts:
        if c.type == "lease" and same_party(c.lessee, me) and not same_party(c.lessor, esco):
            # A leased asset is the lessor's business, never drafted onto the ESCO.
            under_service |= set(c.asset_ids)
            notes.append(f"lease_of_another_party_site_keeps:{c.id}:{c.lessor}")
    esco, ppa_assets, found = _site_ppa(commercial, site, "c_and_i", esco, notes, drafts,
                                        skip=under_service)
    owned |= {("Generator", a) for a in ppa_assets}
    batteries = [a for c, a in site.storage if c == "StorageUnit" and a not in under_service]
    if batteries:
        cid = _free_id(commercial, "eaas_draft")
        drafts.append({"type": "eaas", "id": cid, "provider": esco, "customer": me,
                       "fee_eur_per_year": None, "tenor_years": 15, "asset_ids": batteries})
        notes.append(f"draft_needs:{cid}:fee_eur_per_year")
        owned |= {("StorageUnit", a) for a in batteries}
    stores = [a for c, a in site.storage if c == "Store" and a not in under_service]
    if stores:
        # An EaaS contract cannot name a Store (`lp_bindings._CONTRACT_ASSET_CLASSES`).
        notes.append("site_keeps_stores_eaas_cannot_name:" + ",".join(stores))
    esco_owned = [a for a in site.assets if a in owned]
    name = esco if found or services else "Energy service company"
    return TemplateResult(config=ValueFlowConfig.model_validate({
        "participants": [_participant(me, me, "offtaker"),
                         _participant(esco, name, "developer")],
        "asset_owners": _owned(esco_owned, esco) + _owned(site.assets, me, skip=esco_owned),
        "export_revenue_to": "asset_owner"}), draft_contracts=drafts, notes=notes)


def _sold_ppas(commercial: CommercialConfig) -> list:
    """The saved PPAs the site sells to another party."""
    me = commercial.site_party
    return [c for c in commercial.contracts if c.type == "ppa"
            and same_party(c.seller, me) and not same_party(c.buyer, me)]


def _ipp(commercial: CommercialConfig, site: _Site) -> TemplateResult:
    """K6-PARTIES-1: the producer (the site party) owns every site-side asset
    and sells its generation to a corporate offtaker on a PPA: the first saved
    PPA the site sells (taken as saved: a physical one the export price also
    pays is noted, as the preflight warns), else an unpriced pay-as-produced
    draft settled as financial against the site's export price series, so the
    draft pays no MWh twice; a site without that series is refused."""
    me = commercial.site_party
    notes: list[str] = []
    drafts: list[dict] = []
    if not site.generators:
        raise TemplateRefused(
            "template_needs_site_generation",
            "No generator sits on the site side of the grid connection, so the independent "
            "power producer template has nothing to sell to an offtaker. Add a site-side "
            "generator, then build again.")
    sold = _sold_ppas(commercial)
    _refuse_a_ppa_over(
        commercial, site,
        "Another party's PPA already covers the site's generation, so the independent power "
        "producer template cannot sell it to an offtaker. Remove that PPA, or make the site "
        "its seller, in Contracts & PPAs, then build again.", keep=sold)
    if sold:
        # The first in stored order (`commercial.contracts`).
        if len(sold) > 1:
            notes.append("several_sold_ppas_first_used:" + ",".join(c.id for c in sold))
        offtaker, name = sold[0].buyer, sold[0].buyer
        if any(same_party(offtaker, e) for e in _DEFAULT_EXTERNALS):
            notes.append(f"offtaker_is_default_external:{offtaker}")
        off = [a for a in sold[0].asset_ids if a not in site.generators]
        if off:
            notes.append(f"ppa_assets_not_on_site:{sold[0].id}:" + ",".join(off))
        # The preflight's `commercial.ppa_export_double_count` condition, said at
        # build time: a saved PPA settled physically on MWh the site also earns
        # the export price on (GK B (101), K6b review).
        items = commercial.import_tariff.items if commercial.import_tariff is not None else []
        earns_export = commercial.export_link is not None and (
            commercial.export_price_ref is not None
            or any(i.measured_on in ("export", "net") for i in items))
        for c in sold:
            if earns_export and c.kind in ("pay_as_produced", "sleeved") and not c.changes_dispatch \
                    and not is_financial_ppa(c) \
                    and any(a in site.generators for a in c.asset_ids):
                notes.append(f"sold_ppa_export_double_count:{c.id}")
    else:
        if commercial.export_price_ref is None:
            # A physical PPA sold off site would pay the producer again for MWh
            # that also earn the export tariff or save its bill (GK B, K6b #1).
            raise TemplateRefused(
                "template_needs_export_price",
                "The site has no export price, and the independent power producer template "
                "settles the offtaker's PPA against it. Set Export price in Commercial & "
                "parties, Markets & value streams, then build again.")
        offtaker, name = _free_party(_named_parties(commercial), "offtaker"), "Corporate offtaker"
        cid = _free_id(commercial, "ppa_draft")
        drafts.append({"type": "ppa", "id": cid, "kind": "pay_as_produced", "price": None,
                       "tenor_years": 10, "seller": me, "buyer": offtaker,
                       "asset_ids": list(site.generators), "settlement": "financial",
                       "reference_price": commercial.export_price_ref.model_dump(
                           mode="json", exclude_none=True)})
        notes.append(f"draft_needs:{cid}:price")
    return TemplateResult(config=ValueFlowConfig.model_validate({
        "participants": [_participant(me, me, "site_owner"),
                         _participant(offtaker, name, "offtaker")],
        "asset_owners": _owned(site.assets, me)}), draft_contracts=drafts, notes=notes)


_LEASE_CLASSES = ("Generator", "StorageUnit", "Store", "Link")


def _e_mobility(commercial: CommercialConfig, site: _Site) -> TemplateResult:
    """K6-PARTIES-1: the charge-point operator (the site party) owns every
    site-side asset (chargers, batteries); the site host provides the land and
    the grid connection, so it pays the connection fees (a `connection`
    split). K6C-LEASE-1: the host's revenue share is a lease from the host to
    the operator, a payment only (`contracts._lease`): the operator keeps the
    assets, their costs and their export. A saved lease to the site is that
    share; without one the lease is an unpriced draft naming the site's
    generators, storage and conversion Links (chargers), never a meter Link,
    the grid-connection Link or a fuel supply."""
    me = commercial.site_party
    notes = ["host_pays_connection"]
    drafts: list[dict] = []
    leases = [c for c in commercial.contracts if c.type == "lease"
              and same_party(c.lessee, me) and not same_party(c.lessor, me)]
    # A lease the site grants, or one between two other parties, over a site
    # asset leaves the operator's ownership of it unclear (GK B (101), K6c).
    _refuse_a_contract_over(
        commercial, "lease", [a for _c, a in site.assets], "template_conflicting_lease",
        "A saved lease covers a site asset without being one the site takes from another "
        "party, so the e-mobility template cannot give that asset to the charge-point "
        "operator. Remove that lease, or make the site its lessee and another party its "
        "lessor, in Contracts & PPAs, then build again.", keep=leases)
    if leases:
        # The first in stored order (`commercial.contracts`).
        if len(leases) > 1:
            notes.append("several_host_leases_first_used:" + ",".join(c.id for c in leases))
        lease = leases[0]
        host, name = lease.lessor, lease.lessor
        if any(same_party(host, e) for e in _DEFAULT_EXTERNALS):
            notes.append(f"host_is_default_external:{host}")
        on_site = {a for _c, a in site.assets}
        off = [a for a in lease.asset_ids if a not in on_site]
        if off:
            notes.append(f"lease_assets_not_on_site:{lease.id}:" + ",".join(off))
    else:
        leased = [a for c, a in site.assets if c in _LEASE_CLASSES
                  and a not in site.meter_links and a not in site.connection_links
                  and (c != "Generator" or a in site.generators)]
        if not leased:
            raise TemplateRefused(
                "template_needs_site_assets",
                "No charger, generator or battery sits on the site side of the grid "
                "connection, so the e-mobility template has nothing for the site host's lease "
                "to name. Add one on the site side, then build again.")
        host, name = _free_party(_named_parties(commercial), "host"), "Site host"
        cid = _free_id(commercial, "host_lease_draft")
        drafts.append({"type": "lease", "id": cid, "lessor": host, "lessee": me,
                       "annual_payment": None, "tenor_years": 10, "asset_ids": leased})
        notes.append(f"draft_needs:{cid}:annual_payment")
    return TemplateResult(config=ValueFlowConfig.model_validate({
        "participants": [_participant(me, me, "site_owner"),
                         _participant(host, name, "landlord")],
        "asset_owners": _owned(site.assets, me),
        "splits": [{"stream": "connection", "shares": {host: 1.0}}]}),
        draft_contracts=drafts, notes=notes)


TEMPLATES: dict[str, Template] = {t.name: t for t in (
    Template("single_owner", "4", _single_owner),
    Template("btm_ppa", "5", _btm_ppa),
    Template("landlord_tenant", "4", _landlord_tenant),
    Template("dso_developer", "4", _dso_developer),
    Template("energy_hub", "4", _energy_hub),
    Template("data_centre", "1", _data_centre),
    Template("c_and_i", "1", _c_and_i),
    Template("ipp", "1", _ipp),
    Template("e_mobility", "1", _e_mobility),
)}


def _with_parties(cfg: ValueFlowConfig, commercial: CommercialConfig,
                  drafts: list[dict], ledger_parties=()) -> ValueFlowConfig:
    """Every party the contracts (and drafts) name that is not a participant
    becomes an external; no participant stays an external (review #1).
    `ledger_parties`: parties the ledger pays without a contract (a product
    shortfall's `participants.SHORTFALL_PAYEE`)."""
    ids = [p.id for p in cfg.participants]
    externals = [e for e in cfg.externals if not any(same_party(e, i) for i in ids)]
    named = [p for c in commercial.contracts for _r, p in P._contract_parties(c) if p]
    named += list(ledger_parties)
    for d in drafts:
        named += [d.get(k) for k in _PARTY_KEYS if d.get(k)]
    for party in named:
        if not any(same_party(party, i) for i in ids) and \
                not any(same_party(party, e) for e in externals):
            externals.append(party)
    return cfg.model_copy(update={"externals": externals})


def build(name: str, n, commercial: CommercialConfig, *, dsr_buses=()) -> TemplateResult:
    """Build template `name` for network `n` and `commercial` (nothing saved).
    `dsr_buses`: the solver config's DSR buses (DR activation settles on them)."""
    tpl = TEMPLATES.get(name)
    if tpl is None:
        raise TemplateRefused("template_unknown",
                              f"unknown template {name!r}; one of {sorted(TEMPLATES)}")
    result = tpl.builder(commercial, _site(n, commercial, dsr_buses))
    shortfall = any(r == "shortfall" for r in product_roles(n).values()) or bool(bus_values(n))
    cfg = _with_parties(result.config, commercial, result.draft_contracts,
                        (P.SHORTFALL_PAYEE,) if shortfall else ())
    cfg = cfg.model_copy(update={"template": name, "template_version": f"{name}@{tpl.version}",
                                 "built_inputs_digest": inputs_digest(
                                     n, commercial, result.draft_contracts)})
    result.config = cfg.model_copy(update={"built_digest": config_digest(cfg)})
    return result


def template_status(vf: ValueFlowConfig, n, commercial: CommercialConfig) -> list[str]:
    """Disclosures about a template-built config (see the module notes). Read
    once the drafts are saved: an unsaved draft counts as a changed input."""
    if vf.template == "custom" or not vf.template_version:
        return []
    out = []
    if vf.built_digest and config_digest(vf) != vf.built_digest:
        out.append("template_edited")
    if vf.built_inputs_digest and inputs_digest(n, commercial) != vf.built_inputs_digest:
        out.append("template_stale")
    name, _, version = vf.template_version.partition("@")
    tpl = TEMPLATES.get(name)
    if tpl is not None and version != tpl.version:
        out.append("template_outdated")
    return out
