"""
The project flow's collector (project-workflow design §3; ticket B1).

``project_flow(project_dir, …)`` answers "which flow sections are done" for the
OPEN project, as one payload: a row per section (``flow_sections.SECTIONS``)
with its state and its items, plus ``run_ready``, ``run_blocker`` and
``notes``. It invents no physics. It files what existing checks already say:

  * ``validate_for_run`` through ``routers.simulation.preflight_validate``: the
    same three gates and the same ``deferred`` answer as
    ``POST /simulation/preflight`` (while deferred every input section reads
    ``unknown``, never ``complete``);
  * when the project carries ``eh_template.json`` (the one Run includes the
    reliability study): the study start endpoint's own refusal function,
    ``eh_study_runner.check_eh_study_start``, on the body the Goal card sends,
    and ``eh_readiness`` with the arguments the Site card sends. Both come from
    ``site_card_study_body``, the one Python copy of the frontend's
    ``buildEhStudyBody(archetype, formFromTemplate(meta))``, pinned to it by a
    parity fixture (``tests/fixtures/flow_site_card_args.json``);
  * the project's bind issues (commercial, finance, Library pins, the tariff
    reference's inline copy), re-checked read-only;
  * the template's ledger rows marked ``assumed`` (a default the user has not
    confirmed is a warning, design §3.2);
  * the presence rules (``PRESENCE_RULES``), display-only (design §3.3 R2
    kind c) except ``site_location_missing``: they mark a section ``incomplete``
    or ``warning`` and are listed in ``notes``, never in ``run_ready``. Kind (a),
    an existing server check, is filed as that check (``snapshots_empty``); B1
    adds no kind (b) (R3). ``site_location_missing`` is a run gate (kind a,
    TEMPLATE-GAPS-1 Q1 a): ``services.site_location`` is the one predicate, the
    run starts refuse with it, and the item blocks every run kind.

The renewable-profile readiness feed (RP-02) is not on master yet; when it
lands it is one more source here.

``run_ready`` is exactly the server's verdict (R1): no ``validate_for_run``
error, and, when the study is requested, ``check_eh_study_start`` passes. Those
items carry ``blocking: true``; ``run_blocker`` is the first of them in flow
order. Nothing else feeds ``run_ready``. ``verdicts`` gives each run kind's own
verdict (``optimisation`` from the preflight, ``study`` from its start refusal,
null when the Run has no study) and ``run_request`` what the one Run does, so a
client driving one kind (Expert's Run LOPF) reads that kind's verdict alone.

States (design §3.2): ``incomplete`` = an error item (blocking or display-only);
``warning`` = an unacknowledged warning; ``complete`` otherwise;
``not_needed`` for the connection of an off-grid (islanded) template, and for
the loads of a generation-only template with no Load (no study requested then);
``unknown`` while the preflight is deferred. Warnings never block Run (W3).

Acknowledgements live in the project sidecar ``flow_acks.json`` as
``{section, code, entity, value_hash, at}``. The hash is taken over the
section, the code, the entity and the item's value (its message, which states
the value, or the ledger row's value), so a changed value re-raises the
warning. Errors cannot be acknowledged.

eh_readiness copies the network; its result is cached per (network revision,
VOLL, template hash, solver-config hash). The template is read with the user's
own grid-readiness limits laid over its ledger (``grid_limits.with_user_limits``),
so the template hash takes in that sidecar's hash.

The scope (W4a, ``services/flow_scope.py``): the cards and sub-options the Run
computes, from ``flow_scope.json`` or the template's preset. The study is
requested only with Reliability › goal & study. Each item carries ``card`` and
``in_scope``; an item outside the scope (``in_scope: false``) does not count
toward its section's state, is not in ``notes`` or the "to do / to check"
count, and never blocks. Only items whose kind or card the scope removes are
outside it: the study's and its readiness preview's when the study is not
requested, the finance and value-flow bind checks when Commercial is off, and a
finance or study-only ledger row (no network target) whose ``card`` is off.
``validate_for_run`` items are what ``/run`` refuses, so they always stay in
scope. Grid › load flow and N-1 security are on exactly when their solver
settings are (``flow_scope.apply_settings``) until W4b makes them run kinds.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import pathlib
import re
import threading
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any

import numpy as np
import pandas as pd

from services import flow_scope as S
from services import flow_sections as F
from services import site_location
from services.finance.money_text import CURRENCY_YEAR
from services.issue_titles import ISSUE_TITLES
from services.validation_service import STAGE2_CODES
from services.adequacy.run_assumptions import run_assumptions

logger = logging.getLogger(__name__)

ACKS_FILE = "flow_acks.json"
from services.template_marker import MARKER_FILE as TEMPLATE_FILE  # noqa: E402, F401 - the name callers use

# The study pipeline's order and the stages a user may toggle
# (`EhReferenceDesignPanel.tsx` PIPELINE_ORDER / OPTIONAL_STAGES).
_OPTIONAL_STAGES = ("frontier", "mc_certify", "fmea_top", "redundancy", "levers",
                    "dtc_stress", "dtc_planning")
_PIPELINE_ORDER = ("apply_pack", "ens_solve", *_OPTIONAL_STAGES, "assemble")

# Ledger rows of a template are free text; their section is read from words in
# the row's `item`, first match wins. `test_project_flow` asserts every
# committed template's `assumed` row matches a word, so the fallback (the
# project's) is never reached by a shipped template.
_LEDGER_SECTIONS: tuple[tuple[tuple[str, ...], str], ...] = (
    (("discount", "money year", "finance", "tariff", "escalation", "price",
      "investment case", "depreciation", "product value", "bidding zone", "charges",
      "tax", "degradation", "running cost"), "commercial"),
    # Island controls and their limits are asset behaviour (design §1.4 J16).
    (("island", "rocof", "frequency", "ride-through"), "assets"),
    (("poc", "connection", "fault level", "energization", "grid", "feeder",
      "transformer", "power factor", "export limit", "import limit"), "connection"),
    (("critical", "load", "pue", "offtake", "demand", "delivery"), "loads"),
    (("existing", "battery", "genset", "electrolyser", "inverter", "storage",
      "ups", "pv", "unit", "fuel cell", "tank", "dropped from"), "assets"),
    # The model horizon is section 1's (W2).
    (("horizon", "dates", "year", "period", "site location"), "project"),
)

# eh_readiness's `warnings[]` carry no code. Each known sentence family is
# filed by its prefix (what the module writes, `eh_readiness.py` and
# `archetypes.import_energy_patch`); `test_project_flow` drives the templates
# and the refusal paths and fails on a sentence no prefix matches. At runtime an
# unmatched sentence files to `readiness`, so it still shows.
READINESS_WARNING_PREFIXES: tuple[tuple[str, str, str], ...] = (
    ("pack cannot be applied", "eh_pack_not_applicable", "scenarios"),
    ("energy import cap", "eh_import_energy_note", "connection"),
    ("VOLL is 0", "eh_voll_zero", "scenarios"),
)

# Said when the study check finds the network lock held after the preflight's
# own span (`routers.simulation._deferred_payload`'s running-solve wording).
_LOCK_BUSY_REASON = ("The network is busy (a solve or an edit holds its lock): validation "
                     "deferred until it is released. Refresh once it finishes.")

# The presence rules (B1 brief; design §3.3 R2). Kind (c), display only, except
# `site_location_missing`: a run gate, kind (a) (TEMPLATE-GAPS-1 Q1 a), refused
# by the run starts through `services.site_location`.
# `snapshots non-empty` is kind (a): the validator's own `snapshots_empty`.
PRESENCE_RULES: dict[str, tuple[str, str]] = {
    "site_location_missing": ("project", "a"),
    "presence_connection": ("connection", "c"),
    "presence_loads": ("loads", "c"),
    "presence_assets": ("assets", "c"),
    "presence_voll": ("scenarios", "c"),
    "profile_location_missing": ("profiles", "c"),
}

# Bind checks owned by a card: outside the scope while that card is off. Only
# checks of what the optimisation does not read: the finance inputs (the
# investment case) and the value flows (post-solve settlement). The tariff and
# PoC binding the LP reads stay in scope with Commercial off (#447 §2.0: they
# show under Capacity › Dispatch & economics as "Prices the optimisation
# uses"); any later Commercial-off hiding follows that rule.
_BIND_CARD: dict[str, str] = {
    "finance_inputs_invalid": "commercial", "finance_bind_failed": "commercial",
    "value_flows_invalid": "commercial",
}

# A template ledger row may name its `card`. Only a row whose value feeds
# nothing the remaining Run reads can leave the scope: the investment case's
# (finance) and the study's, and only when it targets no network field (no
# `component` / `field`, as DC-02's rows have). A row the network or the
# optimisation reads stays in scope whatever card it names, so an assumption
# that moves the solve is never hidden.
_LEDGER_CARD_OPTION: dict[str, str] = {
    "commercial": "investment_case", "reliability": "goal_study",
}


class FlowAckError(Exception):
    """An acknowledgement the store refuses: ``status`` is the HTTP code and
    ``error_kind`` the typed refusal (`flow_item_unknown`,
    `flow_ack_not_warning`, `flow_deferred`)."""

    def __init__(self, status: int, error_kind: str, message: str):
        super().__init__(message)
        self.status = status
        self.error_kind = error_kind
        self.message = message


# One writer at a time for `flow_acks.json` (a read-modify-write).
_acks_lock = threading.Lock()


@dataclass
class _Facts:
    """What the presence rules read, taken under the preflight's lock."""

    revision: int
    snapshots: int
    loads: int
    carriers: list[str]
    connection_links: list[str]
    # The network's import capacity (`import_capacity`): the readiness body's
    # limit, the rail's MW and the connection row's `connection_limit`.
    import_cap: ImportCapacity
    asset_count: int
    # What sections 2, 4, 5 and 6 hold, for display only (`_holds`).
    holds: dict[str, list[dict]]
    holds_total: dict[str, int]
    buses: int
    buses_placed: int
    voll: float
    ens_cap: float | None
    commercial: Any
    finance: Any
    cfg_dict: dict = field(default_factory=dict)
    cfg_hash: str = ""
    renewables_unplaced: list = field(default_factory=list)   # [(generator, bus)]
    copy: Any = None          # a private copy for eh_readiness, on a cache miss
    # `{money year: [(class, asset, field), ...]}` of the recorded cost fields, and
    # how many cost fields a person typed (no money year recorded) (B9).
    money_years: dict = field(default_factory=dict)
    hand_typed_costs: int = 0
    # The energization schedule per period (`energization.all_by_period`):
    # the connection row's `energization`, which Guided section 3 edits.
    energization: dict = field(default_factory=dict)
    # The run inputs the study would fall back on (template-e2e 08).
    run_defaults: list = field(default_factory=list)


# eh_readiness copies and walks the network; cached per readiness key.
_readiness_cache: dict[str, tuple[tuple, dict | Exception]] = {}
_readiness_cache_lock = threading.Lock()


def _hash(*parts: Any) -> str:
    h = hashlib.sha256()
    for p in parts:
        h.update(str(p).encode("utf-8"))
        h.update(b"\0")
    return h.hexdigest()[:16]


def _item(code: str, severity: str, message: str, source: str, section: str, *,
          component: str = "", entity: str = "", fld: str = "",
          panel: str | None = None, value: Any = None, blocking: bool = False,
          title: str | None = None) -> dict:
    return {
        "code": code, "severity": severity, "message": message, "source": source,
        # Plain title of the check, where the server has one (validation
        # codes); the other sources' messages are already plain.
        "title": title,
        "target": {"section": section,
                   "panel": panel if panel is not None else F.SECTION_PANEL[section],
                   "component": component or None, "entity": entity or None,
                   "field": fld or None},
        # A server refusal (R1): it, and only it, makes `run_ready` false.
        "blocking": blocking,
        "acknowledged": False,
        # The work card the item belongs to (W4a), and whether the scope holds
        # it; set by `_apply_scope`.
        "card": None,
        "in_scope": True,
        # The acknowledgement key's value: stripped before the payload leaves.
        "_value": message if value is None else value,
    }


# ── Template metadata and the Site / Goal card's request ────────────────────

