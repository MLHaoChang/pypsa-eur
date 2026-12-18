"""
The project's scope: which work cards, and which of their sub-options, the one
Run computes (project-workflow W4a; workspace-reconciliation §5.2,
modular-cards.md).

Six cards, each with at most three sub-options. The scope is stored per project
in ``flow_scope.json`` as ``{version, groups, options}``: ``groups`` the cards
switched on, ``options`` each card's chosen sub-options. A card switched off
keeps its sub-options, so switching it on again restores them (modular-cards
§2, "not lost"). The file travels with bundles, snapshots and forks
(``routers.projects._BUNDLE_FILES``).

A project with no ``flow_scope.json`` reads its template's preset
(``TEMPLATE_PRESETS``, keyed by ``eh_template.json``'s ``id``; the own site by
its ``site_type``), or the blank preset. A preset names the sub-options its
example intends; the ones not yet available are dropped from the effective
preset (a "not yet available" sub-option is never pre-selected) and are
listed as ``intended`` so the card can show them.

Availability (``AVAILABILITY``) follows modular-cards §1's last column. A
"per W0" entry is decided by W0's separability matrix
(``services/run_separability.MATRIX``, through ``MATRIX_KIND``): not yet
available until its kind's row says ``runnable_in_run`` (§11.1: a kind the
matrix lacks stays non-runnable). The static row for such an entry is the
reason shown while it is not yet available; the matrix flips the status.

Pure data plus the sidecar's read and write; ``flow_service`` reads it.
"""
from __future__ import annotations

import json
import os
import pathlib
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Final

from services import run_separability

SCOPE_FILE: Final = "flow_scope.json"
SCOPE_VERSION: Final = 1

AVAILABLE: Final = "available"
REQUIRED: Final = "required"            # always on; it cannot be deselected yet
NOT_YET: Final = "not_yet_available"


@dataclass(frozen=True)
class Card:
    id: str
    label: str
    options: tuple[tuple[str, str], ...]       # (id, label), at most three
    # A card that cannot be switched off yet, and why.
    locked_reason: str | None = None
    # The input sections whose blocks this card needs (§5.1).
    sections: tuple[str, ...] = ()
    # The section rows' chip (W3a), or None: Capacity is in every section and
    # Hand-off in none, so neither gets one.
    chip: str | None = None


# Reasons are UI text, shown under the option and in the 422s (UX gate on
# W4a): the user's words, no document or ticket references, no run-kind ids;
# `test_flow_scope` pins that. Sizing off needs the fixed-size run option
# (modular-cards §4).
_SIZING_OFF = "Always on for now: running on fixed sizes is still being built."
_SIZING_FIXED = "Dispatch on fixed sizes from the last capacity run."
_NOT_HERE = "It can't be run from here yet."

CARDS: Final[tuple[Card, ...]] = (
    Card("capacity", "Capacity expansion",
         (("sizing", "Asset sizing"), ("dispatch", "Dispatch & economics"),
          ("process_detail", "Process detail")),
         locked_reason="Can't be switched off yet: the other parts of the run need its "
                       "dispatch.",
         sections=("project", "carriers", "connection", "loads", "assets", "profiles",
                   "commercial", "scenarios")),
    Card("grid", "AC power flow & grid",
         (("load_flow", "Load flow"), ("grid_code", "Grid code & electrical design"),
          ("n1_sclopf", "N-1 security (SCLOPF)")),
         sections=("connection", "assets", "scenarios"), chip="Grid"),
    Card("control", "Control",
         (("presets", "Converter control presets"),
          ("island_checks", "Island, ride-through & load smoothing"),
          ("dynamics", "Frequency & dynamics")),
         sections=("assets", "scenarios"), chip="Control"),
    Card("reliability", "Reliability",
         (("goal_study", "Reliability goal & study"), ("stress", "Stress conditions & FMEA"),
          ("outage_screening", "Outage-data screening")),
         sections=("assets", "scenarios"), chip="Reliability"),
    Card("commercial", "Commercial & finance",
         (("tariffs", "Tariffs & bill"), ("contracts", "Contracts & PPAs"),
          ("investment_case", "Investment case & parties")),
         sections=("commercial",), chip="Commercial"),
    Card("handoff", "Hand-off",
         (("reports", "Reports"), ("exports", "Data exports"),
          ("specialist_packet", "Specialist packet")),
         locked_reason="Always on.",
         sections=()),
)
CARD_BY_ID: Final[dict[str, Card]] = {c.id: c for c in CARDS}

