"""
Binding a submitted commercial config to the live network (Edge Investment
Case WP1.3 / WP1.4; moved out of `routers/simulation._bind_commercial` in P2
WP2.4b-0, P1 condition 4, so the Library work reuses it).

`bind_commercial` checks the config against the network, resolves its Library
series (export price, connection envelope) through an INJECTED resolver (the
route owns the database and the org rules), and keeps the project's FCA stress
entry in step. Every refusal happens BEFORE any write: the series are resolved
and aligned and the stress registry is planned and validated first; only then
are the network columns written (under `lock`) and the registry saved.
Refusals are `BindingRefusal(status, code, message)`; the route maps them to
HTTP. `commercial=None` (clearing) only removes the FCA entry this layer owns.

Pure service: imports neither routers nor `solver_service`.
"""
from __future__ import annotations

import pathlib
from contextlib import nullcontext
from typing import Callable, Mapping

import pandas as pd

from services.adequacy.stress import StressValidationError
from services.commercial import connection as conn
from services.commercial import lp_bindings
from services.commercial import placeholders


class BindingRefusal(Exception):
    """A refusal with the route's status and `{code, message}` detail."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


CAPACITY_FEE_SHAPE_CODE = "connection_capacity_fee_unsupported"
TARIFF_REF_CONFLICT_ON_LOAD = "import_tariff_ref_conflict_on_load"


def tariff_ref_load_issue(commercial) -> dict | None:
    """The project-LOAD re-check of a Library tariff ref (IC P4 WP4.6b, P3
    hygiene): the frontend's `replacesInline` trusts `PUT /solver_config` to
    have resolved the ref into an inline copy with the ref's hash, but a
    project or bundle on disk is a second writer. `None` when there is no ref,
    no inline copy, or the copy hashes to the ref; otherwise an issue in the
    `bundle_pins` shape (`code` = `import_tariff_ref_conflict_on_load`).
    Flagged, never repaired: the solve's own check still refuses the copy."""
    from models.commercial import CommercialConfig
    from services.commercial import hashing as _H

    if not isinstance(commercial, dict):
        return None
    ref, inline = commercial.get("import_tariff_ref"), commercial.get("import_tariff")
    if not isinstance(ref, dict) or inline is None:
        return None
    base = {"code": TARIFF_REF_CONFLICT_ON_LOAD, "kind": ref.get("kind"), "id": ref.get("id"),
            "version": ref.get("version"), "hash": ref.get("hash")}
    try:
        cfg = CommercialConfig.model_validate(commercial)
    except ValueError:
        # The issue goes back in the open and import responses: a fixed message
        # per class, never the validator's text (the `bundle_pins._unreadable` rule).
        return {**base, "reason": "inline_unreadable",
                "message": f"the stored commercial config does not validate, so its inline "
                           f"tariff cannot be checked against Library tariff {ref.get('id')!r}; "
                           "re-save the commercial config to see which field"}
    if _H.library_item_digest(cfg.import_tariff) == cfg.import_tariff_ref.hash:
        return None
    return {**base, "reason": "inline_differs_from_ref",
            "message": f"the saved import_tariff is not Library tariff {ref.get('id')!r} "
                       f"v{ref.get('version')} (its content does not hash to the ref); re-apply "
                       "the Library tariff, or drop import_tariff_ref to keep the edited copy"}


CURRENCY_MISMATCH = "currency_mismatch"


def project_currency(finance) -> str | None:
    """The currency the project's finance inputs (the stored `SolverConfig.finance`
    mapping) STATE, or None: an unset currency is never filled from `FinanceInputs`'
    default (the `profile_gen.apply._project_money` rule)."""
    cur = finance.get("currency") if isinstance(finance, Mapping) else None
    return str(cur).strip().upper() or None if cur else None


def resolved_tariff_currency(tariff) -> tuple[str | None, str | None]:
    """The currency `tariff` is priced in and where it came from: ``(currency, "stated")``,
    else ``(stamped currency, "stamp")`` for a `generic` pack copy that states none
    (issue 03), else ``(None, None)``. A stated currency wins; a broken pack raises."""
    have = getattr(tariff, "currency", None)
    if have:
        return have, "stated"
    if getattr(tariff, "pack_hash", None):
        from services.library.defaults_pack.loader import stamped_tariff_currency

        stamped = (stamped_tariff_currency(tariff) or "").strip().upper()
        if stamped:
            return stamped, "stamp"
    return None, None