def read_template(project_dir: pathlib.Path) -> dict | None:
    """The project's template metadata; a sensitivity case's is its base's
    (`services.template_marker`, UM07-KIND-1)."""
    from services.template_marker import read_marker
    return read_marker(project_dir)


def site_card_study_body(meta: dict, cfg: Any = None) -> dict | None:
    """The study request the hub-design cards build from a template:
    ``buildEhStudyBody(meta.recommended_archetype, formFromTemplate(meta)).body``
    (``EhReferenceDesignPanel.tsx``), in Python. The Site card's readiness reads
    its ``archetype`` and ``pack_overrides``; the Goal card starts the study
    with all of it. None where the frontend's body is null (a value out of its
    range: the card shows the error and sends no overrides). Pinned to the
    frontend by ``flow_site_card_args.json``.

    ``cfg`` (the solver config) carries the project's one reliability goal
    (W3b-R): a stored site type, LOLE or ENS target wins over the template's,
    as ``reliability_goal.effective_goal`` orders them for the run."""
    from services.reliability_goal import STORED, effective_goal

    goal = effective_goal(cfg or {}, meta)
    stored = {k for k, v in goal.items() if v["source"] == STORED}
    archetype = _archetype(meta, cfg)
    po = {**(meta.get("pack_overrides") or {}),
          **{k: goal[k]["value"] for k in ("ens_cap_permyriad", "target_lole_h") if k in stored}}
    # (key, applies, valid): `formFromTemplate` keeps numbers only; a number
    # `buildEhStudyBody` rejects makes the whole body null.
    rules = (("ens_cap_permyriad", True, lambda v: v > 0),
             ("target_lole_h", True, lambda v: v >= 0),
             ("import_p_nom_mw", archetype == "weak_flexible", lambda v: v > 0),
             ("import_energy_mwh_per_year", archetype == "weak_flexible", lambda v: v >= 0))
    out: dict[str, Any] = {}
    for key, applies, valid in rules:
        v = po.get(key)
        if not applies or not isinstance(v, (int, float)) or isinstance(v, bool):
            continue
        if not valid(v):
            return None
        out[key] = v
    if "target_lole_h" in out:
        out["certification_metric"] = "mc_lole"
    # The template's study size (template-e2e 09 (b)): `formFromTemplate` keeps a number, and
    # `buildEhStudyBody` takes a whole 1–120 or makes the whole body null.
    budget = meta.get("budget_solves")
    budget_set = isinstance(budget, (int, float)) and not isinstance(budget, bool)
    if budget_set and not (float(budget).is_integer() and 1 <= budget <= 120):
        return None
    body: dict[str, Any] = {"archetype": archetype}
    if out:
        body["pack_overrides"] = out
    if budget_set:
        body["budget_solves"] = int(budget)
    if meta.get("dtc_attribution"):
        body["dtc_attribution"] = meta["dtc_attribution"]
    if isinstance(meta.get("stages"), list):
        chosen = {"apply_pack", "ens_solve", "assemble",
                  *(s for s in meta["stages"] if s in _OPTIONAL_STAGES)}
        body["stages"] = [s for s in _PIPELINE_ORDER if s in chosen]
    return body


def _archetype(template: dict | None, cfg: Any = None) -> str:
    """The site type: the stored one, else the template's recommendation
    (kept as written, so an unknown one is refused by the study), else
    strong_grid."""
    from services.reliability_goal import STORED, effective_goal

    goal = effective_goal(cfg or {}, template)["site_archetype"]
    if goal["source"] == STORED:
        return goal["value"]
    return str((template or {}).get("recommended_archetype") or "strong_grid")


def _template_request(template: dict | None, cfg: Any = None) -> dict:
    """The cards' request from the template and the stored goal alone, or the
    archetype alone where the frontend's body is null. Template-only: its
    weak-grid import cap is the template's constant, so a run, readiness or
    chat path never sends it as is (GK B C6). Its callers: `_request_for`
    (which takes the cap from the network), `_connection` (the import Links'
    selection, which reads only the site type's `import_carriers`) and
    `_readiness` (with the facts' `import_capacity`) and `project_flow` (the
    site type alone)."""
    if template is None:
        return {"archetype": _archetype(None, cfg)}
    return site_card_study_body(template, cfg) or {"archetype": _archetype(template, cfg)}


def _request_for(template: dict | None, cfg: Any, n) -> dict:
    """The cards' request for this project's network ``n``: what the Site
    card's readiness and a run send. ``cfg`` carries the stored goal; a
    project without a template takes its site type alone. A weak-grid request
    takes the import cap from the network (`with_network_import`): an
    ImportCapacityError says why it can't, never the template's value."""
    return with_network_import(_template_request(template, cfg), n)


class ImportCapacityError(ValueError):
    """A weak-grid study's connection limit can't be taken from the network
    (`import_capacity`); the message says why in plain words."""


@dataclass(frozen=True)
class ImportCapacity:
    """The network's grid import capacity: the import Links and their limit
    in MW, or why it can't be read (``refusal``, ``mw`` None).

    ``mw`` is the limit a person reads ("up to X MW", template-e2e 51): per
    period, each active Link's ``p_nom`` times its largest ``p_max_pu`` in
    that period, summed; the largest period's on a staged plan, whose periods
    are ``by_period`` (None on one period). ``rating_mw`` is the Links' summed
    ``p_nom``, what a weak-grid study writes back as their ``p_nom`` (GK A 46
    (a): the pack keeps ``p_max_pu``, so the limit is derated once). ``limit_t``
    is the limit per snapshot the connection check compares the import with
    (GK A 46 T1). ``mw`` 0 with no refusal is a tie that carries no power: the
    site runs off the grid (``off_grid``)."""

    links: tuple[str, ...]
    mw: float | None
    refusal: str | None = None
    rating_mw: float | None = None
    by_period: dict[int, float] | None = None
    limit_t: Any = field(default=None, compare=False, repr=False)

    @property
    def off_grid(self) -> bool:
        return self.refusal is None and self.mw == 0.0

    @property
    def study_refusal(self) -> str | None:
        """Why a weak-grid study can't run on this connection: the refusal,
        or an off-grid tie's own sentence; None when it can."""
        if self.refusal is not None:
            return self.refusal
        return CAP_OFF_GRID_STUDY if self.off_grid else None


CAP_UNREADABLE = "The connection limit can't be read from the network."
CAP_NO_LINK = ("There is no grid import link, so the site has no connection limit: "
               "add one or choose another site type.")
CAP_ZERO = "The connection limit is 0 MW: set one or choose another site type."
#: te 18's words for a site with no grid supply (costBasis.gridSupplyWords).
OFF_GRID_WORDS = "none, the site runs off the grid"
#: A tie whose ``p_max_pu`` is 0 throughout (template-e2e 51): its rating is
#: set, it carries no power.
CAP_OFF_GRID = f"Grid connection: {OFF_GRID_WORDS}."
CAP_OFF_GRID_STUDY = f"{CAP_OFF_GRID} Choose another site type."


class _NonFinitePu(ValueError):
    """An import Link's ``p_max_pu`` is NaN or infinite (GK A 46 T3)."""


def _import_limits(n, links: tuple[str, ...]) -> tuple[pd.Series, dict[Any, float]]:
    """``(limit per snapshot, limit per period)`` of the import ``links``:
    ``p_nom × p_max_pu(t)`` (the ``links_t`` series where a Link has one,
    PyPSA's override, else the static value), each Link counted only in the
    periods it is active (`activity.active_mask`, GK A 46 T2), and per period
    the sum of each Link's ``p_nom ×`` its largest ``p_max_pu`` there (the
    period key None on one period). A negative ``p_max_pu`` imports nothing.
    _NonFinitePu on a non-finite ``p_max_pu``, static or any series value
    (T3): unreadable, never 0. A period with no snapshot has no limit and is
    left out."""
    from services.adequacy.activity import active_mask

    table = n.links
    series = getattr(getattr(n, "links_t", None), "p_max_pu", None)
    snaps = n.snapshots
    staged = len(getattr(n, "investment_periods", ())) > 0
    periods = list(n.investment_periods) if staged else [None]
    at = snaps.get_level_values(0) if staged else None
    pu = {}
    for name in links:
        static = float(table.at[name, "p_max_pu"]) if "p_max_pu" in table.columns else 1.0
        if not math.isfinite(static):
            raise _NonFinitePu(f"p_max_pu of {name} is not finite")
        if series is not None and name in series.columns:
            values = series[name].reindex(snaps).astype(float).to_numpy()
            if not np.isfinite(values).all():
                raise _NonFinitePu(f"p_max_pu series of {name} is not finite")
        else:
            values = np.full(len(snaps), static)
        pu[name] = np.clip(values, 0.0, None)
    total = np.zeros(len(snaps))
    by_period: dict[Any, float] = {}
    for period in periods:
        active = active_mask(n, "links", "ALL" if period is None else int(period))
        rows = np.ones(len(snaps), dtype=bool) if period is None else np.asarray(at == period)
        if not rows.any():
            continue
        mw = 0.0
        for name in links:
            if not bool(active.get(name, True)):
                continue
            p_nom = float(table.at[name, "p_nom"])
            total[rows] += p_nom * pu[name][rows]
            mw += p_nom * float(pu[name][rows].max())
        by_period[None if period is None else int(period)] = mw
    return pd.Series(total, index=snaps), by_period


def import_capacity(n, body: dict) -> ImportCapacity:
    """The one reading of the network's import capacity (template-e2e 02,
    owner decision (a); GK B C1-C4) that readiness, the Site card's facts,
    the run's freeze and its admission all take. The import Links are the
    ones the study's pack selects (`archetypes.select_import_links_with_rule`
    with ``body``'s pack, as `eh_study` applies it), and the limit is their
    summed ``p_nom``, read in MW. Refused, never a fallback: an unreadable
    network, no import Link (a Line-only connection included), a sum that is
    not above 0, a Link whose grid bus does not count in MW (#1347), an
    extendable Link (its ``p_nom`` is only a starting size, so the network
    fixes no limit), or a Line or Transformer at the grid connection beside
    the Links. Several Links are summed; the weak-grid pack then shares the
    sum between them by size (`archetypes.apply_archetype_pack_detailed`)."""
    from services.adequacy import archetypes as arch
    from services.memory_parameters import _bus_unit_reason

    try:
        links, _rule = arch.select_import_links_with_rule(n, _pack_for(body).import_overlay)
    except Exception:                                    # noqa: BLE001 — refused below
        logger.exception("flow: import Link selection failed")
        return ImportCapacity((), None, CAP_UNREADABLE)
    if not links:
        return ImportCapacity((), None, CAP_NO_LINK)
    links = tuple(links)
    try:
        table = n.links
        for name in links:
            # A Link's p_nom is in its bus0's unit.
            reason = _bus_unit_reason(n, table.at[name, "bus0"])
            if reason:
                return ImportCapacity(links, None, (
                    f"The grid import link {name} {reason}: the connection limit is "
                    "read in MW."))
            if "p_nom_extendable" in table.columns and bool(table.at[name, "p_nom_extendable"]):
                return ImportCapacity(links, None, (
                    f"The grid import link {name} is sized by the optimisation, so its "
                    "capacity is not a connection limit: fix its capacity (turn off "
                    "extendable) or choose another site type."))
        # The grid side (each Link's bus0, and a bus tagged eh_poc): a Line or a
        # Transformer there carries power the import Links' capacity does not
        # count, so the limit can't be read from the Links alone (GK B (64) 6).
        pcc = {str(table.at[name, "bus0"]) for name in links}
        # The PoC buses as the selector reads them (numpy bools included, GK B 65 B1).
        pcc |= arch._poc_buses(n)
        for word, branches in (("line", n.lines), ("transformer", n.transformers)):
            for b in branches.index:
                ends = (str(branches.at[b, "bus0"]), str(branches.at[b, "bus1"]))
                at = next((e for e in ends if e in pcc), None)
                if at is not None:
                    return ImportCapacity(links, None, (
                        f"The grid connection at bus {at} also runs through {word} {b}, "
                        "which the connection limit (the grid import links' capacity) "
                        "does not count: connect the grid through the import link only, "
                        "or choose another site type."))
        sizes = [float(v) for v in table.loc[list(links), "p_nom"]]
        if not all(math.isfinite(v) for v in sizes):
            # A NaN would sum as 0 (pandas skips it): unreadable, never 0 MW.
            return ImportCapacity(links, None, CAP_UNREADABLE)
        rating = float(sum(sizes))
        if not rating > 0:
            return ImportCapacity(links, None, CAP_ZERO)
        limit_t, by_period = _import_limits(n, links)
    except _NonFinitePu:
        # A non-finite p_max_pu (GK A 46 T3): unreadable, never 0 or off the grid.
        return ImportCapacity(links, None, CAP_UNREADABLE)
    except Exception:                                    # noqa: BLE001 — refused, never the template's
        logger.exception("flow: import capacity read failed")
        return ImportCapacity(links, None, CAP_UNREADABLE)
    mw = max(by_period.values())
    return ImportCapacity(links, mw, rating_mw=rating, limit_t=limit_t,
                          by_period=None if None in by_period else by_period)


