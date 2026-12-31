"""
The investment-case study runner (IC P4 WP4.6b; plan C1).

`start_investment_case(body, *, build_case, solver_state, state_update,
publish_study)` validates synchronously (the 422 set), publishes a study record
under `investment_case` and runs the finance engine in a worker thread:

    build_case() → load the tax pack (`fin.tax_pack_id` at `financial_close`)
    → `run_case` → `assemble_finance_sections` → store the report under
    `investment_case_report`.

STATE IS INJECTED (the `eh_study_runner` pattern): the router hands over the
solver state, its atomic `state_update`, its `publish_study` claim and — plan
C1 — `build_case`, a zero-argument closure over
`services.results.finance_case.build_finance_case`. This module never imports
`services.results`, `services.solver*`, `routers` or `services.pypsa_service`
(the tripwire's transitive check imports every `services.finance` module).

A `FinanceRefused` (from the adapter or the engine) is a study status with its
code and a refusal report, never a 500. The stop event is read between stages;
an aborted run stores nothing.

Staleness (WP4.6b): the report's `assumptions_hash` is `assumptions_digest` of
the finance inputs, the value flows, the rest of the commercial config, the
dispatch digest of the solve, the pack hashes and (IC G3) the owner assets'
investment columns and the campus study's extra owner assets. The router
recomputes it for `GET /results/investment_case`; a difference marks the report
stale.
"""
from __future__ import annotations

import contextvars as _contextvars
import hashlib
import json
import logging
import threading as _threading
import time
from contextlib import nullcontext
from collections.abc import Callable, Sequence
from typing import Any

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from models.commercial import contract_type
from models.finance import FinanceInputs
from models.report import FIGURES_FORMAT, known_figures_format
from services import project_write_gate
from services.finance.case import FinanceCase, FinanceRefused
from services.reliability_goal import goal_free_config

logger = logging.getLogger("pypsa_gui.results")

STUDY_KEY = "investment_case"
# Study-harness issue 52: the build's own figures for one call (its
# `baseline_solves`; study harness 53: the `network_fingerprint` it read
# under the case build's lock), a dict the worker makes per call and the build writes
# into; a build that does not write (a seam's fake) leaves it empty.
BUILD_STATS: _contextvars.ContextVar[dict | None] = _contextvars.ContextVar("ic_build_stats", default=None)
STAGES: tuple[str, ...] = ("build_case", "load_pack", "run_engine", "assemble", "store")


class InvestmentCaseRequest(BaseModel):
    """Start the single-owner finance run. `owner` None = the adapter's
    choice (the single owner of the value-flow config)."""

    model_config = ConfigDict(extra="forbid")
    owner: str | None = Field(default=None, min_length=1)
    # Word characters, spaces, dots and dashes: the id lands in the xlsx and
    # its filename (WP4.6b review B4).
    case_id: str | None = Field(default=None, min_length=1, max_length=120,
                                pattern=r"^[\w .-]+$")


# ── digests (the If-Match tag and the staleness key) ─────────────────────────


def _canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)


def json_digest(obj: Any) -> str:
    return hashlib.sha256(_canonical(obj).encode("utf-8")).hexdigest()[:32]