def tariff_payload_read(payload):
    """A stored tariff payload as an API read shows it (gridspine-library-eu 05): the
    stated or implied currency (`models.commercial.tariff_payload_resolved`), else the
    currency a `generic` pack copy's `pack_hash` stamp names, with
    `currency_source: "stamp"`, the one the currency gate reads. A new dict: nothing
    is written onto the tariff, and a write drops the echo (GK A G5-1). A pack that
    cannot be read shows no currency and `currency_source: "pack_unreadable"`, never a
    500 (G5-2); any other error propagates, and a bind or run still refuses (GLE3-1)."""
    from models.commercial import Tariff, tariff_payload_resolved
    from services.library.defaults_pack.loader import DefaultsPackError

    out = tariff_payload_resolved(payload)
    if not isinstance(out, dict) or out.get("currency") is not None:
        return out
    try:
        tariff = Tariff.model_validate(out)
    except ValueError:
        return out
    try:
        cur, source = resolved_tariff_currency(tariff)
    except DefaultsPackError:
        return {**out, "currency_source": "pack_unreadable"}
    return {**out, "currency": cur, "currency_source": source} if source == "stamp" else out


def tariff_currency_mismatch(tariff, currency: str | None) -> str | None:
    """Why `tariff` cannot price a project in `currency` (the #499 `currency_mismatch`
    rule, gridspine-library-eu 01), or None: both known and equal, or either unknown.
    Nothing is converted."""
    have, source = resolved_tariff_currency(tariff)
    how = (" (from its defaults-pack stamp; state the tariff's currency if you rewrote "
           "its rates)") if source == "stamp" else ""
    if not currency or not have or have == currency:
        return None
    return (f"Tariff \u201c{getattr(tariff, 'id', '')}\u201d is priced in {have}{how}; the project's finance "
            f"inputs are in {currency}. Nothing is converted: use a {currency} tariff, or "
            "change the project's currency.")


def series_currency(meta: Mapping | None) -> str | None:
    """The currency a Library price series is stored in, read from its meta `unit`
    (`"EUR/MW/h"` → EUR). A series with no unit is the stored EUR default (the
    export-series and template rule); a unit that names no currency gives None."""
    unit = (meta or {}).get("unit") if isinstance(meta, Mapping) else None
    if not unit:
        return "EUR"
    head = str(unit).strip().split("/", 1)[0].strip()
    return head.upper() if len(head) == 3 and head.isalpha() else None


def reserve_price_currency_mismatch(product, have: str | None, currency: str | None) -> str | None:
    """Why reserve product `product`'s price series, stored in `have`, cannot price a
    project in `currency` (GK B L2, the GS-01 rule), or None. Nothing is converted."""
    if not currency or have == currency:
        return None
    what = f"is priced in {have}" if have else "states no currency in its unit"
    return (f"Reserve product \u201c{product.id}\u201d: its price series "
            f"\u201c{product.capacity_price.id}\u201d {what}; the project's finance inputs are "
            f"in {currency}. Nothing is converted: use a {currency} series, or change the "
            "project's currency.")