def with_network_import(body: dict, n=None, *, cap: ImportCapacity | None = None) -> dict:
    """``body`` with a weak-grid request's ``import_p_nom_mw`` taken from the
    network ``n`` (or an `import_capacity` already read, ``cap``), so an edit
    to the limit (Guided or Expert) is what the study runs; the template's
    value is only the Links' initial capacity. ImportCapacityError where the
    network fixes no limit (GK B C2, C3). Any other site type is unchanged.
    The frontend reads the same value from the flow's connection row
    (`useTemplateForm`, hubDesign/useHubData.ts)."""
    if body.get("archetype") != "weak_flexible":
        return body
    if cap is None:
        cap = import_capacity(n, body)
    if cap.study_refusal is not None:
        raise ImportCapacityError(cap.study_refusal)
    # The rating, which the pack writes back as the Links' p_nom (GK A 46 (a)).
    return {**body, "pack_overrides": {**(body.get("pack_overrides") or {}),
                                       "import_p_nom_mw": cap.rating_mw}}


def _pack_for(body: dict):
    from services.adequacy.eh_study_runner import _PACK_FACTORY, apply_pack_overrides

    factory = _PACK_FACTORY.get(body["archetype"]) or _PACK_FACTORY["strong_grid"]
    return apply_pack_overrides(factory(), body.get("pack_overrides"))


# ── Facts under the lock ────────────────────────────────────────────────────

def _connection(n, config, template: dict | None) -> tuple[ImportCapacity, set[str]]:
    """``(import capacity, connection Links)``: the import Links and their
    capacity as `import_capacity` reads them for the request readiness sends
    (the one selector the run takes too, GK B C1), plus the commercial
    config's PoC and export Links."""
    cap = import_capacity(n, _template_request(template, config))
    connection = set(cap.links)
    commercial = getattr(config, "commercial", None)
    if isinstance(commercial, dict):
        for key in ("poc_link", "export_link"):
            if commercial.get(key) and str(commercial[key]) in set(map(str, n.links.index)):
                connection.add(str(commercial[key]))
    return cap, connection


def section_for_component(n, config, project_dir: pathlib.Path | None,
                          component_class: str, entity: str) -> dict:
    """``{id, label, panel}``: the flow section a component belongs to, by the
    flow's own rule (`flow_sections.section_for`, with this project's
    connection Links). For a caller outside the flow (the chat edit card) that
    names the section an edit lands in. Read under the caller's lock."""
    template = read_template(project_dir) if project_dir is not None else None
    _cap, connection = _connection(n, config, template)
    return F.section_for(component_class, entity, frozenset(connection))


# The table of each asset class, and the size field a section list shows for it.
# The last column says whether the size is a stock (a Store) or a rate.
_ASSET_TABLES = (("Generator", "generators", "p_nom", False),
                 ("StorageUnit", "storage_units", "p_nom", False),
                 ("Store", "stores", "e_nom", True),
                 ("Link", "links", "p_nom", False))
# The most rows one section's list carries; the true total rides beside it.
HOLDS_CAP = 200
# Input series a component can carry, in the order section 6 lists them.
_PROFILE_FIELDS = ("p_set", "q_set", "p_max_pu", "p_min_pu", "e_max_pu", "e_min_pu",
                   "inflow", "marginal_cost", "efficiency")


def site_equipment_on(n, bus: str, links: set[str]) -> list[str]:
    """What else sits on a grid-side bus besides the import Links (``links``):
    loads, stores, storage, another Link, a Line or a Transformer. Empty: the
    bus is the grid's alone, so a generator on it is grid supply, never an
    asset of the site (GK A 33 S2). The one rule section 5's site assets and
    the report's sizing both read (issue template-e2e 20, GK A 40)."""
    found: list[str] = []
    for word, table in (("load", n.loads), ("store", n.stores),
                        ("storage unit", n.storage_units)):
        if not table.empty and "bus" in table.columns:
            found += [f"{word} {x}" for x in table.index[table["bus"].astype(str) == bus]]
    for word, table in (("link", n.links), ("line", n.lines), ("transformer", n.transformers)):
        if table.empty:
            continue
        # Every port: a multi-port Link can draw from the bus on bus2, bus3...
        ports = [c for c in table.columns if c.startswith("bus") and c[3:].isdigit()]
        ends = table[ports].astype(str).eq(bus).any(axis=1)
        found += [f"{word} {x}" for x in table.index[ends]
                  if not (word == "link" and (str(x) in links or _export_only(n, str(x), bus)))]
    return found


def untied_poc_buses(n) -> set[str]:
    """The buses marked as the point of connection (``eh_poc``) that no Link
    reaches on any port. A generator there is the grid itself with no limit
    between: the report reads it as "unbounded" grid supply (SH 40's PCC
    rule, GK A 33 S2), and section 5 leaves it out of the site's assets. The
    one rule both read (issue template-e2e 61)."""
    from services.adequacy.archetypes import _poc_buses

    poc = _poc_buses(n)
    if not poc or n.links.empty:
        return poc
    ports = [c for c in n.links.columns if c.startswith("bus") and c[3:].isdigit()]
    reached = set(n.links[ports].astype(str).to_numpy().ravel())
    return poc - reached


def _export_only(n, link: str, bus: str) -> bool:
    """A Link that only delivers INTO ``bus``: an export to the grid, which
    carries no grid power into the site. ``bus`` is its ``bus1`` and on no
    other port, and it never reverses or draws: ``p_min_pu`` not below 0 and
    ``efficiency`` above 0, static and in their series (GK A 33). Called only
    for a Link that touches ``bus`` (`site_equipment_on`), so a Link with
    ``bus`` on no port never reaches the ``bus1`` test."""
    row = n.links.loc[link]
    ports = [c for c in n.links.columns if c.startswith("bus") and c[3:].isdigit()]
    if str(row["bus1"]) != bus or any(
            str(row[c]) == bus for c in ports if c != "bus1"):
        return False
    for attr, ok in (("p_min_pu", lambda v: v >= 0), ("efficiency", lambda v: v > 0)):
        values = [float(row.get(attr, 0.0 if attr == "p_min_pu" else 1.0))]
        series = getattr(n.links_t, attr, None)
        if series is not None and link in series.columns:
            values += [float(series[link].min())]
        if not all(ok(v) for v in values):
            return False
    return True


def _site_assets(n, imports, connection) -> list[tuple[str, str]]:
    """``(class, name)`` of every asset of the site, in table order: the one
    set the asset count and section 5's list both come from. The supply behind
    the fence (a market Generator on an import Link's grid side) and the
    connection's own Links are the connection's, not assets of the site. A
    grid-side bus that also holds site equipment keeps its generators, as the
    report counts them (`site_equipment_on`). A generator at a point of
    connection no Link reaches is the grid itself (`untied_poc_buses`)."""
    links = set(imports)
    grid_side = {bus for bus in (str(n.links.at[i, "bus0"]) for i in imports if i in n.links.index)
                 if not site_equipment_on(n, bus, links)}
    # The grid itself at a point of connection no Link reaches, as the report
    # reads it (template-e2e 61); a slack there stays the site's.
    grid_itself: set[str] = set()
    untied = untied_poc_buses(n)
    if untied:
        from services.adequacy.eh_report import grid_candidates_on
        grid_itself = {g for bus in untied for g in grid_candidates_on(n, bus)}
    out: list[tuple[str, str]] = []
    for klass, table, _field, _stock in _ASSET_TABLES:
        df = getattr(n, table)
        for name in df.index:
            if klass == "Generator" and (str(df.at[name, "bus"]) in grid_side
                                         or str(name) in grid_itself):
                continue
            if klass == "Link" and str(name) in connection:
                continue
            out.append((klass, str(name)))
    return out


def _number(value) -> float | None:
    """A finite number, or None: a missing or non-finite value is never 0."""
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _size_unit(n, bus, *, stock: bool) -> str | None:
    """The unit of a size on ``bus``: MW (MWh for a stock) on an energy bus, MW_<carrier>
    (MWh_<carrier>) on a catalogued product bus counted in MWh (today NH3), t/h (t) on a tonne
    bus, None where the bus's unit is not known."""
    from services.process_products import bus_unit, is_product_bus

    try:
        unit = bus_unit(n, str(bus))
    except Exception:  # noqa: BLE001 — an unreadable bus has no known unit
        return None
    if unit in ("", "MWh"):
        # A catalogued product bus counted in MWh (NH3) names its product: MW_NH3, not an
        # electric MW. Only the unit word changes; the figure is MWh_NH3 per hour already.
        carrier = str(n.buses.at[str(bus), "carrier"]) if "carrier" in n.buses else ""
        suffix = f"_{carrier}" if unit == "MWh" and is_product_bus(n, str(bus)) else ""
        return f"MWh{suffix}" if stock else f"MW{suffix}"
    if unit == "t":
        return "t" if stock else "t/h"
    return None


try:
    from gridspine.drivers.process_chain import truthy as _engine_truthy
except ImportError:  # a build without gridspine: the fallback below
    _engine_truthy = None


def _fallback_truthy(v) -> bool:
    """The flag rule for a build WITHOUT gridspine only. The one rule is
    ``gridspine.drivers.process_chain.truthy``; a test pins the two to the same values."""
    if isinstance(v, str):
        return v.strip().lower() in ("true", "1", "1.0", "yes")
    return False if v is None or v != v else bool(v)


def _held(component: str, entity: str, *, carrier=None, field_name: str | None = None,
          value=None, unit: str | None = None, extendable=False, series: bool = False) -> dict:
    carrier = str(carrier) if carrier is not None and str(carrier) not in ("", "nan") else None
    return {"component": component, "entity": entity, "carrier": carrier, "field": field_name,
            "value": _number(value), "unit": unit,
            # The engine's own flag rule: 1.0 and "True" count, a blank (NaN) one does not.
            "extendable": (_engine_truthy or _fallback_truthy)(extendable),
            # Whether the value is read from a time series (a load's peak).
            "series": bool(series)}


def _pin_sizes(n, rows: list[dict]) -> None:
    """Set ``fixed_size`` on each section 5 asset row: the size an extendable asset's two
    bounds pin when both are finite and equal (an IPP's owned plant, template-e2e 14), else
    None. Display only, like the rest of the row: Guided reads "fixed at", not "sized by
    the study"."""
    tables = {klass: (table, fld) for klass, table, fld, _stock in _ASSET_TABLES}
    for row in rows:
        row["fixed_size"] = None
        if not row["extendable"] or row["component"] not in tables:
            continue
        table, fld = tables[row["component"]]
        df = getattr(n, table)
        lo, hi = (_number(df.at[row["entity"], f"{fld}_{b}"]) if f"{fld}_{b}" in df else None
                  for b in ("min", "max"))
        if lo is not None and hi is not None and abs(hi - lo) <= 1e-6 * max(1.0, abs(hi)):
            row["fixed_size"] = lo


def _peak(column) -> float | None:
    """The value of a series furthest from zero, sign kept: the peak of
    [-5, -1, -2] is -5. Where +5 and -5 tie, the positive one. None for a
    series with no finite value."""
    values = [x for x in (_number(v) for v in column) if x is not None]
    return max(values, key=lambda x: (abs(x), x)) if values else None