def _numbers_by_value(obj: Any) -> Any:
    """An integral float as its int (`0.0` → `0`), recursively: a settings save
    that round-trips `0` through a float schema field must not read as a change
    (WP4.6b review round 2)."""
    if isinstance(obj, float) and obj.is_integer():
        return int(obj)
    if isinstance(obj, dict):
        return {k: _numbers_by_value(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_numbers_by_value(v) for v in obj]
    return obj


def finance_digest(raw: dict | None) -> str:
    """The `If-Match` digest of the stored finance inputs (None has one too)."""
    return json_digest({"finance": raw})


def pack_versions(fin: FinanceInputs | None, *, load_pack=None) -> dict[str, str]:
    """`{tax_pack_id: pack_hash}` for the pack the case uses (`{}` without
    one; `"not_found"` when no version covers `financial_close`)."""
    if fin is None or not fin.tax_pack_id:
        return {}
    if load_pack is None:
        from services.finance.packs.base import load_pack
    from services.finance.packs.base import PackNotFound

    try:
        return {fin.tax_pack_id: load_pack(fin.tax_pack_id, as_of=fin.financial_close).pack_hash}
    except PackNotFound:
        return {fin.tax_pack_id: "not_found"}


# A changed part that is no input of the user's, in words (the frontend's STALE_PART_LABELS).
_CHANGED_WORDS = {"case_rules": "how the app works out this case",
                  "solve_rules": "how the app solves this project"}


def changed_words(part: str) -> str:
    """One entry of a staleness block's `changed` as the workbook and the study words print it."""
    return _CHANGED_WORDS.get(part, part)


def _has_dated_write_off(finance: dict | None, commercial: dict | None, extra_assets: bool) -> bool:
    """Whether an asset of the case takes a tax write-off that depends on the date of purchase: a US
    MACRS class (the bonus), a Canadian CCA class, a German declining balance, typed or possibly the
    default of an asset without a class."""
    pack = (finance or {}).get("tax_pack_id")
    typed = (finance or {}).get("depreciation_class_by_asset")
    typed = typed if isinstance(typed, dict) else {}
    dated = {"us_federal": "macrs_", "ca_federal": "cca_", "eu_de": "db_"}.get(pack)
    if dated is None:
        return False
    if any(str(cls).startswith(dated) for cls in typed.values()):
        return True
    flows = (commercial or {}).get("value_flows")
    owners = flows.get("asset_owners") if isinstance(flows, dict) else None
    names = [o.get("asset_id") for o in owners if isinstance(o, dict)] if isinstance(owners, list) else []
    return pack == "eu_de" and (extra_assets or any(not typed.get(str(name)) for name in names))


def case_rules(commercial: dict | None, finance: dict | None = None, *,
               extra_assets: bool = False, degradation: str | None = None) -> dict[str, int]:
    """{rule: version} of the app's own rules that reach this case, for the staleness key: a new
    version makes the cases it touches read out of date, and no other. Raise the version when the
    rule changes; add a rule only for the cases whose figures it can move.

    `lcoe` 1 (E5-01): the settlement of a sale is revenue, never an asset cost.
    `lcoe` 2 (E5-02): the cost the investment adds over the electricity it adds. It reaches every
    case with a commercial config: only its build tells whether there is a comparison site and what
    counts as electricity. A hand case without one keeps its key.
    `write_off` 1 (E5-07): each purchase is written off on the schedule open in its own year. A case
    with a write-off that depends on that date (`_has_dated_write_off`).
    `contract_market_part` 1 (E5-08): the market price inside a contract line grows with the
    market from the base year. A CfD, or a PPA that holds it: financial, baseload, market plus
    premium.
    `contract_share` 1 (E5-10): the solve prices a contract on the share it covers. A
    `changes_dispatch` PPA for a part of the output.
    `first_investment_money` 1 (E5-24): the first investment is moved from the case's money to the
    years it is paid in. Every case with a capex growth rate other than 0, or without one.
    `contract_on_new_plant` 1 (E5-26): the comparison with today's site drops a contract whose
    whole plant it removes. A contract with a fee its plant's output does not set.
    `battery_fade` 1 (E5-23): everything a battery changes in the owner's cash follows its
    remaining capacity. A case with a `degradation` digest: an owned storage that cycles.
    `contract_paid_once` 1 (E5-09): energy sold under a physical contract earns the contract's
    price only, not the export price as well. A physical PPA at a site that can export.
    `contract_first_year` 1 (E5-20): a contract's years count from its own plant's first year. Every
    contract with a length: a later stage, or an indexed price without a base year.
    `end_value` 1 (END-VALUE-1): the value left after the last study year is counted at the real rate,
    in that year's prices. A case with the terminal value `remaining_life_annuity`.
    `escalation_limit` 1: an escalation of -100 % a year or less is refused (`case_money.check_escalation`). A case
    that states one, for any class."""
    contracts = [c for c in (commercial or {}).get("contracts") or [] if isinstance(c, dict)]
    ppas = [c for c in contracts if contract_type(c) == "ppa"]
    rules = {"lcoe": 2} if commercial else {}
    reaches = {
        "write_off": _has_dated_write_off(finance, commercial, extra_assets),
        "contract_market_part": any(contract_type(c) == "cfd" for c in contracts) or any(
            c.get("settlement") == "financial" or c.get("kind") == "baseload"
            or c.get("pricing") == "market_plus_premium" for c in ppas),
        "contract_share": any(c.get("changes_dispatch") and c.get("share", 1.0) != 1.0 for c in ppas),
        "first_investment_money": finance is not None
        and (finance.get("escalation") or {}).get("capex") != 0,
        "contract_on_new_plant": any(
            contract_type(c) == "lease" or c.get("kind") == "baseload"
            or contract_type(c) == "eaas" and c.get("fee_eur_per_year") is not None for c in contracts),
        "battery_fade": degradation is not None,
        "contract_paid_once": (commercial or {}).get("export_link") and any(
            c.get("kind") in ("pay_as_produced", "sleeved") and c.get("settlement") != "financial"
            for c in ppas),
        "contract_first_year": any(c.get("tenor_years") for c in contracts),
        "end_value": ((finance or {}).get("terminal_value") or {}).get("method") == "remaining_life_annuity",
        "escalation_limit": any(isinstance(r, (int, float)) and not r > -1
                                for r in ((finance or {}).get("escalation") or {}).values()),
    }
    return rules | {rule: 1 for rule, applies in reaches.items() if applies}


def assumptions_digest(*, finance: dict | None, commercial: dict | None, dispatch: str | None,
                       packs: dict[str, str], solver: dict | None = None,
                       owner_assets: str | None = None, extra_assets: str | None = None,
                       energization: str | None = None,
                       degradation: str | None = None,
                       money_years: str | None = None,
                       run_source: str | None = None,
                       network_rules: dict[str, int] | None = None) -> tuple[str, dict[str, Any]]:
    """(hash, parts): the report's staleness key and the per-input digests
    (so `GET /results/investment_case` can say WHICH input changed).

    `solver` is the solver config without `finance` / `commercial` (they have
    their own parts): the case reads its discount / inflation rates, the VOLL
    and DSR settings and the investment periods at build time, not only at the
    solve (WP4.6b review B1). The whole config is digested — a field that
    only matters to a solve marks the report stale too, which errs safe.

    `owner_assets` (IC G3 F-2) is the digest of the owner assets' own
    investment columns (`finance_case.owner_assets_digest`); `extra_assets`
    (IC G3 R-4) the digest of the campus study the case takes its extra owner
    assets from, None when no study applies. Both parts are always present.

    `degradation` (DC chain 45) is the digest of the battery degradation
    curve and its source (`finance_case.degradation_digest`): present only
    when the curve can reach the case (`finance_case.can_degrade`), so a key
    the curve cannot affect is the key from before the chain.

    `energization` (template-e2e 02b W2) is the digest of the network's
    energization schedule (`energization.schedule_digest`): the case reads it
    at build time (`finance_case._import_capacity`), outside the dispatch.
    A part only when the network carries one, so a key without it stays as
    it was.

    `money_years` (MONEY-YEAR-2, -3) is the digest of the owner assets' costs
    recorded in another money year than the case's (`case_money.money_years_digest`):
    a part only when the case converts one, so every other key stays as it was.

    `case_rules` joins `case_rules(...)`, the app's rules the case's settings bring
    in, and `network_rules` (`finance_case.network_rules`), those its network
    brings in, as {rule: version}; present only when there is one, so every other
    key is the key it was."""
    commercial = commercial if isinstance(commercial, dict) else None
    parts = {
        "solver_config": json_digest(None if solver is None else
                                     _numbers_by_value({k: v for k, v in goal_free_config(solver).items()
                                                        if k not in ("finance", "commercial")})),
        "finance": finance_digest(finance),
        "value_flows": json_digest((commercial or {}).get("value_flows")),
        "commercial": json_digest(None if commercial is None else
                                  {k: v for k, v in commercial.items()
                                   if k not in ("value_flows", "provenance")}),
        "dispatch": dispatch,
        "packs": dict(sorted(packs.items())),
        "owner_assets": owner_assets,
        "extra_assets": extra_assets,
    }
    if energization is not None:
        parts["energization"] = energization
    if run_source is not None:
        # DC coherence 04: a case on the Guided study's run names that run, so another run (a
        # later study, the project's own solve) is another key. The live solve adds no part.
        parts["run_source"] = run_source
    rules = {
        **case_rules(commercial, finance, extra_assets=extra_assets is not None, degradation=degradation),
        **(network_rules or {}),
    }
    if rules:
        parts["case_rules"] = rules
    if degradation is not None:
        # DC chain 45 (GK A C6): the battery degradation curve the case builds
        # with, and its source (`finance_case.degradation_digest`), only when it
        # can reach the case; a new curve marks such a report stale.
        parts["degradation"] = degradation
    if money_years is not None:
        parts["money_years"] = money_years
    return json_digest(parts), parts


def after_stale_run(report: dict, ctx=None) -> dict:
    """The case valued the run the inputs have since left (provenance-graph 13): an edit that keeps the
    dispatch's shape leaves the dispatch digest alone, so the key reads fresh while the optimisation's own
    verdict is stale. The report is then out of date on `dispatch`, as it was when an edit cleared the run.
    The same for a run from before a corrected solve rule (`solve_rules`): the case reads that run's dispatch.
    Every reader of `staleness` (the report route, the business case, the scenarios) passes it through."""
    from services.provenance_graph import runs

    if not report.get("present") or report.get("stale") is not False:
        return report
    if runs.kept_run_stale(ctx):
        part = "dispatch"
    elif runs.solve_rules_changed(ctx):
        part = "solve_rules"
    else:
        return report
    # The client reads the verdict first (`studyStale`), so it says stale too.
    verdict = {**(report.get("verdict") or {}), "state": "stale"}
    return {**report, "stale": True, "changed": [part], "reason": "inputs_changed", "verdict": verdict}


def recorded_parts(stored: Any) -> dict:
    """The assumption parts a stored report recorded (its project section's provenance inputs), or {}."""
    if stored is not None and hasattr(stored, "model_dump"):
        stored = stored.model_dump(mode="json")
    if not isinstance(stored, dict):
        return {}
    prov = (((stored.get("sections") or {}).get("project") or {}).get("payload") or {}) \
        .get("provenance") or {}
    return prov.get("inputs") or {}


def case_source_unrecorded(stored: Any) -> bool:
    """Whether a stored report may value a study's solve without the `figures_format` that every run
    records. A live case from before it reads as recorded: its inputs name no `run_source`. One whose
    inputs cannot be read, a refused run's included, does not."""
    node = stored
    for key in ("sections", "project", "payload", "provenance"):
        node = node.get(key) if isinstance(node, dict) else None
    if not isinstance(node, dict):
        return True
    if known_figures_format(node.get("figures_format")) is not None:
        return False
    inputs = node.get("inputs")
    return not isinstance(inputs, dict) or not inputs or "run_source" in inputs


def recorded_dispatch(stored: Any) -> str | None:
    """The dispatch digest a stored report recorded, for `dispatch_digest(recorded=...)`: a report taken
    under an older digest recipe stays current while its solve does (dispatch-digest-save-roundtrip 01)."""
    d = recorded_parts(stored).get("dispatch")
    return d if isinstance(d, str) else None


def staleness(stored: dict | None, current: tuple[str, dict] | None,
              *, reason: str | None = None) -> dict[str, Any]:
    """The staleness block of `GET /results/investment_case`. A report whose
    current key cannot be computed is stale (never silently current). It reads
    the case's verdict on the provenance graph
    (`provenance_graph.studies.investment_case_verdict`, PG-05): `changed` names
    the assumption parts whose edge broke, and `verdict` carries the edges."""
    if not stored:
        return {"present": False, "stale": None, "changed": [], "reason": None}
    stored_hash = stored.get("assumptions_hash")
    stored_parts = recorded_parts(stored)
    from services.provenance_graph import studies

    v = studies.investment_case_verdict(stored_hash, stored_parts, current)
    stale = v.state != "fresh"  # an uncompared verdict never reads fresh (V2)
    out = {"present": True, "stale": stale}
    if current is None:
        out.update(changed=[], reason=reason or "current_assumptions_not_established",
                   assumptions_hash=stored_hash, current_hash=None)
    else:
        changed = [x.field for x in v.broken if x.dst.startswith(studies.IC_PART)]
        if "commercial" in changed:
            # Which rules reach the case follows from the commercial config: the app did not change.
            changed = [x for x in changed if x != "case_rules"]
        out.update(changed=sorted(changed) if stale else [],
                   reason=None if not stale else ("inputs_changed" if changed else "hash_differs"),
                   assumptions_hash=stored_hash, current_hash=current[0])
    return {**out, "verdict": studies.verdict_wire(v)}


# ── the study ────────────────────────────────────────────────────────────────


def _422(code: str, message: str, **extra) -> HTTPException:
    return HTTPException(422, {"code": code, "message": message, **extra})


def finance_inputs_or_422(raw: Any, *, needs: Sequence[str] | None = None) -> FinanceInputs:
    """The stored finance inputs, or 422 `finance_inputs_invalid`. `needs`
    (the start only, template-e2e issue 40): the other needs already
    established, sent after this one as `detail.needs`."""
    try:
        return FinanceInputs.model_validate(raw)
    except ValidationError as exc:
        errs = exc.errors()
        extra = {} if needs is None else {"needs": ["finance_inputs_invalid", *needs]}
        raise _422("finance_inputs_invalid", str(errs[0].get("msg"))[:300] if errs else str(exc),
                   errors=[{"loc": list(e.get("loc", ())), "msg": str(e.get("msg"))[:200]}
                           for e in errs[:20]], **extra) from exc


def finance_needs(raw: Any) -> list[str]:
    """The finance-input need a start would refuse with, without starting
    (template-e2e issue 40): `finance_inputs_missing`, `finance_inputs_invalid`
    or `tax_pack_not_found`, in the start's own order; [] when the inputs are
    set, valid and their tax pack loads. The 409 `not_solved` lists it in its
    `detail.needs`."""
    from services.finance.packs.base import PackNotFound, load_pack
    if raw is None:
        return ["finance_inputs_missing"]
    try:
        fin = FinanceInputs.model_validate(raw)
    except ValidationError:
        return ["finance_inputs_invalid"]
    if fin.tax_pack_id:
        try:
            load_pack(fin.tax_pack_id, as_of=fin.financial_close)
        except PackNotFound:
            return ["tax_pack_not_found"]
    return []


def start_investment_case(
    body: InvestmentCaseRequest | dict | None,
    *,
    build_case: Callable[[], FinanceCase],
    solver_state: dict,
    state_update: Callable[..., None],
    publish_study: Callable[[str, dict, _threading.Thread], None],
    assumptions: Callable[[], tuple[str, dict]] | None = None,
    case_hash: Callable[[FinanceCase], str | None] | None = None,
    layers: Callable[[FinanceCase], tuple] | tuple | None = None,
    state_lock=None,
    requester: tuple[Any, Any] | None = None,
    needs: Sequence[str] = (),
    source: str = "live",
) -> dict:
    """Start the investment-case run in a worker thread (see the module
    docstring). The mesh refusal (409 while a solve or another study runs) is
    the caller's early gate AND `publish_study`'s claim, as for every study.

    `assumptions` → (hash, parts) of the inputs the case is built from (the
    router closes over the same config snapshot as `build_case`); `case_hash`
    → the built `FinanceCase`'s hash, recorded as provenance; `layers` — tests
    only — the tax layers `run_case` uses instead of the pack's.

    `requester` is (user id, project id) of the person who started it: their
    role is read again before each report is stored, and a person made a
    viewer, or removed, mid-run gets a `project_view_only` failure and no
    report (project-viewer-role 02).

    `needs` (template-e2e issue 40): the codes of the needs the caller has
    established and the start does not refuse with (the site connection). A
    finance-input refusal sends its own code first, then these, as
    `detail.needs`, so one answer lists every need the start can tell."""
    # The case re-solves the site-today baseline on the active network, so a
    # missing site location blocks it (STUDY-GATE-1, issue 48): refuse before
    # any worker, record or publish.
    from services import site_location

    _no_location = site_location.active_refusal()
    if _no_location:
        raise HTTPException(422, _no_location)
    from services.finance.engine import run_case
    from services.finance.packs.base import PackNotFound, load_pack
    from services.finance.report import (
        assemble_finance_sections,
        refused_finance_report,
    )

    if isinstance(body, dict):
        try:
            body = InvestmentCaseRequest.model_validate(body)
        except ValidationError as exc:
            raise _422("request_invalid", str(exc.errors()[0].get("msg"))) from exc
    body = body or InvestmentCaseRequest()
    cfg = solver_state.get("solver_config")
    raw = getattr(cfg, "finance", None)
    needs = list(needs)
    if raw is None:
        raise _422("finance_inputs_missing",
                   "set the finance inputs first (PUT /api/simulation/finance)",
                   needs=["finance_inputs_missing", *needs])
    fin = finance_inputs_or_422(raw, needs=needs)
    if fin.tax_pack_id:
        try:
            pack0 = load_pack(fin.tax_pack_id, as_of=fin.financial_close)
        except PackNotFound as exc:
            raise _422("tax_pack_not_found", str(exc),
                       needs=["tax_pack_not_found", *needs]) from exc
        packs = {fin.tax_pack_id: pack0.pack_hash}
    else:
        packs = {}
    lock = state_lock if state_lock is not None else nullcontext()
    case_id = body.case_id or STUDY_KEY

    stop_event = _threading.Event()
    record: dict = {
        "status": "running",
        "study": STUDY_KEY,
        "owner": body.owner,
        "case_id": case_id,
        "stage": "queued",
        "stages_done": [],
        "stages": list(STAGES),
        "tax_pack_id": fin.tax_pack_id,
        "packs": dict(packs),
        # The run the case values (DC coherence 04): "live", or the study run's id.
        "source": source,
        "assumptions_hash": None,
        "error": None,
        "error_code": None,
        "flags": [],
        "started_at": time.time(),
        "finished_at": None,
        "thread": None,
        "stop_event": stop_event,
    }

    def progress(stage: str) -> None:
        with lock:
            done = record["stages_done"]
            if record["stage"] in STAGES and record["stage"] not in done:
                done.append(record["stage"])
            record["stage"] = stage

    def finish(status: str, **kw) -> None:
        with lock:
            if record["stage"] in STAGES and record["stage"] not in record["stages_done"] \
                    and status == "done":
                record["stages_done"].append(record["stage"])
            record.update(status=status, finished_at=time.time(), **kw)

    def aborted() -> bool:
        if stop_event.is_set():
            finish("aborted", error=None)
            return True
        return False

    def store(report) -> bool:
        """Store `report` unless the requester may no longer write the project."""
        if project_write_gate.requester_may_not_write(*(requester or (None, None))):
            finish("failed", error=project_write_gate.MESSAGE,
                   error_code=project_write_gate.KIND)
            return False
        stored = report.model_dump(mode="json")
        # Beside the inputs, not among them: no part of the staleness key.
        stored["sections"]["project"]["payload"].setdefault("provenance", {})["figures_format"] = FIGURES_FORMAT
        state_update(**{"investment_case_report": {**stored, "created_at": time.time()}})
        return True

    def worker():
        try:
            a_hash, a_parts = (assumptions() if assumptions is not None
                               else assumptions_digest(finance=raw, commercial=None,
                                                       dispatch=None, packs=packs))
            with lock:
                record["assumptions_hash"] = a_hash
            if aborted():
                return
            progress("build_case")
            stats: dict = {}
            stats_token = BUILD_STATS.set(stats)
            try:
                case = build_case()
            except FinanceRefused as exc:
                _keep_baseline_solves(record, stats, lock)
                report = refused_finance_report(exc.code, exc.detail, case_id=case_id,
                                                assumptions_hash=a_hash, packs=packs,
                                                owner=body.owner, network_fingerprint=build_fingerprint(stats))
                if aborted():           # an aborted run stores nothing (review B5)
                    return
                if not store(report):
                    return
                finish("refused", error=str(exc), error_code=exc.code)
                return
            finally:
                BUILD_STATS.reset(stats_token)
            _keep_baseline_solves(record, stats, lock)
            if aborted():
                return
            progress("load_pack")
            pack = None
            if case.inputs.tax_pack_id:
                pack = load_pack(case.inputs.tax_pack_id, as_of=case.inputs.financial_close)
            if aborted():
                return
            progress("run_engine")
            lay = layers(case) if callable(layers) else layers
            try:
                result = run_case(case, pack, layers=lay)
            except FinanceRefused as exc:
                report = refused_finance_report(exc.code, exc.detail, case_id=case_id,
                                                assumptions_hash=a_hash, packs=packs,
                                                owner=case.owner, network_fingerprint=build_fingerprint(stats))
                if aborted():           # an aborted run stores nothing (review B5)
                    return
                if not store(report):
                    return
                finish("refused", error=str(exc), error_code=exc.code)
                return
            if aborted():
                return
            progress("assemble")
            try:
                c_hash = case_hash(case) if case_hash is not None else None
            except Exception:                                   # noqa: BLE001
                logger.exception("finance_case_hash failed")
                c_hash = None
            report = assemble_finance_sections(
                result, case, case_id=case_id, assumptions_hash=a_hash, packs=packs,
                provenance={"inputs": a_parts, "finance_case_hash": c_hash,
                            "owner": case.owner},
                network_fingerprint=build_fingerprint(stats))
            if aborted():
                return
            progress("store")
            if not store(report):
                return
            finish("done", error=None, flags=list(result.flags),
                   completeness=dict(report.completeness))
        except Exception as exc:  # noqa: BLE001
            logger.exception("investment_case worker failed")
            if getattr(exc, "code", None) == "real_rate_unusable":      # `periodized_costs.UnusableRealRate`
                finish("failed", error=str(exc)[:500], error_code="real_rate_unusable")
            else:
                finish("failed", error=str(exc)[:500], error_code="internal_error")

    _ctx = _contextvars.copy_context()
    t = _threading.Thread(target=lambda: _ctx.run(worker), daemon=True,
                          name="finance-investment-case")
    record["thread"] = t
    publish_study(STUDY_KEY, record, t)
    return {"status": "running", "study": STUDY_KEY, "case_id": case_id, "owner": body.owner,
            "tax_pack_id": fin.tax_pack_id, "started_at": record["started_at"]}


def _keep_baseline_solves(record: dict, stats: dict, lock) -> None:
    """Study-harness issue 52: the baseline LPs this call of the build ran
    (`stats["baseline_solves"]`: 0 on a cache hit or with no baseline) on the
    record, where a run's case step settles its reserved solves from. Left
    out when the build does not say (a seam's fake) or does not know (it
    raised mid-solve), so the whole reservation stays charged."""
    solves = stats.get("baseline_solves")
    if type(solves) is int and solves >= 0:
        with lock:
            record["baseline_solves"] = solves


def build_fingerprint(stats: dict) -> str | None:
    """Study harness 53: the input fingerprint of the network this call of the
    build read (`stats["network_fingerprint"]`), or None when it read none."""
    fp = stats.get("network_fingerprint")
    return fp if isinstance(fp, str) and fp else None


def public_record(record: dict | None) -> dict | None:
    """The record without the worker handle, the stop event and the run-evidence token."""
    if not record:
        return None
    from services import run_evidence
    return {k: (list(v) if isinstance(v, list) else v)
            for k, v in run_evidence.wire_record(record).items()}