def resolve_tariff_ref(commercial, resolve_item: Callable[[object], dict] | None):
    """`commercial` with its `import_tariff_ref` resolved into the inline
    `import_tariff` (P2 WP2.4a); unchanged without a ref."""
    from models.commercial import CommercialConfig

    ref = commercial.import_tariff_ref
    if ref is None:
        return commercial
    if ref.kind != "tariff":
        raise BindingRefusal(422, lp_bindings.CommercialBindingError.code,
                             f"import_tariff_ref names a Library {ref.kind}, not a tariff")
    if commercial.import_tariff is not None:
        from services.commercial import hashing as _H

        if _H.library_item_digest(commercial.import_tariff) != ref.hash:
            # An edited inline copy would be silently replaced by the Library
            # tariff (WP2.4a review #1): say so, never drop the edit.
            raise BindingRefusal(
                409, "import_tariff_ref_conflict",
                f"the submitted import_tariff differs from Library tariff {ref.id!r} "
                f"v{ref.version}; drop import_tariff_ref to keep the edited tariff, or drop "
                "import_tariff to use the Library version")
    if resolve_item is None:
        raise BindingRefusal(409, "library_org_unknown",
                             "a Library tariff ref needs the project's organization")
    payload = resolve_item(ref)
    try:
        return CommercialConfig.model_validate(
            {**commercial.model_dump(mode="json"), "import_tariff": payload})
    except ValueError as exc:
        raise BindingRefusal(422, lp_bindings.CommercialBindingError.code,
                             f"Library tariff {ref.id!r} v{ref.version} does not bind: {exc}") \
            from exc