def _holds(n, carriers: list[str], site_assets: list[tuple[str, str]]
           ) -> tuple[dict[str, list[dict]], dict[str, int]]:
    """What sections 2, 4, 5 and 6 hold, one entry per row a Guided list shows,
    and how many each holds in all: a list stops at ``HOLDS_CAP`` rows, the
    total never does. Raw values only, the words are the frontend's. Display only: no state,
    count, blocker, verdict, acknowledgement or fingerprint reads it. An
    extendable asset carries the size as entered, never a solved one."""
    from services.process_products import is_helper_generator

    tables = {klass: (table, fld, stock) for klass, table, fld, stock in _ASSET_TABLES}
    assets = []
    for klass, name in site_assets[:HOLDS_CAP]:
        table, fld, stock = tables[klass]
        df = getattr(n, table)
        bus = df.at[name, "bus0" if klass == "Link" else "bus"]
        assets.append(_held(klass, name, carrier=df.at[name, "carrier"] if "carrier" in df else None,
                            field_name=fld, value=df.at[name, fld],
                            unit=_size_unit(n, bus, stock=stock),
                            extendable=df.at[name, f"{fld}_extendable"]))
        # Asset rows only: a Generator the model adds (slack, lost production, buy-in), not an asset of
        # the site (`process_products.is_helper_generator`). Display only, like the rest of the row.
        assets[-1]["helper"] = klass == "Generator" and is_helper_generator(n, name)
    series = n.loads_t.p_set
    loads = []
    for name in n.loads.index[:HOLDS_CAP]:
        # The peak of the load's series where it has one, else its fixed value.
        # A series with no values has no peak: null, not the unused fixed value.
        has_series = name in series.columns
        value = _peak(series[name]) if has_series else n.loads.at[name, "p_set"]
        loads.append(_held("Load", str(name), field_name="p_set", value=value, series=has_series,
                           unit=_size_unit(n, n.loads.at[name, "bus"], stock=False),
                           carrier=n.loads.at[name, "carrier"] if "carrier" in n.loads else None))
    profiles, profile_total = [], 0
    for klass, table in (("Load", "loads"), *((k, t) for k, t, _f, _u in _ASSET_TABLES)):
        frames = getattr(n, f"{table}_t")
        for fld in _PROFILE_FIELDS:
            frame = frames.get(fld) if hasattr(frames, "get") else None
            if frame is None:
                continue
            profile_total += len(frame.columns)
            # The attribute's name only, never the series' values.
            profiles += [_held(klass, str(name), field_name=fld)
                         for name in frame.columns[:max(0, HOLDS_CAP - len(profiles))]]
    from services.recipes import link_recipe

    # Section 2 holds the carriers, then each process's recipe (gap 03): the
    # recipe row owns the recipe, section 5's row of the same Link its size.
    recipes = []
    for klass, name in site_assets:
        r = link_recipe(n, name) if klass == "Link" else None
        if r is not None:
            recipes.append({**_held("Link", name, carrier=n.links.at[name, "carrier"]), "recipe": r})
    held_carriers = [_held("Carrier", c) for c in carriers[:HOLDS_CAP]]
    rows = {"carriers": held_carriers + recipes[:max(0, HOLDS_CAP - len(held_carriers))], "loads": loads,
            "assets": assets, "profiles": profiles}
    totals = {"carriers": len(carriers) + len(recipes), "loads": len(n.loads.index),
              "assets": len(site_assets), "profiles": profile_total}
    return rows, totals


def _gather(n, config, *, template: dict | None, cache_key: str,
            island: dict | None = None) -> _Facts:
    from services import dirty_state
    cap, connection = _connection(n, config, template)
    imports = list(cap.links)
    commercial = getattr(config, "commercial", None)
    # The supply behind the fence (a market Generator on an import Link's grid
    # side) is the connection's, not an asset of the site.
    site_assets = _site_assets(n, imports, connection)
    assets = len(site_assets)
    # The RP-01 rule (NaN, out of range and 0/0 all count as missing), so the
    # flow and the profile refusal agree on what "placed" means.
    placed = site_location.placed_buses(n)
    from services.profile_gen.readiness import supplied_profiles, unplaced_renewables
    from services.pypsa_service import PyPSAService

    supplied = supplied_profiles(PyPSAService.get_active_context(), [str(g) for g in n.generators.index])
    try:
        cfg_dict = asdict(config)
    except Exception:                                    # noqa: BLE001
        cfg_dict = {}
    cfg_hash = _hash(json.dumps(cfg_dict, sort_keys=True, default=str))
    revision = dirty_state.revision()
    voll = float(getattr(config, "voll", 0.0) or 0.0)
    copy = None
    if template is not None:
        key = _readiness_key(revision, voll, template, cfg_hash)
        with _readiness_cache_lock:
            hit = _readiness_cache.get(cache_key)
        if hit is None or hit[0] != key:
            from services.adequacy.eh_study import _private_copy

            copy = _private_copy(n)
    carriers = [str(c) for c in n.carriers.index] if len(n.carriers) else \
        sorted({str(b) for b in n.buses.get("carrier", []) if str(b)})
    holds, holds_total = _holds(n, carriers, site_assets)
    _pin_sizes(n, holds.get("assets", []))
    return _Facts(
        revision=revision, snapshots=len(n.snapshots), loads=len(n.loads),
        carriers=carriers,
        connection_links=sorted(connection), import_cap=cap,
        asset_count=assets, holds=holds, holds_total=holds_total,
        buses=len(n.buses), buses_placed=placed,
        renewables_unplaced=unplaced_renewables(n, supplied), voll=voll,
        ens_cap=getattr(config, "ens_cap_permyriad", None),
        commercial=commercial, finance=getattr(config, "finance", None),
        cfg_dict=cfg_dict, cfg_hash=cfg_hash, copy=copy,
        energization=_energization(n),
        run_defaults=run_assumptions(n, config, template, island),
        **_money_years(n))


def _energization(n) -> dict:
    """``{link: {by_period, not_flat}}`` of each scheduled Link
    (`energization.all_by_period`); {} where none is, or it can't be read."""
    from services.adequacy.energization import all_by_period

    try:
        return all_by_period(n)
    except Exception:                                    # noqa: BLE001 — display only
        logger.exception("flow: energization schedule read failed")
        return {}


def _money_years(n) -> dict:
    """``{money_years, hand_typed_costs}`` for `_Facts`: the asset costs' recorded
    money years (`reference_apply.money_years_in_use`) and the count of hand-typed
    cost fields, read under the preflight's lock. A failure reads as none: the item
    is advisory."""
    try:
        from services.library.reference_apply import hand_typed_cost_fields, money_years_in_use

        return {"money_years": money_years_in_use(n),
                "hand_typed_costs": len(hand_typed_cost_fields(n))}
    except Exception:                                    # noqa: BLE001 — advisory only
        logger.exception("flow: money years could not be read")
        return {}


def _readiness_key(revision: int, voll: float, template: dict, cfg_hash: str) -> tuple:
    """The eh_readiness cache key: network revision, VOLL, template hash and
    solver-config hash."""
    return (revision, voll, _hash(json.dumps(template, sort_keys=True, default=str)),
            cfg_hash)


# ── Sources ─────────────────────────────────────────────────────────────────

# Preflight warnings that the flow shows as a hint: nothing to fix or confirm unless the text applies (UX (68)).
HINT_CODES = frozenset({"profile_and_outage_modelled"})


def _validation_items(issues, connection_links: frozenset[str]) -> list[dict]:
    out = []
    # A line with r = x = 0 trips `line_x_invalid` and Stage 2's
    # `stage2_zero_impedance`: one problem, so one item. The reactance item
    # stays and also blocks the load flow's verdict (`_blocks_loadflow`).
    bad_x = {i.name for i in issues if i.code == "line_x_invalid"}
    for i in issues:
        if i.code == "stage2_zero_impedance" and i.name in bad_x:
            continue
        section = F.file_issue(i.code, i.component_class or "", i.name or "", connection_links)
        # Stage 2's own refusals are the load flow's items (W4b): they block its
        # verdict, not the optimisation's; /run still refuses on them.
        source = "loadflow" if i.code in STAGE2_CODES else "validation"
        # An aggregate count ("3 item(s)") names no element: no drawer can open it.
        counted = bool(re.fullmatch(r"\d+ item\(s\)", i.name or ""))
        severity = "info" if i.code in HINT_CODES else i.severity
        out.append(_item(i.code, severity, i.message, source, section,
                         component="" if counted else i.component_class or "",
                         entity="" if counted else i.name or "",
                         blocking=i.severity == "error", title=ISSUE_TITLES.get(i.code)))
        if i.code == "line_x_invalid" and any(
                j.code == "stage2_zero_impedance" and j.name == i.name for j in issues):
            out[-1]["_blocks_loadflow"] = True
    return out


def _study_start_items(body: dict, *, requested: bool = True) -> list[dict]:
    """The study start endpoint's own refusal (R1): `check_eh_study_start` on
    the Goal card's body. A refusal blocks Run when the Run requests the study
    (`requested`); otherwise it is listed, outside the scope, and blocks
    nothing. It files to section 8, the run request it refuses. Never waits on
    the network lock: a held lock raises `EhStudyLockBusy`, which the collector
    answers as `deferred`."""
    from fastapi import HTTPException

    from services.adequacy.eh_study_runner import (
        EhStudyRequest,
        check_eh_study_start,
    )
    from services.pypsa_service import PyPSAService

    try:
        check_eh_study_start(EhStudyRequest.model_validate(body),
                             solver_state=PyPSAService.get_solver_state(),
                             lock_blocking=False)
    except HTTPException as exc:
        if isinstance(exc.detail, dict) and exc.detail.get("code") == site_location.CODE:
            return []       # said once, by the project section's own run-gate item
        detail = exc.detail if isinstance(exc.detail, str) else (
            exc.detail.get("message") if isinstance(exc.detail, dict)
            and isinstance(exc.detail.get("message"), str) else json.dumps(exc.detail))
        # The VOLL refusal points at its field (template-e2e 06).
        fld = exc.detail.get("field", "") if isinstance(exc.detail, dict) else ""
        # A field refusal opens with the field's own label, so it is shown as is.
        text = detail if fld else f"The reliability study would not start: {detail}"
        return [_item("eh_study_refused", "error",
                      text, "eh_study",
                      "scenarios", fld=fld, blocking=requested)]
    return []


def _readiness(facts: _Facts, template: dict, cache_key: str) -> dict | Exception:
    """eh_readiness for the Site card's arguments, cached per readiness key."""
    key = _readiness_key(facts.revision, facts.voll, template, facts.cfg_hash)
    with _readiness_cache_lock:
        hit = _readiness_cache.get(cache_key)
    if hit is not None and hit[0] == key:
        return hit[1]
    from models.energy_hub import DEFAULT_EH_BUDGET_SOLVES
    from services.adequacy.eh_readiness import eh_readiness
    from services.adequacy.eh_study import readiness_refusal_classes

    try:
        # The network's import capacity, read as the run reads it (GK B C1):
        # one that can't be read, or is 0 or absent, is a refusal (C2, C3).
        body = with_network_import(_template_request(template, facts.cfg_dict),
                                   cap=facts.import_cap)
    except ImportCapacityError as exc:
        result = exc
        with _readiness_cache_lock:
            _readiness_cache[cache_key] = (key, result)
        return result
    try:
        # The Site card's request: archetype and pack overrides; stages and
        # DtC attribution left to the engine (`useHubReadiness`).
        result: dict | Exception = eh_readiness(
            facts.copy, _pack_for(body), budget_solves=DEFAULT_EH_BUDGET_SOLVES,
            stages=None, voll=facts.voll, dtc_attribution=None)
    except ValueError as exc:
        if not isinstance(exc, readiness_refusal_classes()):
            logger.exception("flow: eh_readiness failed")
            exc = RuntimeError("readiness could not be computed for this network")
        result = exc
    with _readiness_cache_lock:
        _readiness_cache[cache_key] = (key, result)
    return result


def readiness_warning_filing(text: str) -> tuple[str, str] | None:
    """``(code, section)`` for an eh_readiness warning sentence, or None."""
    return next(((code, section) for prefix, code, section in READINESS_WARNING_PREFIXES
                 if text.startswith(prefix)), None)