_NEEDS_TEMPLATE = "Needs an Energy Hub site: a project made from an example or your own site."
# A generation-only template whose network has no Load (the IPP plant, #485's
# rule in `flow_service`): the study has nothing to make adequate, so the Run
# never requests it and Reliability is not offered (UX gate).
_NO_LOAD = "No reliability verdict for this site type: it only generates and has no load. Check instead: net revenue, NPV and IRR."

# (card, option) → (status, reason). modular-cards §1, last column; "per W0"
# reads not yet available until W0 classifies it supported.
AVAILABILITY: Final[dict[tuple[str, str], tuple[str, str | None]]] = {
    ("capacity", "sizing"): (REQUIRED, _SIZING_OFF),
    ("capacity", "dispatch"): (REQUIRED, "Always part of the run."),
    ("capacity", "process_detail"): (NOT_YET, _NOT_HERE),
    ("grid", "load_flow"): (NOT_YET, _NOT_HERE),
    ("grid", "grid_code"): (AVAILABLE, None),
    ("grid", "n1_sclopf"): (NOT_YET, _NOT_HERE),
    ("control", "presets"): (AVAILABLE, None),
    ("control", "island_checks"): (NOT_YET, _NOT_HERE),
    ("control", "dynamics"): (NOT_YET, _NOT_HERE),
    ("reliability", "goal_study"): (AVAILABLE, None),
    ("reliability", "stress"): (AVAILABLE, None),
    ("reliability", "outage_screening"): (AVAILABLE, None),
    ("commercial", "tariffs"): (AVAILABLE, None),
    ("commercial", "contracts"): (AVAILABLE, None),
    ("commercial", "investment_case"): (NOT_YET, _NOT_HERE),
    ("handoff", "reports"): (AVAILABLE, None),
    ("handoff", "exports"): (AVAILABLE, None),
    ("handoff", "specialist_packet"): (AVAILABLE, None),
}

# The sub-options the separability matrix decides: (card, option) → the
# matrix's run kind. Investment case has no kind in the matrix yet, so it reads
# as unknown and stays not yet available until a row is added.
MATRIX_KIND: Final[dict[tuple[str, str], str]] = {
    ("capacity", "process_detail"): "process_detail",
    ("control", "island_checks"): "control_checks",
    ("control", "dynamics"): "dynamics",
    ("commercial", "investment_case"): "investment_case",
    ("capacity", "sizing"): "fixed_sizes",
    ("grid", "load_flow"): "loadflow",
    ("grid", "n1_sclopf"): "sclopf",
}

# Reliability runs the EH study pipeline, which needs the template's pack.
_TEMPLATE_ONLY: Final[frozenset[str]] = frozenset({"reliability"})


def option_status(card: str, option: str, *, has_template: bool, no_load: bool = False) -> tuple[str, str | None]:
    """``(status, reason)`` of a sub-option for this project."""
    status, reason = AVAILABILITY[(card, option)]
    kind = MATRIX_KIND.get((card, option))
    if kind is not None and run_separability.runnable(kind):
        status, reason = AVAILABLE, None
    if card in _TEMPLATE_ONLY and not has_template and status == AVAILABLE:
        return NOT_YET, _NEEDS_TEMPLATE
    if card in _TEMPLATE_ONLY and no_load and status == AVAILABLE:
        return NOT_YET, _NO_LOAD
    return status, reason


# ── Presets (GS-6, modular-cards §3) ────────────────────────────────────────
#
# What each example intends, card → sub-options. Load flow and N-1 security
# are the scope's own options mirroring the solver config (``OWNED``), so no
# preset names them. A not-yet-available sub-option stays here (it lights up when W0 clears it) and is dropped from
# the effective preset. Proposals for the template authors, aligned with the
# research mapping (FIVE-CARD-MODULARITY §3); not domain-reviewed defaults.

Preset = dict[str, tuple[str, ...]]

_CAPACITY = ("sizing", "dispatch")
_PROCESS = ("sizing", "dispatch", "process_detail")

_DATACENTER: Preset = {
    "capacity": _CAPACITY, "grid": ("grid_code",),
    "control": ("presets", "island_checks"), "reliability": ("goal_study", "stress"),
    "commercial": ("tariffs", "investment_case"), "handoff": ("reports",)}
_MICROGRID: Preset = {
    "capacity": _CAPACITY,
    "control": ("presets", "island_checks"),
    "reliability": ("goal_study", "stress", "outage_screening"),
    "commercial": ("tariffs", "investment_case"), "handoff": ("reports",)}