def bind_commercial(n, commercial, *, project_dir: pathlib.Path | None,
                    resolve_ref: Callable[[object], pd.Series], lock=None,
                    resolve_item: Callable[[object], dict] | None = None,
                    solver_cfg=None, currency: str | None = None,
                    series_meta: Callable[[object], dict] | None = None,
                    series_semantics: Callable[[object], object] | None = None) -> dict | None:
    """Returns the plain dict stored on `SolverConfig.commercial` (None when
    clearing). `commercial` is a parsed `CommercialConfig` or None. A Library
    tariff ref is resolved first (`resolve_item`), so everything after checks
    the tariff the solve will use. `currency`: the project's stated currency; a
    Library tariff ref in another is refused (409 `currency_mismatch`). `solver_cfg` (the config the solve will
    use) ranks an FCA's curtailment hours on the LP's scaled load (E2E 1b).
    `series_meta`: a Library series ref's meta; each reserve product's price series
    must be in `currency` (409 `currency_mismatch`, DC grid readiness 06 L2). A
    stated currency with no `series_meta` to read is refused rather than unchecked.
    `series_semantics`: a series ref's verified semantic manifest (LG-03). A price
    ref that names semantics is checked by its manifest alone (currency, product
    `reserve_capacity`, completeness); with no reader it is refused (409
    `semantics_unverified`). A ref without semantics keeps the unit reading."""

    def plan_registry(entry):
        try:
            return conn.plan_fca_registry(project_dir, entry)
        except conn.StressRegistryUnreadable as exc:
            raise BindingRefusal(409, exc.code, str(exc)) from exc
        except StressValidationError as exc:
            raise BindingRefusal(422, "stress_registry_invalid", str(exc)) from exc

    if commercial is None:
        from services.commercial import settlement_inputs as SI

        with (lock if lock is not None else nullcontext()):
            # A cleared config names no reference series (review 0b #4).
            SI.write_reference_series(n, {}, frame=SI.REF_PRICE_ATTR, keep=set())
            SI.write_reference_series(n, {}, frame=SI.CFE_ATTR, keep=set())
            _write_reserve_prices(n, {}, {})
        if project_dir is not None:
            try:
                conn.register_fca_entry(project_dir, None)
            except (conn.StressRegistryUnreadable, StressValidationError):
                pass  # clearing never fails on an unreadable registry; nothing written
        return None

    commercial = resolve_tariff_ref(commercial, resolve_item)
    unfilled = placeholders.first_problem(commercial.contracts)
    if unfilled:
        # A Library contract template still naming no party or asset (SCU06 S2a).
        raise BindingRefusal(422, placeholders.CODE, unfilled)
    if commercial.import_tariff_ref is not None:
        clash = tariff_currency_mismatch(commercial.import_tariff, currency)
        if clash:
            raise BindingRefusal(409, CURRENCY_MISMATCH, clash)
    reserve_currency = _reserve_currencies(commercial, currency, series_meta, series_semantics)
    try:
        lp_bindings.validate_for_network(n, commercial, refuse_settlement_contracts=True)
    except lp_bindings.CommercialBindingError as exc:
        raise BindingRefusal(422, exc.code, str(exc)) from exc
    fee = commercial.connection.capacity_fee if commercial.connection is not None else None
    if fee is not None:
        # The fee's shape (unit, one un-windowed period) is refused at SAVE, not
        # first at the solve's `connection._validate` (IC P4 WP4.6b, P3 hygiene).
        try:
            conn.fee_eur_per_mw_year(fee)
        except lp_bindings.CommercialBindingError as exc:
            raise BindingRefusal(422, CAPACITY_FEE_SHAPE_CODE, str(exc)) from exc

    def aligned(ref, code):
        try:
            values = lp_bindings.align_to_snapshots(resolve_ref(ref), n.snapshots,
                                                    commercial.timezone)
        except lp_bindings.CommercialBindingError as exc:
            raise BindingRefusal(422, exc.code, str(exc)) from exc
        if values.isna().any():
            raise BindingRefusal(422, code,
                                 f"Library series {ref.id!r} v{ref.version} does not cover "
                                 f"{int(values.isna().sum())} snapshot(s); nothing was written")
        return values

    # 1. Resolve + check everything (no writes yet).
    price = (aligned(commercial.export_price_ref, "export_price_coverage")
             if commercial.export_price_ref is not None else None)
    import_price = (aligned(commercial.import_price_ref, "import_price_coverage")
                    if commercial.import_price_ref is not None else None)
    agreement = commercial.connection
    envelope = (aligned(agreement.envelope, "envelope_coverage")
                if agreement is not None and agreement.envelope is not None else None)
    fca = agreement is not None and agreement.kind == "fca" \
        and agreement.curtailment_hours_per_year is not None
    # Contract reference prices and the grid CFE share (P2 WP2.2-0): fully
    # covered only — an uncovered series is refused like the export price.
    from services.commercial import settlement_inputs as SI

    ref_prices = {SI.contract_column(c.id): (aligned(c.reference_price,
                                                     "reference_price_coverage"),
                                             c.reference_price)
                  for c in commercial.contracts
                  if getattr(c, "reference_price", None) is not None}
    from models import reserve_products as RP

    # Reserve capacity prices (DC grid readiness 06, GK B L3): fully covered only.
    reserve_prices = {RP.price_column(p.id): (aligned(p.capacity_price, "reserve_price_coverage"),
                                              p.capacity_price)
                      for p in commercial.reserve_products
                      # No price (a pack template's empty ref, SCU06 K8a): nothing is
                      # bound, so the solve refuses it and settlement is None, never 0.
                      if p.capacity_price is not None}
    cfe = ({SI.CFE_COLUMN: (aligned(commercial.grid_cfe_share_ref, "grid_cfe_share_coverage"),
                            commercial.grid_cfe_share_ref)}
           if commercial.grid_cfe_share_ref is not None else {})
    planned = None
    if fca:
        if project_dir is None:
            raise BindingRefusal(409, "fca_needs_saved_project",
                                 "save the project first: an FCA agreement registers its "
                                 "curtailment hours as a stress scenario in the project")
        try:
            entry = conn.fca_stress_entry(
                n, agreement, poc_link=commercial.poc_link, timezone=commercial.timezone,
                envelope_mw=None if envelope is None else envelope.to_numpy(dtype=float),
                solver_cfg=solver_cfg)
        except lp_bindings.CommercialBindingError as exc:
            raise BindingRefusal(422, exc.code, str(exc)) from exc
        planned = plan_registry(entry)
    elif project_dir is not None:
        try:
            planned = conn.plan_fca_registry(project_dir, None)  # drop a stale FCA entry
        except (conn.StressRegistryUnreadable, StressValidationError):
            planned = None  # nothing of ours to drop from an unreadable registry

    # 2. Write.
    with (lock if lock is not None else nullcontext()):
        if price is not None:
            lp_bindings.write_export_price(n, commercial.export_link, price, None)
        if import_price is not None:
            lp_bindings.write_import_price(n, lp_bindings.import_links(commercial),
                                           import_price, None)
        if envelope is not None:
            conn.write_envelope(n, commercial.poc_link, envelope, None)
        # The frames hold exactly the config's references: a contract that
        # left the config loses its column.
        SI.write_reference_series(n, ref_prices, frame=SI.REF_PRICE_ATTR,
                                  keep=set(ref_prices))
        SI.write_reference_series(n, cfe, frame=SI.CFE_ATTR, keep=set(cfe))
        _write_reserve_prices(n, reserve_prices, reserve_currency)
    if planned is not None:
        from services.adequacy import stress

        stress.save_scenarios(project_dir, planned)
    return commercial.model_dump(mode="json")