#: The two "no outage data" notes, one per section (see `_readiness_items`).
OUTAGE_ASSETS_CODE = "eh_outage_data_missing"
OUTAGE_CONNECTION_CODE = "eh_connection_outage_data_missing"
OUTAGE_NOTE_CODES = (OUTAGE_ASSETS_CODE, OUTAGE_CONNECTION_CODE)
#: LG-13c: units whose outage-rate basis every study refuses — their own note,
#: since "enter a rate" is the wrong fix when the basis is the problem.
OUTAGE_BASIS_CODE = "eh_outage_basis_refused"


def _readiness_items(r: dict | Exception, *, voll_noted: bool,
                     connection_links: frozenset[str] = frozenset()) -> list[dict]:
    if isinstance(r, Exception):
        # A typed refusal (or an internal failure) of the readiness preview:
        # one connection item, display-only; the study's own start refusal is
        # what blocks (`_study_start_items`).
        refused = isinstance(r, ValueError)
        return [_item("eh_readiness_refused" if refused else "eh_readiness_unavailable",
                      "error" if refused else "warning", str(r), "eh_readiness", "connection")]
    out: list[dict] = []
    archetype = r.get("archetype")
    imp = r.get("import") or {}
    if archetype != "off_grid" and not imp.get("links"):
        out.append(_item("eh_no_import_link", "warning",
                         "No grid connection was identified: tag the import Link "
                         "(eh_role grid_import) or the point-of-connection bus (eh_poc).",
                         "eh_readiness", "connection", fld="eh_role"))
    scr = r.get("scr") or {}
    if scr.get("status") not in (None, "ok", "not_required"):
        out.append(_item("eh_scr_not_established", "warning",
                         scr.get("note") or "The grid strength (SCR) at the point of "
                         "connection could not be established.", "eh_readiness",
                         "connection", component="Bus", fld="eh_sk_mva"))
    if not r.get("critical_buses") and not (r.get("dtc") or {}).get("critical_loads"):
        out.append(_item("eh_no_critical_load", "warning",
                         "No load is marked must-stay-on: tag the critical bus "
                         "(eh_critical).", "eh_readiness", "loads", component="Bus",
                         fld="eh_critical"))
    missing = (r.get("outage_units") or {}).get("missing") or []
    # A connection Link (the grid import, a tie) is the connection's, not an asset of the site
    # (`_site_assets`): its missing outage data is a section 3 note, the units' stay in section 5.
    # Each note has its own code: an acknowledgement is stored per (code, entity), and neither
    # note names an entity, so one shared code would let one stand in for the other.
    for section, code, noun, pick in (
            ("connection", OUTAGE_CONNECTION_CODE, "connection link", True),
            ("assets", OUTAGE_ASSETS_CODE, "unit", False)):
        rows = [m for m in missing if (str(m.get("name", "")) in connection_links) is pick]
        if rows:
            names = ", ".join(m.get("name", "") for m in rows[:5])
            more = f" and {len(rows) - 5} more" if len(rows) > 5 else ""
            out.append(_item(code, "warning",
                             f"{_count(len(rows), noun)} {'has' if len(rows) == 1 else 'have'} "
                             f"no outage data ({names}{more}).",
                             "eh_readiness", section, fld="outage_rate_value"))
    refused = (r.get("outage_units") or {}).get("basis_refused") or []
    if refused:
        from services.adequacy.occurrence import BASIS_REFUSAL_HINT, refused_list_text

        # The card caps the list; the total counts past the cap (GK A (63) N1).
        total = int((r.get("outage_units") or {}).get("basis_refused_total")
                    or len(refused))
        more = f"; and {total - 5} more" if total > 5 else ""
        out.append(_item(OUTAGE_BASIS_CODE, "warning",
                         f"{_count(total, 'unit')} "
                         f"{'has' if total == 1 else 'have'} an outage-rate "
                         f"basis no study reads ({refused_list_text(refused[:5])}"
                         f"{more}). {BASIS_REFUSAL_HINT}",
                         "eh_readiness", "assets", fld="outage_rate_basis"))
    for w in r.get("warnings") or []:
        text = str(w)
        filed = readiness_warning_filing(text)
        if filed is None:
            out.append(_item("eh_readiness_note", "warning", text, "eh_readiness", "readiness"))
            continue
        code, section = filed
        if code == "eh_voll_zero" and voll_noted:
            continue                      # the presence note already says it
        out.append(_item(code, "warning", text, "eh_readiness", section,
                         fld="voll" if code == "eh_voll_zero" else ""))
    return out


def _bind_items(facts: _Facts, db, org_id, project_dir: pathlib.Path, n) -> list[dict]:
    """The project's bind issues, re-checked read-only (`routers/projects.py`
    binds them at create and load; nothing here writes). Display-only: the
    solve's own refusals are what `/run` says."""
    from pydantic import ValidationError

    out: list[dict] = []

    def add(code: str, message: str, fld: str, severity: str = "error",
            source: str = "commercial") -> None:
        out.append(_item(code, severity, message, source, "commercial", fld=fld))

    if facts.commercial:
        try:
            from models.commercial import CommercialConfig
            from services.commercial import binding
            from services.commercial import participants as P

            parsed = CommercialConfig.model_validate(facts.commercial)
            try:
                binding.check_site_connection(n, parsed.poc_link, parsed.export_link,
                                              direction_only=True,
                                              group_members=parsed.group_members)
                if parsed.value_flows is not None:
                    vf = P.parse_value_flows(parsed.value_flows)
                    problems = P.value_flows_problems(vf, parsed, n)
                    if problems:
                        add("value_flows_invalid", "; ".join(problems), "value_flows")
            except binding.BindingRefusal as exc:
                add(exc.code, exc.message, "commercial")
            except P.ValueFlowsInvalid as exc:
                add(exc.code, str(exc), "value_flows")
        except ValidationError as exc:
            add("commercial_config_invalid", str(exc.errors()[0]["msg"]), "commercial")
        except Exception:                                # noqa: BLE001 — report, never a 500
            logger.exception("flow: commercial re-check failed")
            add("commercial_bind_failed", "the commercial settings could not be checked",
                "commercial", severity="warning")
    if facts.finance:
        try:
            from models.finance import FinanceInputs

            FinanceInputs.model_validate(facts.finance)
        except ValidationError as exc:
            add("finance_inputs_invalid", str(exc.errors()[0]["msg"]), "finance")
        except Exception:                                # noqa: BLE001
            logger.exception("flow: finance re-check failed")
            add("finance_bind_failed", "the finance inputs could not be checked", "finance",
                severity="warning")
    # Library pins and the tariff ref's inline copy. Not logged here (a GET is
    # polled; the load route logs them).
    try:
        from services.commercial.binding import tariff_ref_load_issue

        issue = tariff_ref_load_issue(facts.commercial) if facts.commercial else None
        if issue is not None:
            add(issue["code"], issue["message"], "import_tariff_ref", source="library")
    except Exception:                                    # noqa: BLE001
        logger.exception("flow: tariff ref re-check failed")
    if db is not None and org_id is not None:
        try:
            import uuid as _uuid

            from services.library import bundle_pins

            for issue in bundle_pins.check_pins(
                db, _uuid.UUID(str(org_id)), project_dir, config=facts.cfg_dict
            ):
                # A newer Library version, or a series served by its copy alone, is a
                # notice, not a fault (project-io 03).
                add(
                    issue.get("code", "library_pin_invalid"),
                    issue.get("message", ""),
                    issue.get("field") or "library",
                    source="library",
                    severity="warning"
                    if issue.get("code") in bundle_pins.NOTICE_CODES
                    else "error",
                )
        except Exception:  # noqa: BLE001
            logger.exception("flow: library pin re-check failed")
    return out


# Island rows have no editor of their own in section 5 yet (the Controls block
# is a later package); until then they open the island panel, Grid study ›
# Island, in place. Never the Expert Capacity bounds the section fallback gives.
_ISLAND_WORDS = ("island", "rocof", "ride-through")
_ISLAND_PANEL = "campusStudy"


def _ledger_panel(item: str, section: str | None) -> str | None:
    low = item.lower()
    if section == "assets" and any(w in low for w in _ISLAND_WORDS):
        return _ISLAND_PANEL
    return None


def ledger_section(item: str) -> str | None:
    """The section a template ledger row's `item` files to, or None."""
    low = item.lower()
    return next((s for words, s in _LEDGER_SECTIONS if any(w in low for w in words)), None)


def _humanise(item: str) -> str:
    """``fault_level`` → ``Fault level``; ``discount rate`` → ``Discount rate``."""
    text = item.replace("_", " ").strip()
    return text[:1].upper() + text[1:]


#: Ledger rows whose record names engineering keys, said in plain words for the
#: flow message: ``item -> (label or None, ((key text, plain words), …))``. The
#: ledger itself (the report's appendix, the acknowledgement) keeps the record.
_Q_OF_U, _Q_OF_U_WORDS = "Q(U)", "voltage-dependent reactive power"
_LEDGER_PLAIN: dict[str, tuple[str | None, tuple[tuple[str, str], ...]]] = {
    "point of connection": (None, ((" (p_max_pu 0)", ""),)),
    "battery inverter replacement": (None, ((" (inv_power_lifetime)", ""),)),
    "island sidecar": ("Island control set-up", (
        ("blocks on the plain unit names", "settings for each unit"), (_Q_OF_U, _Q_OF_U_WORDS))),
    "island unit data": ("Island unit settings", (
        (_Q_OF_U, _Q_OF_U_WORDS),
        ("tau_f", "frequency filter time"), ("i_max", "current limit"),
        ("k_gfm_min", "grid-forming current at least"), (", H ", ", inertia constant "),
        (" pu", " p.u."), ("pf ", "power factor "))),
    # The island panel's own word for RoCoF ("Rate of change (Hz/s)"); a test pins the two.
    "transition RoCoF limit": ("Rate-of-change limit during the transition", ()),
    "island rows": ("Island limits in the optimisation", ((" (island_constraints false)", ""),)),
    "unit commitment in planning": (None, ((" (process_uc auto)", ""),)),
    "discount rate": (None, (("discount_rate", "discount rate"),)),
    "tax": (None, ((" (pack eu_de)", ""),)),
}


#: The island-capability break-even's ledger item, as stored before and after
#: its rename (walkthrough asset-investment, improvement 3).
_ISLAND_BREAKEVEN_ITEMS = frozenset({"island break-even", "island-capability break-even"})


def _plain_words(item: str, shown: str) -> tuple[str | None, str]:
    """``(label, value)`` of a ledger row for the flow message: the row's plain
    label when it has one, and its value with the engineering keys in words."""
    label, swaps = _LEDGER_PLAIN.get(item, (None, ()))
    if item in _ISLAND_BREAKEVEN_ITEMS:
        # One name for one figure (UX 2 on #1692): a project created before
        # the rename stores the old item text; both read the current label.
        from services.finance.breakeven import LABEL
        label = LABEL
    for key, words in swaps:
        shown = shown.replace(key, words)
    return label, shown


def _count(n: int, noun: str) -> str:
    """``1 asset`` / ``9 assets``: a count with its noun in the right number."""
    return f"{n} {noun}" if n == 1 else f"{n} {noun}s"