_H2_HUB: Preset = {
    "capacity": _PROCESS, "reliability": ("goal_study",),
    "commercial": ("tariffs", "contracts", "investment_case"), "handoff": ("reports",)}
_AMMONIA: Preset = {
    "capacity": _PROCESS, "reliability": ("goal_study",),
    "commercial": ("tariffs", "investment_case"), "handoff": ("reports",)}
# The IPP hybrid (#485): commercial-led; grid, reliability and control off by
# default (research §3, "IPP controls are off by default").
_IPP: Preset = {
    "capacity": _CAPACITY, "commercial": ("tariffs", "contracts", "investment_case"),
    "handoff": ("reports",)}
# The own site keeps today's reliability study (B1 requests it for every EH
# template). A hospital adds the stress conditions its template ships.
_OWN_SITE: Preset = {
    "capacity": _CAPACITY, "reliability": ("goal_study",),
    "commercial": ("tariffs", "investment_case"), "handoff": ("reports",)}
_HOSPITAL: Preset = {**_OWN_SITE, "reliability": ("goal_study", "stress")}
BLANK_PRESET: Final[Preset] = {
    "capacity": _CAPACITY, "commercial": ("tariffs",), "handoff": ("reports",)}
# The grid templates (study harness 51): a grid study, so the grid card with
# its load flow, which grid_only@1's setup switches on (SH15-PF-1); no EH
# reliability study or investment case.
_GRID: Preset = {**BLANK_PRESET, "grid": ("load_flow",)}
#: The grid templates. They ship no marker, so a project made from one reads
#: its preset from the template id its creation records (``preset_template``).
GRID_TEMPLATES: Final = ("3bus", "ieee14", "belgium", "ieee39")

TEMPLATE_PRESETS: Final[dict[str, Preset]] = {
    "eh_datacenter": _DATACENTER, "eh_datacenter_staged": _DATACENTER,
    "eh_microgrid": _MICROGRID, "eh_microgrid_staged": _MICROGRID,
    "eh_h2_hub": _H2_HUB, "eh_h2_hub_staged": _H2_HUB,
    "eh_ammonia_staged": _AMMONIA,
    # The concentrator (grid-to-process ticket 10): a process plant as the ammonia hub.
    "eh_concentrator_staged": _AMMONIA,
    "eh_ipp_hybrid": _IPP,
    **dict.fromkeys(GRID_TEMPLATES, _GRID),
}
# `eh_site` by its `site_type` (`project_templates/eh_site.SITE_TYPES`).
SITE_TYPE_PRESETS: Final[dict[str, Preset]] = {
    "industrial": _OWN_SITE, "commercial": _OWN_SITE, "hospital": _HOSPITAL,
    "campus": _OWN_SITE, "other": _OWN_SITE,
}


def preset_label(template: dict | None) -> str:
    """The example's name for "Reset to <name>'s cards"."""
    if template is None:
        return "a blank project"
    if template.get("id") == "eh_site":
        kind = str(template.get("site_type_label") or "").lower()
        return f"your own site ({kind})" if kind else "your own site"
    return str(template.get("name") or "the example")


def preset_for(template: dict | None) -> tuple[str, Preset]:
    """``(preset id, intended preset)`` for a project's template metadata."""
    if template is None:
        return "blank", BLANK_PRESET
    tid = str(template.get("id") or "")
    if tid == "eh_site":
        st = str(template.get("site_type") or "industrial")
        return f"eh_site:{st}", SITE_TYPE_PRESETS.get(st, _OWN_SITE)
    return (tid, TEMPLATE_PRESETS[tid]) if tid in TEMPLATE_PRESETS else ("eh_generic", _OWN_SITE)