def _reserve_currencies(commercial, currency: str | None,
                        series_meta: Callable[[object], dict] | None,
                        series_semantics: Callable[[object], object] | None = None,
                        ) -> dict[str, str | None]:
    """Each reserve product's price currency; refuses one the project's stated
    `currency` does not match (409 `currency_mismatch`), before any write. A price
    ref bound to a semantic manifest (LG-03) is judged by that manifest only."""
    from services.library import series_semantics as SS

    out: dict[str, str | None] = {}
    for p in commercial.reserve_products:
        if p.capacity_price is None:
            continue  # no price, nothing to check (refused at solve)
        if p.capacity_price.semantics is not None:
            if series_semantics is None:
                raise BindingRefusal(409, "semantics_unverified", (
                    f"Reserve product \u201c{p.id}\u201d: its price series "
                    f"\u201c{p.capacity_price.id}\u201d names a semantic record that "
                    "cannot be read here, so its currency cannot be confirmed"))
            manifest = series_semantics(p.capacity_price)
            refusal = SS.monetary_refusal(manifest, currency=currency,
                                          product="reserve_capacity")
            if refusal:
                raise BindingRefusal(409, refusal[0],
                                     f"Reserve product \u201c{p.id}\u201d: {refusal[1]}")
            out[p.id] = manifest.currency
            continue
        if series_meta is None:
            if currency:
                raise BindingRefusal(409, CURRENCY_MISMATCH, (
                    f"Reserve product \u201c{p.id}\u201d: its price series' currency cannot be "
                    f"read here, so it cannot be checked against the project's {currency}"))
            out[p.id] = None
            continue
        # "" = the unit names no currency; None (above) = not read here.
        have = series_currency(series_meta(p.capacity_price)) or ""
        clash = reserve_price_currency_mismatch(p, have, currency)
        if clash:
            raise BindingRefusal(409, CURRENCY_MISMATCH, clash)
        out[p.id] = have
    return out


def _write_reserve_prices(n, prices: dict, currencies: dict[str, str | None]) -> None:
    """The reserve price frame holds exactly the config's products, and the network
    records each price's currency for the preflight (`commercial.currency_mismatch`):
    an ISO code, "" for a unit naming none, None when it was not read."""
    from services.commercial import settlement_inputs as SI
    from models import reserve_products as RP

    SI.write_reference_series(n, prices, frame=RP.PRICE_FRAME, keep=set(prices))
    meta = getattr(n, "meta", None)
    if prices:
        n.meta[RP.CURRENCY_META] = {k: v for k, v in sorted(currencies.items())}
    elif isinstance(meta, dict):
        meta.pop(RP.CURRENCY_META, None)


# ── Binding on a project context (IC U1 follow-up, GS Q15) ─────────────────

SOLVER_IN_FLIGHT_MESSAGE = ("a solve is running on this project; change the commercial "
                            "config after it finishes")


def _solve_running(ctx) -> bool:
    """A live solve worker on `ctx` (the router's `_solver_in_flight_ctx`,
    restated here so a service needs no router import)."""
    with ctx.solver_state_lock:
        t = ctx.solver_state.get("thread")
    return t is not None and t.is_alive()