def _shown(value) -> str:
    """A ledger value as the message shows it: a number at full precision and
    never in exponent form for an integral MW figure (``1500000``, ``0.85``)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return str(value if value is not None else "")
    return str(int(value)) if float(value).is_integer() else repr(float(value))


#: Plain words per effective stage status (DC chain 01). Done and skipped
#: stages are notes; the rest ask for a run.
_STAGE_WORDS = {
    "not_run": ("info", "not run yet."),
    "running": ("info", "running."),
    "done": ("info", "done."),
    "skipped": ("info", "skipped: {reason}."),
    "not_applicable": ("info", "does not apply."),
    "unreadable": ("warning", "its stored record cannot be read. Run it again."),
    "failed": ("warning", "failed: {reason}. Run it again."),
    "out_of_date": ("warning", "out of date: an input it used has changed. "
                    "Its results are kept. Run it again."),
}


def study_chain_items(project_dir, *, name: str | None = None,
                      cache_key: str | None = None) -> list[dict]:
    """One readiness row per study-chain stage once anything is stored, plus
    one warning naming what cannot be read; a store that cannot be read at
    all is that warning alone. The rows read ``study_chain.chain_state``
    with the probe the Expert route uses, so Guided and Expert show the same
    status and freshness. A project with nothing stored, or a store that
    cannot be read, is never probed, nor is one whose stored stages read no
    network (the flow is polled). They never block."""
    from services import study_chain
    from services.study_chain import marking

    stored = study_chain.stored_state(project_dir)
    if stored == "none":
        return []
    probe = (study_chain.stored_probe(project_dir, name, cache_key)
             if stored == "readable" and name and cache_key
             else study_chain.NetworkProbe())
    state = study_chain.chain_state(project_dir, probe)
    if not state["started"]:
        return []
    out: list[dict] = []
    if state["problems"]:
        out.append(_item("study_chain_unreadable", "warning",
                         "Study chain: part of the stored study cannot be read. "
                         "Run the affected steps again.",
                         "study_chain", "readiness", value="|".join(state["problems"])))
    if not state["readable"]:
        return out
    diagram = marking.open_diagram(name, cache_key) if name and cache_key else None
    for i, row in enumerate(marking.shown(project_dir, state["stages"], diagram), start=1):
        status = row["status"]
        severity, words = _STAGE_WORDS[status]
        reason = ((row["attempt"] or {}).get("reason")
                  or (row["record"] or {}).get("reason") or "")
        if row["state"]:  # a step the app does not track is not one the user forgot
            words = f"{row['state'][0].lower()}{row['state'][1:]}."
        elif (row["next_run"] or {}).get("text"):
            words = words.replace("Run it again.", row["next_run"]["text"])
        message = f"Study step {i}, {row['label']}: " + words.format(reason=reason)
        if row.get("applies") and row["covers"]:
            message += f" {row['covers']}"
        if row["freshness"] == "unknown":
            if probe.note:
                message += " Not yet checked against the current network."
            if state["ledger"]["note"]:
                message += " Not yet checked against the template's starting values."
        out.append(_item(f"study_chain_{row['stage']}", severity, message, "study_chain",
                         "readiness",
                         value=f"{status}|{row['freshness']}|{','.join(row['stale_because'])}"))
    return out


#: A ledger row that restates another assumed input (coherence 07): its item -> the item that owns the input.
_SAME_INPUT_AS_ROW = {"PoC and transformer losses": "import_efficiency"}


def _assumed_items(template: dict, cfg: dict | None = None) -> list[dict]:
    """The template's `assumed` ledger rows and energization: a default the user
    has not confirmed is a warning (design §3.2). The
    message says the row in plain words (``_plain_words``); the ledger's
    ``value`` keeps the engineering record and binds the acknowledgement. A row may name its own
    ``section`` (and ``component`` / ``entity`` / ``field`` / ``panel``); one
    that does not is filed by ``ledger_section(item)``. A row on a reliability
    goal field the project stores (``cfg``, W3b-R) is not raised: the stored
    value, not the template's, is the one the run uses."""
    from services.reliability_goal import STORED, effective_goal
    from services.study_chain.data_gaps import outage_rate_text

    goal = effective_goal(cfg or {}, template)
    stored = {k for k, v in goal.items() if v["source"] == STORED}
    out: list[dict] = []
    for row in template.get("ledger") or []:
        if not isinstance(row, dict) or row.get("source") != "assumed":
            continue
        if row.get("field") in stored:
            continue
        item = str(row.get("item") or "")
        if item in _SAME_INPUT_AS_ROW and any(
                r.get("item") == _SAME_INPUT_AS_ROW[item] and r.get("source") == "assumed"
                for r in template.get("ledger") or [] if isinstance(r, dict)):
            continue  # one input, one row (coherence 07): the other row says it
        value = row.get("value")
        unit = row.get("unit")
        shown = f"{_shown(value)} {unit}" if unit else _shown(value)
        # Easier to read; ``value`` below stays as stored, as it binds the acknowledgement.
        if row.get("field") == "outage_rate_value":
            shown = outage_rate_text(value) or shown
        elif row.get("field") == "mttr_hours" and isinstance(value, float):
            shown = f"{value:,.10g} {unit}" if unit else f"{value:,.10g}"
        plain_label, shown = _plain_words(item, shown)
        # "<label>: <value> <unit> (assumed): <hint>"; without a label the
        # item, humanised (checklist §6.9: no raw ids in the UI).
        label = str(row.get("label") or plain_label or _humanise(item))
        message = f"{label}: {shown} (assumed): confirm it or set your own."
        if row.get("problem"):
            # A limit that cannot be read (DC 40c R5 (b)): the scorecard's words, no value to confirm.
            message = f"{label}: {row['problem']}"
        section = row.get("section")
        card = row.get("card") if row.get("card") in S.CARD_BY_ID else None
        if section in F.INPUT_SECTIONS:
            # A row that names its own target (DC-02's rows): filed there, and
            # coded per item so two rows on one entity keep separate acks.
            out.append(_item(f"assumed_{item}", "warning", message, "template", section,
                             component=str(row.get("component") or ""),
                             entity=str(row.get("entity") or ""),
                             fld=str(row.get("field") or ""),
                             panel=row.get("panel"), value=str(value or "")))
            out[-1]["card"] = card
            continue
        filed = ledger_section(item) or "project"
        out.append(_item("assumed_default", "warning", message, "template",
                         filed, entity=item, panel=_ledger_panel(item, filed),
                         value=str(value or "")))
        out[-1]["card"] = card
    energ = [e for e in template.get("energization") or []
             if isinstance(e, dict) and e.get("source") == "assumed"]
    if energ:
        # The Connection limit rows show each period's value; this notice only says they are unconfirmed.
        value = json.dumps([[e.get("year"), e.get("available_import_mw")] for e in energ])
        out.append(_item("assumed_default", "warning",
                         "Connection limit per period (assumed): confirm it with the "
                         "network operator's offer.", "template",
                         "connection", entity="energization schedule", value=value))
    return out


#: The off-grid dispatch limits Guided shows as assumed while they are off
#: (owner RESERVE-SHOW-1; control-strategy walkthrough 03, asset-investment
#: walkthrough improvement 2): code, label (the Solver settings word, no unit),
#: the solver config fields, the value shown while off.
_DISPATCH_LIMITS = (
    ("assumed_operating_reserve", "Operating reserve",
     ("reserve_share_load", "reserve_share_pv", "reserve_share_wind"), "off"),
    ("assumed_min_renewable_fraction", "Minimum renewable fraction",
     ("min_renewable_fraction",), "none"),
)


def _dispatch_limit_items(cfg: dict | None) -> list[dict]:
    """An off-grid site's operating reserve and minimum renewable fraction, each
    an assumed warning while every one of its fields is off (0 or unset) in the
    solver config the solve reads. Never a blocker: off is a valid choice, and
    no default changes (RESERVE-SHOW-1). Gone once any field is set."""
    cfg = cfg or {}
    out: list[dict] = []
    for code, label, fields, off in _DISPATCH_LIMITS:
        if any(cfg.get(f) for f in fields):
            continue
        out.append(_item(code, "warning", f"{label}: {off} (assumed): confirm it or set your own.",
                         "flow", "scenarios", panel="simparams", fld=fields[0],
                         value=off))
    return out


def _run_default_items(rows: list[dict], template: dict | None) -> list[dict]:
    """The run's fallbacks (``run_assumptions``) as warnings, filed where the
    value is set: nothing the run assumes is silent (DECISION-GAPS-1). A
    field the template's ledger already raises is left to that row."""
    ledger = {(str(r.get("entity") or ""), str(r.get("field") or ""))
              for r in (template or {}).get("ledger") or []
              if isinstance(r, dict) and r.get("source") == "assumed" and r.get("field")}
    out: list[dict] = []
    for r in rows:
        if (r["entity"], r["field"]) in ledger:
            continue
        if r["key"] == "loads_off":
            # The user's own switch, not a fallback to confirm.
            out.append(_item("loads_switched_off", "warning",
                             f"{r['label']}: {r['shown']}. {r['reason'][0].upper()}{r['reason'][1:]}. "
                             "Switch a load on if it should count.", "run_defaults", r["section"],
                             component=r["component"], entity=r["entity"], fld=r["field"],
                             value=json.dumps(r["value"])))
            out[-1]["card"] = r["card"]
            continue
        out.append(_item(f"assumed_run_{r['key']}", "warning",
                         f"{r['label']}: {r['shown']} (assumed: {r['reason']}): "
                         "confirm it or set your own.", "run_defaults", r["section"],
                         component=r["component"], entity=r["entity"], fld=r["field"],
                         value=json.dumps(r["value"])))
        out[-1]["card"] = r["card"]
    return out


def _is_assumed(it: dict) -> bool:
    """An unconfirmed template default (the Assumptions card's rows)."""
    return it["severity"] == "warning" and it["code"].startswith("assumed_")


#: The ledger item that describes the point of connection itself.
_POC_ITEM = "point of connection"


def _unused_connection_defaults(items: list[dict], links: frozenset[str]) -> None:
    """Off-grid, section 3 is "not needed": the open point of connection's own
    defaults (its description, and the assumed rows on a connection link) carry
    no flow, so they stay listed but out of scope and count nowhere. Any other
    row there (a feeder's losses, a warning that is not a default) is untouched."""
    for it in items:
        if _is_assumed(it) and it["target"]["entity"] in links | {_POC_ITEM}:
            it["in_scope"] = False


def _money_year_items(facts: _Facts) -> list[dict]:
    """B9: asset costs in more than one money year. A Library reference is applied
    as-is in its own money year (no index is declared), so mixed years stay
    visible as one acknowledgeable warning in section 5, bound to the set of
    years: it re-raises when a year is added or removed. Display-only."""
    years = sorted(facts.money_years)
    if len(years) < 2:
        return []
    # The jump lands on the recorded field that carries the newest year.
    klass, asset, cost_field = facts.money_years[years[-1]][0]
    listed = ", ".join(str(y) for y in years)
    typed = facts.hand_typed_costs
    hand = (f" {typed} cost{'s' if typed != 1 else ''} typed by hand: money year not "
            "recorded." if typed else "")
    return [_item("asset_cost_money_years_mixed", "warning",
                  f"Asset costs use different money years ({listed}). The sizing does not adjust "
                  f"them for inflation. The investment case converts them if its {CURRENCY_YEAR} is "
                  f"set.{hand}", "flow", "assets", component=klass, entity=asset,
                  fld=cost_field, value=years)]


def _presence(facts: _Facts, *, islanded: bool, study_requested: bool,
              loads_not_needed: bool = False, anchored: bool = False) -> list[dict]:
    """The presence rules (`PRESENCE_RULES`), display-only (kind c); the missing
    site location is the exception, a run gate shared with the server."""
    out: list[dict] = []

    def add(code: str, severity: str, message: str, **kw) -> None:
        out.append(_item(code, severity, message, "flow", PRESENCE_RULES[code][0],
                         title=ISSUE_TITLES.get(code), **kw))

    if site_location.is_missing(facts.buses, facts.buses_placed, anchored):
        # A run gate (TEMPLATE-GAPS-1 Q1 a): the server's start paths refuse it
        # with the same predicate (`services.site_location`), so the item is a
        # server verdict (kind a), said once, and blocks every run kind.
        out.append(_item(site_location.CODE, "error", site_location.MESSAGE,
                         "validation", PRESENCE_RULES[site_location.CODE][0],
                         title=ISSUE_TITLES.get(site_location.CODE),
                         fld="site_anchor", blocking=True))
        out[-1]["_blocks_loadflow"] = True
        out[-1]["_blocks_study"] = True
    elif facts.renewables_unplaced:
        by_bus: dict[str, list[str]] = {}
        for gen, bus in facts.renewables_unplaced:
            by_bus.setdefault(bus, []).append(gen)
        for bus, gens in by_bus.items():
            shown = ", ".join(gens[:3]) + (f" and {len(gens) - 3} more" if len(gens) > 3 else "")
            add("profile_location_missing", "warning",
                f"Bus {bus} has no location: a weather profile for {shown} needs to "
                "know where it is.", component="Bus", entity=bus, fld="x")
    if not islanded and not facts.connection_links:
        add("presence_connection", "error",
            "No grid connection: add the import Link (an off-grid template marks the "
            "connection not needed).",
            component="Link", fld="eh_role")
    if facts.loads == 0 and not loads_not_needed:
        add("presence_loads", "error", "The site has no load or product demand.",
            component="Load")
    if facts.asset_count == 0:
        add("presence_assets", "error",
            "No asset: add a generator, storage, store or conversion Link.")
    if study_requested and facts.voll <= 0:
        add("presence_voll", "error",
            "The reliability study needs a value of lost load (VOLL > 0) for its "
            "frontier and stress stages.", fld="voll")
    return out