def _recorded_grid_template(project_dir) -> dict | None:
    """``{"id": <grid template>}`` from the template id the project's
    ``metadata.json`` records (``routers.projects._finish_created_project``);
    None for any other id, none recorded (a project made before it was), or a
    file that cannot be read. Only the preset reads it: the project has no
    marker, so ``has_template`` stays False (issue 51)."""
    try:
        meta = json.loads((pathlib.Path(project_dir) / "metadata.json").read_text("utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    tid = meta.get("template_id") if isinstance(meta, dict) else None
    if tid not in GRID_TEMPLATES:
        return None
    from routers.projects import _TEMPLATE_DEFAULT_NAMES  # its "Reset to <name>" label
    return {"id": tid, "name": _TEMPLATE_DEFAULT_NAMES.get(tid, tid)}


def _preset_source(project_dir, template: dict | None) -> dict | None:
    if template is not None or project_dir is None:
        return template
    return _recorded_grid_template(project_dir)


def preset_template(project_dir) -> dict | None:
    """The template metadata a project's preset reads (``preset_for``): its
    marker (``template_marker.read_marker``), else a grid template's
    recorded id."""
    from services.template_marker import read_marker

    return _preset_source(project_dir, read_marker(project_dir))


def _storable(card: str, option: str, *, has_template: bool, no_load: bool = False) -> bool:
    """A sub-option the stored scope may hold: not one that is not yet
    available, nor one its solver setting decides."""
    return option_status(card, option, has_template=has_template, no_load=no_load)[0] in (AVAILABLE, REQUIRED)


def _required(card: str, *, has_template: bool, no_load: bool = False) -> list[str]:
    return [o for o, _ in CARD_BY_ID[card].options
            if option_status(card, o, has_template=has_template, no_load=no_load)[0] == REQUIRED]


def effective_preset(preset: Preset, *, has_template: bool, no_load: bool = False) -> dict:
    """The stored form of a preset: not-yet-available sub-options dropped,
    required ones and locked cards added."""
    groups, options = [], {}
    for card in CARDS:
        intended = preset.get(card.id, ())
        chosen = [o for o, _ in card.options
                  if (o in intended or o in _required(card.id, has_template=has_template, no_load=no_load))
                  and _storable(card.id, o, has_template=has_template, no_load=no_load)]
        options[card.id] = chosen
        if chosen and (card.id in preset or card.locked_reason):
            groups.append(card.id)
    return {"version": SCOPE_VERSION, "groups": groups, "options": options}


# ── The sidecar ─────────────────────────────────────────────────────────────

class ScopeError(ValueError):
    """A scope the store refuses: ``error_kind`` is the typed refusal."""

    def __init__(self, error_kind: str, message: str, blocker_code: str | None = None):
        super().__init__(message)
        self.error_kind = error_kind
        self.message = message
        self.blocker_code = blocker_code      # the validation code behind an option refusal


_write_lock = threading.Lock()


def _read_raw(project_dir: pathlib.Path) -> dict | None:
    try:
        raw = json.loads((project_dir / SCOPE_FILE).read_text("utf-8"))
    except (OSError, ValueError):
        return None
    return raw if isinstance(raw, dict) else None


def normalise(raw: dict, *, has_template: bool, no_load: bool = False) -> dict:
    """A stored scope read leniently: unknown ids dropped, not-yet-available
    and settings-driven sub-options dropped, required ones and locked cards put
    back. A stored
    file never fails the flow; ``validate`` is the strict check for writes."""
    groups_in = raw.get("groups") if isinstance(raw.get("groups"), list) else []
    opts_in = raw.get("options") if isinstance(raw.get("options"), dict) else {}
    groups, options = [], {}
    for card in CARDS:
        want = opts_in.get(card.id)
        want = want if isinstance(want, list) else []
        req = _required(card.id, has_template=has_template, no_load=no_load)
        options[card.id] = [o for o, _ in card.options
                            if (o in want or o in req)
                            and _storable(card.id, o, has_template=has_template, no_load=no_load)]
        if card.locked_reason or card.id in groups_in:
            groups.append(card.id)
    return {"version": SCOPE_VERSION, "groups": groups, "options": options}


def validate(raw: Any, *, has_template: bool, no_load: bool = False) -> dict:
    """The strict check for a write. Raises ``ScopeError``. A settings-driven
    sub-option may be sent (the component sends what it shows) and is not
    stored."""
    if not isinstance(raw, dict) or raw.get("version") != SCOPE_VERSION:
        raise ScopeError("flow_scope_invalid", f"a scope is {{version: {SCOPE_VERSION}, "
                         "groups: [...], options: {card: [...]}}")
    groups, options = raw.get("groups"), raw.get("options")
    if not isinstance(groups, list) or not isinstance(options, dict):
        raise ScopeError("flow_scope_invalid", "groups must be a list and options an object")
    for g in groups:
        if g not in CARD_BY_ID:
            raise ScopeError("flow_scope_unknown", f"unknown card {g!r}")
    for card_id, chosen in options.items():
        card = CARD_BY_ID.get(card_id)
        if card is None:
            raise ScopeError("flow_scope_unknown", f"unknown card {card_id!r}")
        if not isinstance(chosen, list):
            raise ScopeError("flow_scope_invalid", f"options.{card_id} must be a list")
        known = {o for o, _ in card.options}
        for o in chosen:
            if o not in known:
                raise ScopeError("flow_scope_unknown", f"unknown sub-option {card_id}.{o!r}")
            status, reason = option_status(card_id, o, has_template=has_template, no_load=no_load)
            if status == NOT_YET:
                raise ScopeError("flow_scope_unavailable",
                                 f"{card.label} › {dict(card.options)[o]} is not yet "
                                 f"available. {reason}")
    for card in CARDS:
        label = card.label
        if card.locked_reason and card.id not in groups:
            raise ScopeError("flow_scope_required", f"{label}: {card.locked_reason}")
        for o in _required(card.id, has_template=has_template, no_load=no_load):
            if o not in (options.get(card.id) or []):
                raise ScopeError("flow_scope_required",
                                 f"{label} › {dict(card.options)[o]}: "
                                 f"{option_status(card.id, o, has_template=has_template, no_load=no_load)[1]}")
    return normalise(raw, has_template=has_template, no_load=no_load)


def fixed_sizes_transition(sizing: bool, current: str) -> str | None:
    """The ``fixed_sizes`` value a scope write asks for, or None to leave it:
    sizing out of scope turns ``off`` into ``capacity_run`` (a source the user
    chose stays); sizing back in sets ``off``. Applied to the LIVE value under
    the solver-state lock, never to a snapshot."""
    if sizing:
        return "off" if current != "off" else None
    return "capacity_run" if current == "off" else None


def _flag_transition(wanted: bool, current: Any) -> bool | None:
    return wanted if wanted != bool(current) else None


@dataclass(frozen=True)
class Owned:
    """A sub-option the scope owns (W4b): it is on exactly when ``field`` of
    the solver config says so, and a scope write is the one editor of that
    on/off. ``kind`` is its separability row; the scope owns it only while that
    row is runnable."""

    card: str
    option: str
    field: str
    kind: str
    default: Any
    is_on: Callable[[Any], bool]
    transition: Callable[[bool, Any], Any]


OWNED: Final[tuple[Owned, ...]] = (
    Owned("capacity", "sizing", "fixed_sizes", "fixed_sizes", "off",
          lambda v: v == "off", fixed_sizes_transition),
    Owned("grid", "load_flow", "run_ac_pf_after_lopf", "loadflow", False,
          bool, _flag_transition),
    Owned("grid", "n1_sclopf", "sclopf", "sclopf", False, bool, _flag_transition),
)


def owned_active() -> list[Owned]:
    return [o for o in OWNED if run_separability.runnable(o.kind)]


def owned_wanted(scope: dict) -> dict[str, bool]:
    """``{config field: sub-option wanted}`` for every sub-option the scope owns."""
    return {o.field: o.card in scope["groups"] and o.option in (scope["options"].get(o.card) or ())
            for o in owned_active()}


def apply_settings(scope: dict, settings: dict | None) -> dict:
    """The scope with each sub-option it owns (``OWNED``) on exactly when its
    config field says so; a card holding one that is on is on. ``settings``
    None (not read, e.g. a deferred preflight): the stored scope is kept."""
    options = {k: list(v) for k, v in scope["options"].items()}
    groups = list(scope["groups"])
    if settings is not None:
        for own in owned_active():
            on = own.is_on(settings.get(own.field, own.default))
            # A switched-off card keeps its sub-options (modular-cards §2):
            # only a card that is on shows the option off when the config is.
            keep = own.card not in groups and not on
            options[own.card] = [o for o, _ in CARD_BY_ID[own.card].options
                                 if (o in options[own.card] and (o != own.option or keep))
                                 or (o == own.option and on)]
            if on and own.card not in groups:
                groups.append(own.card)
    order = [c.id for c in CARDS]
    return {**scope, "groups": sorted(groups, key=order.index), "options": options}


def read_scope(project_dir: pathlib.Path, template: dict | None,
               settings: dict | None = None, *, no_load: bool = False) -> dict:
    """The project's scope: ``{version, groups, options, source, preset_id}``.
    ``source`` is ``project`` (the stored file) or ``preset`` (none stored).
    ``settings``: the solver config, for the settings-driven sub-options."""
    has_template = template is not None
    preset_id, preset = preset_for(_preset_source(project_dir, template))
    raw = _read_raw(project_dir)
    if raw is None:
        scope = effective_preset(preset, has_template=has_template, no_load=no_load)
        source = "preset"
    else:
        scope = normalise(raw, has_template=has_template, no_load=no_load)
        source = "project"
    return apply_settings({**scope, "source": source, "preset_id": preset_id}, settings)


def write_scope(project_dir: pathlib.Path, raw: Any, template: dict | None,
                settings: dict | None = None, *, no_load: bool = False,
                store_owned: Callable[[dict[str, bool]], dict[str, Any]] | None = None) -> dict:
    """Check and store a scope atomically; returns what ``read_scope`` now reads.
    ``store_owned({field: wanted})`` applies each owned sub-option's transition
    (``OWNED``) to the live solver config, through the caller's own writer, and
    returns the values now in force."""
    from services.atomic_io import atomic_write_text

    scope = validate(raw, has_template=template is not None, no_load=no_load)
    with _write_lock:
        if store_owned is not None and owned_active():
            settings = {**(settings or {}), **store_owned(owned_wanted(scope))}
        atomic_write_text(project_dir / SCOPE_FILE,
                          json.dumps(scope, indent=2, sort_keys=True) + "\n")
    return read_scope(project_dir, template, settings, no_load=no_load)


def selected(scope: dict, card: str, option: str | None = None) -> bool:
    """A card is on when it is in ``groups`` with at least one sub-option."""
    if card not in scope.get("groups", ()):
        return False
    chosen = scope.get("options", {}).get(card) or []
    return bool(chosen) if option is None else option in chosen


def registry(template: dict | None, settings: dict | None = None, *,
             no_load: bool = False, project_dir: pathlib.Path | None = None) -> dict:
    """The cards as the scope component draws them, with this project's
    availability, the effective preset and what the preset intends.
    ``project_dir``: where a grid template's recorded id is read."""
    has_template = template is not None
    source = _preset_source(project_dir, template)
    preset_id, preset = preset_for(source)
    cards = []
    for card in CARDS:
        opts = []
        for o, label in card.options:
            status, reason = option_status(card.id, o, has_template=has_template, no_load=no_load)
            opts.append({"id": o, "label": label, "status": status, "reason": reason})
        locked = card.locked_reason
        cards.append({"id": card.id, "label": card.label, "options": opts,
                      "locked_reason": locked, "sections": list(card.sections),
                      "chip": card.chip,
                      "intended": list(preset.get(card.id, ()))})
    # ``no_load``: the generation-only plant's fact (template-e2e 27), so a reader
    # never infers it from an option's reason.
    return {"cards": cards, "preset_id": preset_id, "preset_label": preset_label(source),
            "preset": effective_preset(preset, has_template=has_template, no_load=no_load),
            "no_load": no_load}


def needed_sections(scope: dict) -> set[str]:
    """The input sections some card in scope needs (§5.2: a section none needs
    is ``not_needed``)."""
    return {s for card in CARDS if selected(scope, card.id) for s in card.sections}


def no_load_plant(template: dict | None, loads: int | None) -> bool:
    """#485's generation-only rule: the template says it only generates and
    the network has no Load (``loads`` None, not read: the template decides)."""
    return bool(template and template.get("generation_only")) and not loads


# template-e2e 11 (TE2E-11-PLAIN-1): the process hubs with no reliability
# verdict, the keys of `frontend/src/pages/hubDesign/noVerdict.tsx`
# CHECK_INSTEAD but the IPP plant, whose rule is the no-load one above
# (TE2E-27: a Load added brings its reliability back). Pinned by
# tests/test_report_no_verdict.py.
NO_VERDICT_TEMPLATES: Final[frozenset[str]] = frozenset(
    {"eh_h2_hub", "eh_h2_hub_staged", "eh_ammonia_staged"})


def no_verdict_site(template: dict | None) -> bool:
    """True for a site type with no reliability verdict (`NO_VERDICT_TEMPLATES`)."""
    return bool(template) and str(template.get("id") or "") in NO_VERDICT_TEMPLATES


def project_no_load(project_dir: str | os.PathLike, template: dict | None) -> bool:
    """#485's generation-only rule, as the flow and the report apply it: the
    template only generates and the network has no Load. The loaded network
    when the project is open, else the template alone (a created plant has no
    Load)."""
    from services import network_lengths
    from services.pypsa_service import PyPSAService

    if not (template and template.get("generation_only")):
        return False
    loads = None
    active = network_lengths.active_project_dir()
    if active is not None and os.path.realpath(active) == os.path.realpath(project_dir):
        try:
            loads = len(PyPSAService.get_network().loads)
        except Exception:                                # noqa: BLE001 — the template decides
            loads = None
    return no_load_plant(template, loads)