def context_resolvers(ctx, user=None) -> tuple[Callable[[object], pd.Series],
                                               Callable[[object], dict]]:
    """(series resolver, item resolver) for the Library refs of `ctx`'s config.

    WHICH ORG. A ref resolves in the PROJECT's org, `ctx.org_id` (stamped on
    every loaded context by `project_registry.bind_context`); `user`'s org only
    when the context has none (an unsaved network). A fork (a study-owned
    project) inherits `org_id` from its base project
    (`project_registry.create_scenario`),
    so a study's fork resolves, and mints, its series in its base project's
    org. In local mode that is always `local_mode.LOCAL_ORG_ID`: the desktop
    build seeds one org, and every project row takes the local user's org.
    No org at all is `library_org_unknown` (409), raised only when a ref is
    actually resolved, so a config with no refs binds on an unsaved network."""
    from services.library import items as library_items
    from services.library import series_store

    # The project's own copies first (project-io 03), then the org's Library.
    copies = (
        pathlib.Path(ctx.storage_dir) if getattr(ctx, "storage_dir", None) else None
    )
    # Looked up at call time, so a patched store is the one used.
    return (
        _in_org(
            ctx,
            user,
            lambda db, org, ref: series_store.resolve(db, org, ref, project_dir=copies),
        ),
        _in_org(
            ctx,
            user,
            lambda db, org, ref: library_items.resolve(
                db, org, ref, project_dir=copies
            ),
        ),
    )


def context_series_meta(ctx, user=None) -> Callable[[object], dict]:
    """A Library series ref's meta (its `unit` names the currency), in `ctx`'s org
    as `context_resolvers` resolves it."""
    from services.library import series_store

    return _in_org(ctx, user, lambda db, org, ref: series_store.series_meta(db, org, ref))


def context_series_semantics(ctx, user=None) -> Callable[[object], object]:
    """A series ref's verified semantic manifest (LG-03) in `ctx`'s org, the
    project's own copy first; a refusal is a 409 with its own code."""
    from services.library import series_semantics

    copies = (
        pathlib.Path(ctx.storage_dir) if getattr(ctx, "storage_dir", None) else None
    )

    def read(db, org, ref):
        try:
            return series_semantics.resolve(db, org, ref, project_dir=copies)
        except series_semantics.SemanticsRefused as exc:
            raise BindingRefusal(409, exc.code, exc.message) from exc

    return _in_org(ctx, user, read)


def _in_org(ctx, user, read) -> Callable[[object], object]:
    """`read(db, org, ref)` in the project's org (see `context_resolvers`)."""
    from uuid import UUID

    from services.library import series_store

    def resolve(ref):
        from db.models import User
        from db.session import SessionLocal
        from services import library_acl

        # The context carries the org id as a string (`org:uuid` registry key).
        org = UUID(str(ctx.org_id)) if ctx.org_id else None
        with SessionLocal() as db:
            if org is None and isinstance(user, User):
                org = library_acl.org_of(db, user)
            if org is None:
                raise BindingRefusal(
                    409, "library_org_unknown",
                    "save the project first: a Library ref resolves in the project's "
                    "organization")
            try:
                return read(db, org, ref)
            except (series_store.LibraryRefNotFound, series_store.LibraryRefStale) as exc:
                raise BindingRefusal(409, "library_ref_stale", str(exc)) from exc
    return resolve


def bind_commercial_on_context(ctx, commercial, *, user=None,
                               in_flight: Callable[[object], bool] | None = None,
                               solver_cfg=None, currency: str | None = None) -> dict | None:
    """`bind_commercial` on ANY project context: the active one (the
    solver-config route) or a context off the foreground (a study-owned fork,
    GS U2 `compile.bind_on_fork`). It supplies what the route used to:

      * the in-flight guard: a solve running on `ctx` refuses
        (`BindingRefusal(409, "solver_in_flight")`); `in_flight` replaces the
        check (the route passes its own `_solver_in_flight_ctx`);
      * `project_dir` from `ctx.storage_dir` (None for an unsaved context: an
        FCA agreement is then `fca_needs_saved_project`);
      * the Library resolvers in `ctx`'s org (`context_resolvers`);
      * `ctx.network`, written under `ctx.mutation_lock`.

    Nothing here touches the active context, so a fork's bind never writes a
    column into the foreground network. Returns the plain dict to store on
    `SolverConfig.commercial` (None when `commercial` is None, clearing);
    storing it is the caller's job. `solver_cfg`, `currency`: see `bind_commercial`."""
    check = in_flight if in_flight is not None else _solve_running
    if check(ctx):
        raise BindingRefusal(409, "solver_in_flight", SOLVER_IN_FLIGHT_MESSAGE)
    project_dir = pathlib.Path(ctx.storage_dir) if ctx.storage_dir else None
    resolve, resolve_item = context_resolvers(ctx, user)
    return bind_commercial(ctx.network, commercial, project_dir=project_dir,
                           resolve_ref=resolve, lock=ctx.mutation_lock,
                           resolve_item=resolve_item, solver_cfg=solver_cfg,
                           currency=currency, series_meta=context_series_meta(ctx, user),
                           series_semantics=context_series_semantics(ctx, user))