# ── Scope (W4a) ─────────────────────────────────────────────────────────────

def _apply_scope(items: list[dict], scope: dict, *, study_requested: bool) -> None:
    """Tag each item with its card and whether the scope holds it. The
    sources already build an out-of-scope item as non-blocking
    (`_study_start_items(requested=…)`); `test_flow_scope` pins that no item
    with ``in_scope: false`` blocks."""
    for it in items:
        if it["source"] in ("eh_study", "eh_readiness", "run_defaults"):
            it["card"] = "reliability"
            it["in_scope"] = study_requested
        elif it["code"] in _BIND_CARD:
            it["card"] = _BIND_CARD[it["code"]]
            it["in_scope"] = S.selected(scope, it["card"])
        elif (it["source"] == "template" and it["card"] in _LEDGER_CARD_OPTION
              and it["target"]["component"] is None and it["target"]["field"] is None):
            option = _LEDGER_CARD_OPTION[it["card"]]
            it["in_scope"] = (study_requested if it["card"] == "reliability"
                              else S.selected(scope, it["card"], option))


# ── Acknowledgements ────────────────────────────────────────────────────────

def read_acks(project_dir: pathlib.Path) -> list[dict]:
    try:
        raw = json.loads((project_dir / ACKS_FILE).read_text("utf-8"))
    except (OSError, ValueError):
        return []
    acks = raw.get("acks") if isinstance(raw, dict) else None
    return [a for a in acks if isinstance(a, dict)] if isinstance(acks, list) else []


def _ack_hash(item: dict) -> str:
    return _hash(item["target"]["section"], item["code"], item["target"]["entity"] or "",
                 item["_value"])


def _apply_acks(items: list[dict], acks: list[dict]) -> None:
    held = {(a.get("code"), a.get("entity") or "", a.get("value_hash")) for a in acks}
    for it in items:
        if it["severity"] == "warning" and \
                (it["code"], it["target"]["entity"] or "", _ack_hash(it)) in held:
            it["acknowledged"] = True


def acknowledge(project_dir: pathlib.Path, items: list[dict], code: str,
                entity: str | None) -> dict:
    """Store an acknowledgement of the CURRENT item ``(code, entity)``.

    404 when no such item stands, 422 when it is an error (W3: only warnings
    can be acknowledged). Re-acknowledging replaces the stored hash."""
    from services.atomic_io import atomic_write_text

    entity = entity or ""
    match = [it for it in items if it["code"] == code and (it["target"]["entity"] or "") == entity]
    if not match:
        raise FlowAckError(404, "flow_item_unknown",
                           f"no flow item {code!r} for {entity or 'the project'!r}")
    if any(it["severity"] != "warning" for it in match):
        raise FlowAckError(422, "flow_ack_not_warning",
                           "only a warning can be acknowledged; fix an error instead")
    record = {"section": match[0]["target"]["section"], "code": code, "entity": entity,
              "value_hash": _ack_hash(match[0]),
              "at": datetime.now(UTC).isoformat(timespec="seconds")}
    with _acks_lock:
        acks = [a for a in read_acks(project_dir)
                if not (a.get("code") == code and (a.get("entity") or "") == entity)]
        acks.append(record)
        atomic_write_text(project_dir / ACKS_FILE,
                          json.dumps({"version": 1, "acks": acks}, indent=2, sort_keys=True)
                          + "\n")
    return record


def acknowledge_many(project_dir: pathlib.Path, items: list[dict],
                     pairs: list[tuple[str, str | None]]) -> list[dict]:
    """Acknowledge several CURRENT warnings in ONE write (the Assumptions card's
    "Keep all defaults"). Every pair is checked first, as in `acknowledge`:
    nothing is stored when one is unknown (404) or not a warning (422)."""
    from services.atomic_io import atomic_write_text

    records: list[dict] = []
    # A pair listed twice is stored once.
    wanted = {(code, entity or ""): None for code, entity in pairs}
    for code, ent in wanted:
        match = [it for it in items if it["code"] == code and (it["target"]["entity"] or "") == ent]
        if not match:
            raise FlowAckError(404, "flow_item_unknown",
                               f"no flow item {code} for {ent or 'the project'}")
        if any(it["severity"] != "warning" for it in match):
            raise FlowAckError(422, "flow_ack_not_warning",
                               "only a warning can be acknowledged; fix an error instead")
        records.append({"section": match[0]["target"]["section"], "code": code, "entity": ent,
                        "value_hash": _ack_hash(match[0]),
                        "at": datetime.now(UTC).isoformat(timespec="seconds")})
    keys = {(r["code"], r["entity"]) for r in records}
    with _acks_lock:
        acks = [a for a in read_acks(project_dir)
                if (a.get("code"), a.get("entity") or "") not in keys]
        acks.extend(records)
        atomic_write_text(project_dir / ACKS_FILE,
                          json.dumps({"version": 1, "acks": acks}, indent=2, sort_keys=True)
                          + "\n")
    return records


# ── Results freshness ───────────────────────────────────────────────────────

def _verdict_word(verdict) -> str:
    """A run kind's verdict in the flow's words: an uncompared verdict is its own word, never fresh (#1170)."""
    return verdict.state if verdict.state in ("fresh", "stale") else "uncompared"


def _run_states(*, solving: bool) -> dict[str, str]:
    """Each run kind's freshness: running and not_run from the run records, the rest from the run's verdict on
    the provenance graph (`provenance_graph.runs`, slice 04), read once and cached on the edit counter (the header
    polls this). The load flow's verdict carries the dispatch it read through the graph (W4b, S4)."""
    from services import study_state
    from services.provenance_graph import runs

    read = runs.read(cached=True)
    verdicts = runs.results_verdicts(read)
    from services import study_solve

    study_solve_held = study_solve.fallback() is not None  # the study's own solve is the latest run
    no_results = read.dispatch == "none" and not study_solve_held  # an edit cleared them, or nothing ran
    if study_state.running_study() is not None:
        study = "running"
    elif not read.study_done:
        study = "not_run"
    else:
        study = _verdict_word(verdicts["study"])
    return {
        "optimisation": "running" if solving else "not_run" if no_results
        else "fresh" if study_solve_held else _verdict_word(verdicts["optimisation"]),
        "study": study,
        "loadflow": "running" if solving else "not_run" if no_results or not read.loadflow_ran
        else _verdict_word(verdicts["loadflow"]),
    }


def _freshness(states: dict[str, str], *, running: bool) -> str:
    """The one `freshness` word: the optimisation's and the study's, the worst first."""
    if running:
        return "running"
    kinds = (states["optimisation"], states["study"])
    return next((w for w in ("stale", "uncompared", "fresh") if w in kinds), "not_run")


def _freshness_by_kind(states: dict[str, str], *, has_study: bool) -> dict[str, str | None]:
    """One freshness per run kind (integration-sensitivities §3, S4), beside
    the one `freshness` word: the study's is null for a project with no study.
    Never feeds `run_ready`."""
    return {**states, "study": states["study"] if has_study else None}


def _loadflow_requested(facts) -> bool:
    """The Run requests the load flow exactly when What the Run computes › Load
    flow is on: the sub-option `run_ac_pf_after_lopf` owns (flow_scope.OWNED).
    A deferred preflight read no config; the stored one answers."""
    if facts is not None:
        return bool(facts.cfg_dict.get("run_ac_pf_after_lopf"))
    from services.pypsa_service import PyPSAService

    cfg = PyPSAService.get_solver_state().get("solver_config")
    return bool(getattr(cfg, "run_ac_pf_after_lopf", False))


# ── The collector ───────────────────────────────────────────────────────────

def _summary(section: str, facts: _Facts) -> str | None:
    if section == "project":
        # A time step, never an unqualified "snapshot" (CONTEXT.md).
        return _count(facts.snapshots, "time step")
    if section == "carriers":
        return ", ".join(facts.carriers[:6]) or None
    if section == "connection":
        if not facts.connection_links:
            return None
        # Names as a person reads them, never the engine id (UX 2 on #1688), the same way Guided's Site card does.
        from services.run_actions import _display_name

        cap = facts.import_cap
        # An off-grid tie in te 18's words, never "0 MW" (template-e2e 51).
        mw = (f", {OFF_GRID_WORDS}" if cap.off_grid
              else f", {cap.mw:g} MW" if cap.mw is not None else "")
        return ", ".join(_display_name(x) for x in facts.connection_links[:3]) + mw
    if section == "loads":
        return _count(facts.loads, "load")
    if section == "assets":
        return _count(facts.asset_count, "asset")
    return None


def _strip(it: dict) -> dict:
    return {k: v for k, v in it.items() if not k.startswith("_")}


def _pointer(row_label: str, it: dict) -> dict:
    """The Run's blocker or a note: "<section>: <title> (<entity>)" when the
    check has a plain title, else the section and the item's own message. The
    item's message, the detail a user fixes from, rides along as ``detail``."""
    title, entity = it.get("title"), it["target"].get("entity")
    text = f"{title} ({entity})" if title and entity else title or it["message"]
    return {"section": it["target"]["section"], "message": f"{row_label}: {text}",
            "detail": it["message"], "code": it["code"], "target": it["target"]}


def project_flow(project_dir: pathlib.Path, *, cache_key: str, db=None,
                 org_id=None, name: str | None = None) -> dict:
    """The flow payload for the open project at ``project_dir``:
    ``{sections, run_ready, run_blocker, run_request, verdicts, notes, deferred,
    deferred_reason}``.

    The caller has checked that ``project_dir`` IS the active project (the
    validator reads the foreground network). ``cache_key`` keys the
    eh_readiness cache (the registry key). ``name`` is the project's name,
    which the study-chain rows' network compare checks the context against."""
    payload, _items = _collect(project_dir, cache_key=cache_key, db=db, org_id=org_id,
                               name=name)
    return payload