# ── The commercial root: the site connection (IC U1 follow-up, item b) ─────

SITE_CONNECTION_KEYS = ("poc_link", "export_link", "timezone")


def _grid_like(n, bus: str) -> bool:
    """A bus that looks like the grid side of a meter: named or carried
    `grid`, or the bus of a Generator tagged `eh_role=grid_supply`. A hint
    for the direction check and the candidates, never a refusal on its own."""
    if "grid" in str(bus).casefold():
        return True
    carrier = n.buses["carrier"].get(bus, "") if "carrier" in n.buses.columns else ""
    if "grid" in str(carrier).casefold():
        return True
    g = n.generators
    if "eh_role" in g.columns and len(g):
        supply = g[g["eh_role"].astype(str) == "grid_supply"]
        return bool((supply["bus"].astype(str) == str(bus)).any())
    return False


def _two_way(n, name: str) -> bool:
    if float(n.links.at[name, "p_min_pu"]) < 0:
        return True
    dyn = n.links_t.p_min_pu
    return name in dyn.columns and bool((dyn[name] < 0).any())


def _role(n, name: str) -> str:
    """The Link's `eh_role` tag, "" when untagged (absent, NaN or blank)."""
    if "eh_role" not in n.links.columns:
        return ""
    raw = n.links.at[name, "eh_role"]
    if raw is None or (isinstance(raw, float) and raw != raw):
        return ""
    tag = str(raw).strip()
    return "" if tag.casefold() in ("", "nan", "none") else tag


def site_connection_candidates(n) -> dict[str, list[str]]:
    """One-way Links that could be the meter, most likely first:
    `poc_link` from a grid-like bus (or tagged `eh_role=grid_import`) into a
    bus that is not, `export_link` the other way (or tagged `grid_export`).
    A Link tagged for the other side is never listed; two-way Links never
    are (the binding refuses them). Mirrored in the frontend's
    `pages/results/siteConnection.ts`."""
    one_way = [str(l) for l in n.links.index if not _two_way(n, l)]

    def score(link: str, into_site: bool) -> int:
        b0, b1 = str(n.links.at[link, "bus0"]), str(n.links.at[link, "bus1"])
        src, dst = (b0, b1) if into_site else (b1, b0)
        tag, other = (("grid_import", "grid_export") if into_site
                      else ("grid_export", "grid_import"))
        role = _role(n, link)
        if role == other:
            return 0    # a tag beats the name: never offered for the other side
        return (4 if role == tag else 0) + \
            (2 if _grid_like(n, src) and not _grid_like(n, dst) else 0)

    def ranked(into_site: bool) -> list[str]:
        scored = [(score(l, into_site), l) for l in one_way]
        return [l for s, l in sorted(scored, key=lambda t: (-t[0], t[1])) if s > 0]

    return {"poc_link": ranked(True), "export_link": ranked(False)}


def check_site_connection(n, poc_link: str, export_link: str | None, *,
                          direction_only: bool = False, check_poc: bool = True,
                          check_export: bool = True,
                          group_members: list[str] | None = None) -> None:
    """Refuse a meter this network cannot be: `BindingRefusal(422, code, …)`.

      * `site_connection_link_missing`: a name that is not a Link (the
        message lists the likely candidates);
      * `site_connection_invalid`: a two-way Link (the binding refuses reverse
        flow), or one Link named as both;
      * `site_connection_wrong_direction`: the PoC tagged `grid_export` or
        flowing from a site bus into a grid-like one; an export Link whose
        `bus0` is not on the site side of the PoC (it starts on the grid side)
        or whose `bus1` is (it never reaches the grid).

    The site side is what `lp_bindings._meter_sides` reaches from the PoC's
    `bus1` (a group contract's: every member's, `group_members`) without
    crossing the meter. An explicit `eh_role` tag beats the
    name heuristic: a Link tagged `grid_import` is a PoC whatever its buses
    are called (a site bus named `microgrid_ac`); the name check runs only on
    an untagged Link, and a refusal caused by a tag says so.

    `direction_only` (the solver-config route): a missing or two-way Link is
    left to the binding, which refuses it with its own code
    (`commercial_binding_invalid`); only the direction and the one-Link-as-both
    checks run. `check_poc` / `check_export` False skip that side's own
    checks (the route re-checks only the Link that changed, so a config saved
    before the route check is not refused for a Link the user did not touch);
    the pair checks always run: one Link as both, and the export Link on the
    site side of the PoC (a new PoC moves the site side). Pure: no write."""
    from models.commercial import CommercialConfig

    def missing(name, what):
        cand = site_connection_candidates(n)[what]
        hint = f"; likely: {cand[:5]}" if cand else ""
        raise BindingRefusal(422, "site_connection_link_missing",
                             f"{what} {name!r} is not a Link in this network{hint}")

    if export_link is not None and export_link == poc_link:
        raise BindingRefusal(422, "site_connection_invalid",
                             f"{poc_link!r} cannot be both the import (poc_link) and the "
                             "export Link: model export with a second, one-way Link")
    if poc_link not in n.links.index:
        if direction_only:
            return
        missing(poc_link, "poc_link")
    if export_link is not None and export_link not in n.links.index:
        if direction_only:
            export_link = None
        else:
            missing(export_link, "export_link")
    sides = [(poc_link, "poc_link")] if check_poc else []
    if check_export:
        sides.append((export_link, "export_link"))
    for name, what in sides:
        if name is not None and _two_way(n, name):
            if direction_only:
                return
            raise BindingRefusal(422, "site_connection_invalid",
                                 f"{what} {name!r} allows reverse flow (p_min_pu < 0); the "
                                 "meter Links must be one-way (model export with a separate "
                                 "export_link)")
    b0, b1 = str(n.links.at[poc_link, "bus0"]), str(n.links.at[poc_link, "bus1"])
    role = _role(n, poc_link) if check_poc else ""
    if role == "grid_export":
        raise BindingRefusal(422, "site_connection_wrong_direction",
                             f"poc_link {poc_link!r} is tagged eh_role=grid_export: it is "
                             "tagged as the export Link, not the point of connection; name "
                             "the import Link (or retag it)")
    if check_poc and not role and _grid_like(n, b1) and not _grid_like(n, b0):
        raise BindingRefusal(422, "site_connection_wrong_direction",
                             f"poc_link {poc_link!r} runs {b0} → {b1}, into the grid: the "
                             "point of connection imports from the grid side (bus0) to the "
                             "site (bus1); name the Link that runs the other way, or tag it "
                             f"eh_role=grid_import if {b1!r} is the site")
    if export_link is None or not (check_poc or check_export):
        return
    if check_export and _role(n, export_link) == "grid_import":
        raise BindingRefusal(422, "site_connection_wrong_direction",
                             f"export_link {export_link!r} is tagged eh_role=grid_import: it "
                             "is tagged as an import Link, not the export Link; name the "
                             "export Link (or retag it)")
    # Unvalidated on purpose: only the meter Links are read, and a group's other
    # fields (cap, contract) are the binding's to check.
    site, _bypass = lp_bindings._meter_sides(n, CommercialConfig.model_construct(
        poc_link=poc_link, export_link=export_link, group_members=list(group_members or [])))
    e0, e1 = str(n.links.at[export_link, "bus0"]), str(n.links.at[export_link, "bus1"])
    if e0 not in site or e1 in site:
        raise BindingRefusal(422, "site_connection_wrong_direction",
                             f"export_link {export_link!r} runs {e0} → {e1}: an export Link "
                             f"runs from the site side of {poc_link!r} ({sorted(site)[:5]}) to "
                             "the grid side")