def _collect(project_dir: pathlib.Path, *, cache_key: str, db=None,
             org_id=None, name: str | None = None) -> tuple[dict, list[dict]]:
    from routers.simulation import _solver_in_flight, preflight_validate
    from services import study_state
    from services.pypsa_service import PyPSAService

    from services.adequacy.grid_limits import with_user_limits

    # The user's own grid-readiness limits (DC 03 slice 6) stand in for the
    # ledger rows they set, and their hash joins the readiness key.
    template = with_user_limits(read_template(project_dir), project_dir)
    scope = S.read_scope(project_dir, template)
    from services.adequacy.island_config import project_island
    try:
        island = project_island(project_dir)
    except ValueError:  # the settings' own readiness row says what is wrong
        island = None
    deferred, issues, facts = preflight_validate(
        lambda n, cfg: _gather(n, cfg, template=template, cache_key=cache_key, island=island))
    # The stored goal's site type (W3b-R) rides on the config the preflight read.
    if template is not None:
        from services.reliability_goal import stored_config
        body = _template_request(template, facts.cfg_dict if facts is not None
                                 else stored_config(project_dir))
    else:
        body = None
    islanded = body is not None and body["archetype"] == "off_grid"
    # A generation-only template whose network has no Load (the IPP plant): nothing to make
    # adequate, so loads are not needed and the Run requests no reliability study. Keyed on
    # the network as well as the project's own template meta, so a Load added later brings
    # the loads rules and the study back. The scope (W4a) decides the study; this
    # rule keeps a load-less plant's loads not needed and its study items unbuilt.
    loads_not_needed = (template is not None and bool(template.get("generation_only"))
                        and facts is not None and facts.loads == 0)
    if loads_not_needed:
        # Reliability is not offered on such a plant (flow_scope's no-load rule).
        scope = S.read_scope(project_dir, template, no_load=True)
    # What the one Run does (design §3.3, W4): the optimisation always; the
    # reliability study too for a project made from an EH template (the
    # hub-design Guided flow) whose scope selects Reliability › goal & study
    # (W4a), unless it has nothing to make adequate. Its VOLL is noted for
    # exactly those projects; its refusal is checked for every EH project with
    # loads and kept, out of scope, when not requested.
    study_requested = (template is not None
                       and S.selected(scope, "reliability", "goal_study")
                       and not loads_not_needed)
    study_items: list[dict] = []
    if deferred is None and body is not None and not loads_not_needed:
        from services.adequacy.eh_study_runner import EhStudyLockBusy

        try:
            study_items = _study_start_items(body, requested=study_requested)
        except EhStudyLockBusy:
            # The lock was taken between the preflight's span and this one: the
            # same answer as the preflight's own gate 3. A study the Run does
            # not request has nothing to wait for.
            if study_requested:
                deferred = {"deferred_reason": _LOCK_BUSY_REASON}
        if (facts is not None and body["archetype"] == "weak_flexible"
                and facts.import_cap.study_refusal is not None):
            # template-e2e 02 (GK B C2, C3): a weak-grid study runs on the
            # network's connection limit; one it can't read, 0 or no import
            # Link blocks the study, in plain words, on the connection row.
            study_items.append(_item(
                "eh_connection_limit", "error", facts.import_cap.study_refusal, "eh_study",
                "connection", component="Link", fld="p_nom", blocking=study_requested))
    n = PyPSAService.get_network()
    # A solve (/run or /run_ac_pf) is what runs the optimisation and the load
    # flow; `running` also counts a study, as the one `freshness` word does.
    solving = _solver_in_flight()
    running = solving or study_state.running_study() is not None
    states = _run_states(solving=solving)
    freshness = _freshness(states, running=running)
    by_kind = _freshness_by_kind(states, has_study=body is not None)
    from services.provenance_graph import runs

    # Out of date although nobody changed an input: the Results page then says so (`solve_rules`).
    rules_only = ({"only_rules_changed": True}
                  if by_kind["optimisation"] == "stale" and runs.only_rules_changed() else {})
    # The frequency cuts the results rest on, when they are not known to be this site's (`cut_origin`).
    from services.solver import cut_origin

    notes = cut_origin.results_notes(PyPSAService.get_active_context())
    cuts_said = {"frequency_cuts_notes": notes} if notes else {}
    loadflow_requested = _loadflow_requested(facts)

    run_request = {"optimisation": True, "study": study_requested,
                   "loadflow": loadflow_requested}

    if deferred is not None:
        sections = [{"section": s, "label": F.SECTION_LABELS[s],
                     "state": "unknown" if s in F.INPUT_SECTIONS else None,
                     "required": s in F.INPUT_SECTIONS, "items": [], "summary": None,
                     **({"freshness": freshness, "freshness_by_kind": by_kind, **rules_only, **cuts_said}
                        if s == "results" else {})}
                    for s in F.SECTION_IDS]
        reason = deferred.get("deferred_reason") or "validation deferred"
        held = {"section": "readiness", "message": reason,
                "target": {"section": "readiness", "panel": "issues", "component": None,
                           "entity": None, "field": None}}
        not_ready = {"ready": False, "blocker": held}
        return ({"sections": sections, "run_ready": False, "run_blocker": held,
                 "run_request": run_request,
                 "verdicts": {"optimisation": not_ready,
                              "study": not_ready if study_requested else None,
                              "loadflow": not_ready if loadflow_requested else None},
                 "run_verdict": not_ready,
                 "notes": [], "scope": scope, "deferred": True,
                 "deferred_reason": reason}, [])

    items: list[dict] = []
    presence = _presence(facts, islanded=islanded, study_requested=study_requested,
                         loads_not_needed=loads_not_needed,
                         anchored=site_location.anchor_confirmed(project_dir))
    # The study's own VOLL refusal (blocking, same field) says it once.
    voll_refused = any(i["target"]["field"] == "voll" for i in study_items)
    if voll_refused:
        presence = [i for i in presence if i["code"] != "presence_voll"]
    items += presence
    items += _validation_items(issues, frozenset(facts.connection_links))
    items += _money_year_items(facts)
    if body is not None:
        items += study_items
        if not loads_not_needed:
            r = _readiness(facts, template, cache_key)
            items += _readiness_items(r, voll_noted=voll_refused or any(
                i["code"] == "presence_voll" for i in presence),
                connection_links=frozenset(facts.connection_links))
        items += _assumed_items(template, facts.cfg_dict)
        if islanded:
            items += _dispatch_limit_items(facts.cfg_dict)
        if not loads_not_needed:
            items += _run_default_items(facts.run_defaults, template)
    items += _bind_items(facts, db, org_id, project_dir, n)
    items += study_chain_items(project_dir, name=name, cache_key=cache_key)
    # Load flow and N-1 security are on exactly when their solver settings are.
    scope = S.apply_settings(scope, facts.cfg_dict)
    _apply_scope(items, scope, study_requested=study_requested)
    _apply_acks(items, read_acks(project_dir))
    needed = S.needed_sections(scope)

    required = {s: True for s in F.INPUT_SECTIONS}
    required["profiles"] = facts.snapshots > 1
    required["commercial"] = bool(facts.commercial or facts.finance)

    rows: list[dict] = []
    for s in F.SECTION_IDS:
        mine = [it for it in items if it["target"]["section"] == s]
        row: dict[str, Any] = {"section": s, "label": F.SECTION_LABELS[s],
                               "items": [_strip(it) for it in mine],
                               "summary": _summary(s, facts)}
        if s == "connection":
            # The connection limit as the study takes it (`import_capacity`):
            # what the Site and Goal cards send, never re-summed on the client.
            # `mw` is the limit a person reads; `rating_mw` (the Links' p_nom)
            # is what the Site card sends as the weak-grid import cap, which
            # the study writes back as p_nom (template-e2e 51, GK A 46 (a)).
            row["connection_limit"] = {"mw": facts.import_cap.mw,
                                       "rating_mw": facts.import_cap.rating_mw,
                                       "refusal": facts.import_cap.refusal,
                                       "links": list(facts.import_cap.links)}
            if facts.import_cap.off_grid:
                # The note readiness shows, and why a weak-grid study can't
                # run: the server's words, never composed on the client.
                row["connection_limit"]["note"] = CAP_OFF_GRID
                row["connection_limit"]["study_refusal"] = CAP_OFF_GRID_STUDY
            if facts.energization:
                # template-e2e 02b: a staged template's energization schedule,
                # one MW per period ({min, max} for a period that varies), as
                # `PUT /flow/energization` writes it. A network without one
                # keeps #1626's single limit: no key.
                row["energization"] = [{"link": link, **v}
                                       for link, v in sorted(facts.energization.items())]
        if s in facts.holds:
            row["holds"] = facts.holds[s]
            row["holds_total"] = facts.holds_total[s]
        if s in F.INPUT_SECTIONS:
            # Only what the scope holds counts (W4a, §5.2).
            counted = [it for it in mine if it["in_scope"]]
            errors = any(it["severity"] == "error" for it in counted)
            blocking = any(it["blocking"] for it in counted)
            warnings = any(it["severity"] == "warning" and not it["acknowledged"]
                           for it in counted)
            if s not in needed and not blocking:
                state = "not_needed"
            elif (s == "connection" and islanded or s == "loads" and loads_not_needed) \
                    and not blocking:
                state = "not_needed"
            elif errors:
                state = "incomplete"
            elif warnings:
                state = "warning"
            else:
                state = "complete"
            row.update(state=state, required=required[s] and state != "not_needed")
            if state == "not_needed":
                if s == "connection" and islanded:
                    _unused_connection_defaults(mine, frozenset(facts.connection_links))
                    row["items"] = [_strip(it) for it in mine]
                row["summary"] = ("Not needed by the cards in scope" if s not in needed
                                  else "Generation-only: export through the POI in section 3"
                                  if s == "loads"
                                  else "Off-grid: no grid connection needed")
        else:
            row.update(state=None, required=False)
        rows.append(row)

    by_id = {r["section"]: r for r in rows}
    shown = [it for r in rows for it in r["items"] if it["in_scope"]]
    todo = sum(1 for it in shown if it["severity"] == "error")
    check = sum(1 for it in shown if it["severity"] == "warning" and not it["acknowledged"])
    by_id["readiness"]["summary"] = f"{todo} to do, {check} to check"
    by_id["results"]["freshness"] = freshness
    by_id["results"].update(freshness_by_kind=by_kind, **rules_only, **cuts_said)
    if by_kind["optimisation"] == "uncompared":
        from services.provenance_graph import runs

        if runs.read(cached=True).island_unrecorded:
            by_id["results"]["unchecked_reason"] = runs.ISLAND_UNRECORDED

    # Flow order: the rows are already in it. Islanded connection items are
    # still listed on their row but do not become notes.
    # One verdict per run kind, each from its own server check: the
    # optimisation from `validate_for_run`, the study from its start refusal,
    # the load flow from Stage 2's own refusals in `validate_for_run`.
    # `run_ready` is the AND over the kinds the Run requests (R1).
    also_loadflow = {(it["code"], it["target"]["entity"])
                     for it in items if it.get("_blocks_loadflow")}

    def first_blocking(sources: tuple[str, ...]) -> dict | None:
        return next((_pointer(r["label"], it) for r in rows for it in r["items"]
                     if it["blocking"] and it["in_scope"]
                     and (it["source"] in sources
                          or ("eh_study" in sources and it.get("_blocks_study"))
                          or ("loadflow" in sources
                              and (it["code"], it["target"]["entity"]) in also_loadflow))),
                    None)

    opt_blocker = first_blocking(("validation",))
    study_blocker = first_blocking(("eh_study",))
    loadflow_blocker = first_blocking(("loadflow",))
    verdicts = {"optimisation": {"ready": opt_blocker is None, "blocker": opt_blocker},
                "study": ({"ready": study_blocker is None, "blocker": study_blocker}
                          if study_requested else None),
                "loadflow": ({"ready": loadflow_blocker is None, "blocker": loadflow_blocker}
                             if loadflow_requested else None)}
    blocker = first_blocking(("validation",) + (("eh_study",) if study_requested else ())
                             + (("loadflow",) if loadflow_requested else ()))
    # What /run itself answers (the header's Run): the optimisation and, with
    # Load flow on, its Stage 2; never the study, which has its own start.
    lopf_blocker = first_blocking(("validation",) + (("loadflow",) if loadflow_requested
                                                     else ()))
    run_verdict = {"ready": lopf_blocker is None, "blocker": lopf_blocker}
    # Notes: every display-only gap (a non-blocking error, or a presence rule's
    # warning such as the missing site location) not yet acknowledged.
    notes = [_pointer(r["label"], it) for r in rows for it in r["items"]
             if not it["blocking"] and not it["acknowledged"] and it["in_scope"]
             and (it["severity"] == "error" or it["code"] in PRESENCE_RULES)
             and r.get("state") != "not_needed"]
    return ({"sections": rows, "run_ready": blocker is None, "run_blocker": blocker,
             "run_request": run_request, "verdicts": verdicts, "run_verdict": run_verdict,
             "notes": notes, "scope": scope, "deferred": False, "deferred_reason": None},
            items)


def acknowledge_item(project_dir: pathlib.Path, code: str, entity: str | None, *,
                     cache_key: str, db=None, org_id=None,
                     name: str | None = None) -> dict:
    """``POST …/flow/ack``: acknowledge a standing warning of the open project."""
    payload, items = _collect(project_dir, cache_key=cache_key, db=db, org_id=org_id,
                              name=name)
    if payload["deferred"]:
        raise FlowAckError(409, "flow_deferred",
                           payload["deferred_reason"] or "validation deferred")
    return acknowledge(project_dir, items, code, entity)


def acknowledge_items(project_dir: pathlib.Path, pairs: list[tuple[str, str | None]], *,
                      cache_key: str, db=None, org_id=None,
                      name: str | None = None) -> list[dict]:
    """``POST …/flow/ack-many``: acknowledge several standing warnings at once."""
    payload, items = _collect(project_dir, cache_key=cache_key, db=db, org_id=org_id,
                              name=name)
    if payload["deferred"]:
        raise FlowAckError(409, "flow_deferred",
                           payload["deferred_reason"] or "validation deferred")
    return acknowledge_many(project_dir, items, pairs)
