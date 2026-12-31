"""
The grid-readiness scorecard (DC grid readiness 02): a red-flag screening of
a project against its connection's limits and a grid-code profile, before the
power-system architecture is fixed.

**Generic** (owner decision D2): one function for every project. A template
is an instantiation, never a special case: it reaches the scorecard only
through what it writes into the project, its ledger rows (``eh_template.json``
``ledger``, items ``connection_ramp``, ``oscillation``, ``import_efficiency``,
``fault_level``, ``lole_goal``), its island sidecar and the opt-in AI-training
envelope (DC 01, ``dc_load_profile.read_envelope``). A project with no ledger
row for a limit gets the generic placeholder below, marked assumed. The user's
own limit (``grid_limits``, the bundled ``grid_readiness_limits.json``) comes
before either, and the row's source says whose value it is.

**Advisory.** It reads files and a network copy, solves nothing, and feeds
neither ``validate_for_run`` nor the flow's ``run_ready`` (project workflow
R1-R4). A ``fail`` is a red flag to take to the network operator, never a
refusal.

Each row: ``{id, requirement, limit, unit, source, project_value, verdict,
assumed, note, section, target}``, ``verdict`` one of pass|warn|fail|unknown
and ``target`` the flow's ``{section, panel, component, entity, field}``. The
ramp, oscillation and SCR rows also carry ``setting`` ``{item, user, default}``:
the user's own limit (``grid_limits``) or None, and the value a reset returns
to (the template's ledger row, else the placeholder).

Rules (gatekeeper review of 02):

* a missing input gives ``unknown``, never ``pass``;
* a requirement only a dynamic study can show (the profile's
  ``dynamic_requirements``) is always ``unknown``, "needs an RMS study" (EMT
  where the code asks for it);
* ``assumed`` is true unless the limit's own tag is ``code`` (an extracted,
  unconfirmed limit counts as assumed) or the user set it with a source other
  than ``assumed``, or an input it rests on is assumed
  (an assumed fault level makes the SCR and voltage-change rows assumed);
* the envelope is IT-side at the PoC before any UPS/BESS smoothing, so the
  ramp, oscillation and voltage-change verdicts read "before mitigation".
"""
from __future__ import annotations

import functools
import json
import logging
import math
import re
import pathlib
from typing import Any

from services.adequacy.lole_verdict import STAGES_UNREADABLE, STUDY_UNREADABLE, read_stages, readable_report

logger = logging.getLogger(__name__)
try:
    from gridspine.drivers.process_chain import truthy as _truthy
except ImportError:  # a build without gridspine: the one pinned fallback, not a new copy
    from services.solver.process_uc import _fallback_truthy as _truthy

SCHEMA = 1
VERDICTS = ("pass", "warn", "fail", "unknown")

#: Placeholders for a project whose ledger carries no row for the limit
#: (a user-built network): the templates' own values. The ramp limit has
#: none: it is the study basis's poc_ramp (owner decision DC40C-RAMP (a)).
GENERIC_OSCILLATION_PCT = 1.0
#: The ramp row's words when the basis cannot be read, and when its ramp is the PQ profile's fallback.
RAMP_UNREADABLE = "The ramp limit could not be read: {}."
PQ_RAMP_LABEL = "PQ profile “{}”: not scaled to this connection"
#: A ramp the Connection limits saved before the study basis held it (R5 (b)): named until it is saved again.
RAMP_LEGACY = ("a limit of {:g} MW/min was saved in Connection limits before the study basis held it. "
               "Save it again there")
#: The same, as the flow's to-check item says it after its label (UX, #2889).
RAMP_LEGACY_FLOW = "a limit of {:g} MW/min was saved before the study basis held it. Save it again in Connection limits."
OSCILLATION_BAND_HZ = (0.1, 2.0)

#: The grid services (DC 04's ``SERVICES``) in words, for the panel and the report.
SERVICE_WORDS = {"grid_forming": "grid forming", "synthetic_inertia": "synthetic inertia",
                 "frequency_containment": "frequency containment",
                 "fast_frequency_response": "fast frequency response", "voltage_control": "voltage control"}


def _asset_names(names) -> str:
    """Asset ids as the app reads them (utils/displayName.ts), each in curly quotes."""
    from services.run_actions import _display_name

    return ", ".join(f"\u201c{_display_name(n)}\u201d" for n in names)


def _services_text(services) -> str:
    return ", ".join(SERVICE_WORDS.get(x, x) for x in services)


_FREQUENCY_SERVICES = ("grid_forming", "synthetic_inertia", "frequency_containment",
                       "fast_frequency_response")
#: What a template calls the load whose step the connection rows read; only the
#: data-centre templates have an AI-training load, every other template says "site load".
_LOAD_WORDS = {"eh_datacenter": "AI-training load", "eh_datacenter_staged": "AI-training load"}
_SITE_LOAD = "site load"
#: DC 05: a data-centre project names its load by the workload kind stored in
#: ``dc_load.spec.utilisation``, in the Workload select's words (frontend
#: ``UTILISATION_OPTIONS``, a test holds them equal) lowercased; no spec (or an
#: unreadable one) keeps the template's words. A flat load has no step of its
#: own, so it is just "load".
_KIND_WORDS = {"ai_training": "AI-training load", "inference": "inference load",
               "mixed": "mixed load", "flat": "load"}


def _load_words(inp) -> str:
    words = _LOAD_WORDS.get(inp.meta.get("id"), _SITE_LOAD)
    if words == _SITE_LOAD:
        return words
    raw = getattr(inp, "dc_spec", None)
    if raw is None:
        return words
    from models.flex_archetypes import DataCentreLoadSpec
    try:                       # the kind as the profile builder reads it (field and default)
        kind = DataCentreLoadSpec.model_validate(raw).utilisation
    except ValueError:         # unreadable spec: keep the template's words, claim no kind
        return words
    return _KIND_WORDS.get(kind, words)


def _load_words_key(inp) -> dict:
    """``load_words`` for the report, only where it changes the default wording,
    so an AI-training project's report keeps its evidence hash."""
    words = _load_words(inp)
    return {} if words == _LOAD_WORDS["eh_datacenter"] else {"load_words": words}


def _layout_key(inp) -> dict:
    """``dc_layout`` for the report (DC 14 S3, ``dc_layout.report``): the
    deployment-unit layout's class table, DUs in service per phase and the
    one-transformer-out sentence. Only when the marker has a layout, so a
    report without one keeps its evidence hash. Read by the scorecard's JSON
    and by ``reports.chapters.grid_readiness_payload``."""
    from services import dc_layout

    out = dc_layout.report(inp.meta.get("dc_load"))
    return {} if out is None else {"dc_layout": out}


def _before_mitigation(inp) -> str:
    cushion = "UPS or battery" if _load_words(inp) != _SITE_LOAD else "battery"
    return (f"the {_load_words(inp)} is read at the point of connection before any {cushion} "
            "smoothing, so the verdict is before mitigation, not final")
#: The island study's scenarios in words.
SCENARIO_WORDS = {"ups_bridged": "UPS-bridged", "seamless": "seamless", "planned": "planned"}
#: Who a dynamic requirement applies to, in words.
_APPLIES_WORDS = {"ibr": "the site's inverter-based units", "facility": "the site", "load": "the load"}
def _no_envelope(inp) -> str:
    if _load_words(inp) == _SITE_LOAD:
        return ("No load-step profile on this project, so the site load's ramp, swing and oscillation "
                "are not known")
    if _load_words(inp) != _LOAD_WORDS["eh_datacenter"]:
        return (f"No {_load_words(inp)} profile on this project, so its ramp, swing and oscillation "
                "are not known (a data-centre project created with a load profile has one)")
    return ("No AI-training load profile on this project, so its ramp, swing and oscillation "
            "are not known (a data-centre project created with the AI-training profile has one)")


def _target(section, component=None, entity=None, field=None, panel=None) -> dict:
    return {"section": section, "panel": panel, "component": component, "entity": entity,
            "field": field}


def _row(id_, requirement, *, limit, unit, source, project_value, verdict, assumed, note,
         section, target, rule=None) -> dict:
    assert verdict in VERDICTS, verdict
    row = {"id": id_, "requirement": requirement, "limit": limit, "unit": unit,
           "source": source, "project_value": project_value, "verdict": verdict,
           "assumed": bool(assumed), "note": note, "section": section, "target": target}
    if rule is not None:
        row["rule"] = dict(rule)
    return row


#: A row's declared rule (checked results S9): the project value is compared with the
#: row's own `limit` within the rule's own `tolerance`; a value that meets it passes,
#: any other value is `otherwise`. The rule holds no threshold of its own, so it
#: cannot drift from the limit shown. SCR's tolerance is 0, as the SCR gate compares
#: exactly, so the scorecard and the gate cannot split.
RULE_SCR = {"comparator": ">=", "otherwise": "warn", "tolerance": 0.0}
RULE_RAMP = {"comparator": "<=", "otherwise": "fail", "tolerance": 1e-9}
RULE_RVC = {"comparator": "<=", "otherwise": "warn", "tolerance": 1e-9}
#: The reactive exchange at the PoC against the band; the tolerance is the load flow's (``campus_compliance.Q_TOL``).
RULE_REACTIVE = {"comparator": "<=", "otherwise": "warn", "tolerance": 0.011}
#: The harmonic row's THD (or, with no THD limit, its worst order) against its limit. The verdict also reads
#: the per-order limits, which the row does not store as a scalar.
RULE_HARMONIC = {"comparator": "<=", "otherwise": "warn", "tolerance": 1e-9}
#: The flicker row's Pst (or, with no Pst limit, its Plt) against its limit. The verdict reads both.
RULE_FLICKER = {"comparator": "<=", "otherwise": "warn", "tolerance": 1e-9}
#: The unbalance row's u2 against its limit (DC grid readiness 12): a screening upper bound, so over it warns.
RULE_UNBALANCE = {"comparator": "<=", "otherwise": "warn", "tolerance": 1e-9}
#: The current-distortion row's TDD against its limit (DC-SURFACE-1). The verdict also reads the per-order
#: limits, which the row does not store as a scalar.
RULE_TDD = {"comparator": "<=", "otherwise": "warn", "tolerance": 1e-9}
#: The oscillation row's after-mitigation value only (the before verdict also
#: reads the band of concern, which is not a scalar): in band, ≤ the limit.
RULE_OSC = {"comparator": "<=", "otherwise": "fail", "tolerance": 1e-9}
#: A motor-start row's voltage change against the rapid-voltage-change limit (grid-to-process issue 18): a
#: screening estimate, so over it warns, as the rapid-voltage-change row.
RULE_MOTOR_START = {"comparator": "<=", "otherwise": "warn", "tolerance": 1e-9}
#: The P–V and Q–V margins at the PoC against their least margin (study harness issue 18): screening, so below
#: the limit warns and never fails.
RULE_PV = {"comparator": ">=", "otherwise": "warn", "tolerance": 1e-9}
RULE_QV = {"comparator": ">=", "otherwise": "warn", "tolerance": 1e-9}


def _judge(value: float, limit: float, rule: dict) -> str:
    """The verdict of a value against a limit under a declared rule and its tolerance."""
    c, tol = rule["comparator"], float(rule["tolerance"])
    if c == "<=":
        met = value <= limit + tol
    elif c == "<":
        met = value < limit
    elif c == ">=":
        met = value >= limit - tol
    else:
        raise ValueError(f"unknown comparator {c!r}")
    return "pass" if met else rule["otherwise"]


def _num(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError, OverflowError):
        return None
    return f if math.isfinite(f) else None


def _read_json(path: pathlib.Path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


# ── inputs ─────────────────────────────────────────────────────────────────


class _Inputs:
    """What the scorecard reads, gathered once."""

    #: Why the last campus study no longer answers for the project (``grid_readiness_for``); None: it does.
    campus_outdated: str | None = None

    @functools.cached_property
    def harmonic_units(self):
        """The site's harmonic sources, None without a network. Several rows read them, and a large network takes
        seconds to go through, so it is done once per answer."""
        try:
            from gridspine.ingest.harmonic_sources import harmonic_units
        except ImportError:  # pragma: no cover - build-shape branch; each row says what it needs first
            return None

        return None if self.n is None else harmonic_units(self.n, "PoC", ups=_ups_names(self.island_raw))

    @functools.cached_property
    def process_units(self):
        """The process units among them."""
        try:
            from gridspine.ingest.harmonic_sources import process_units
        except ImportError:  # pragma: no cover - build-shape branch; each row says what it needs first
            return None

        return None if self.n is None else process_units(self.n, self.harmonic_units)

    def __init__(self, project_dir, n, profile, profile_error, eh_study, study_edited,
                 study_corrected=False):
        from services.adequacy.site_peak import import_links

        self.dir = pathlib.Path(project_dir)
        self.n = n
        self.profile = profile
        self.profile_error = profile_error
        from services.template_marker import read_marker
        meta = read_marker(self.dir)
        self.meta = meta if isinstance(meta, dict) else {}
        self.ledger = {r["item"]: r for r in self.meta.get("ledger") or []
                       if isinstance(r, dict) and isinstance(r.get("item"), str)}
        from services.adequacy.grid_limits import read_limits
        # DC40C-RAMP (a): the ramp limit is the study basis's poc_ramp; ``ramp_problem`` names why it cannot be read.
        self.user_limits, self.basis_view, legacy = read_limits(self.dir)
        self.ramp_problem = (self.basis_view["problem"] if self.basis_view["basis"] is None
                             else RAMP_LEGACY.format(legacy) if legacy is not None else None)
        dc = self.meta.get("dc_load") if isinstance(self.meta.get("dc_load"), dict) else {}
        self.envelope = dc.get("envelope") if isinstance(dc.get("envelope"), dict) else None
        self.dc_spec = dc.get("spec") if isinstance(dc.get("spec"), dict) else None
        self.island_raw = _read_json(self.dir / "island_config.json")
        self.island, self.island_error = None, None
        if isinstance(self.island_raw, dict):
            from services.adequacy.island_config import ContractError, validate
            try:
                self.island = validate(self.island_raw)
            except ContractError as exc:
                self.island_error = str(exc)
        else:
            self.island_raw = None
        from services.solver.island import settled_study
        # A study stored before the "checked nothing" rule reads as one run today (GK A M1).
        from services.campus_electrical_service import island_study_outdated

        study = _read_json(self.dir / "campus_electrical" / "island_study.json")
        self.island_study = settled_study(study, refused=island_study_outdated(self.dir, study))
        self.eh_study = eh_study if isinstance(eh_study, dict) else None
        self.study_edited = study_edited
        self.study_corrected = study_corrected
        self.links = import_links(n) if n is not None else []
        self.connection_mw = (sum(float(n.links.at[l, "p_nom"]) for l in self.links)
                              if self.links else None)
        from services.project_settings import poc_xr
        # AS-17: the PoC X/R the project enters (metadata.json settings); None = assume fi.DEFAULT_XR.
        self.poc_xr = poc_xr(self.dir)

    def marking(self, item):
        """The limit's row: the user's own (``origin: user``) first, then the
        template's ledger row, else None (the caller's placeholder). The
        fault level's value lives on the bus, so the user's row for it keeps
        the ledger's value and entity and takes only the source and note."""
        row = self.template_marking(item)
        user = self.user_limits.get(item)
        if user is None:
            return row
        out = {**(self.ledger.get(item) or {}), "item": item, "source": user["source"],
               "note": user.get("note") or "", "origin": "user"}
        if user.get("value") is not None:
            out["value"] = user["value"]
        return out

    def template_marking(self, item):
        """The template's ledger row for ``item`` when it carries a value, else None."""
        row = self.ledger.get(item)
        return row if row is not None and _num(row.get("value")) is not None else None

    @property
    def link(self):
        return self.links[0] if self.links else None


def _profile_title(inp: _Inputs) -> str:
    """The grid code by its title (a project profile may have none: then its id)."""
    return str((inp.profile or {}).get("title") or (inp.profile or {}).get("name") or "the grid code")


def _marking_assumed(row: dict | None) -> bool:
    """A marking is assumed unless it is there and tagged ``code``, or the
    user set it from a source other than ``assumed``."""
    if row is None:
        return True
    if row.get("origin") == "user":
        return str(row.get("source")) == "assumed"
    return str(row.get("source")) != "code"


def _envelope_assumed(inp: _Inputs) -> bool:
    return str((inp.envelope or {}).get("source", "assumed")) != "code"


def _marking_source(row: dict) -> tuple[str, bool]:
    src = str(row.get("source") or "assumed")
    note = row.get("note") or ""
    if note.lower().startswith("assumed: "):
        note = note[len("assumed: "):]
    if row.get("origin") == "user":
        lead = "Your assumption" if src == "assumed" else f"Your value ({src})"
    else:
        lead = "Template assumption" if src == "assumed" else f"Template value ({src})"
    return (f"{lead}: {note}" if note else lead, _marking_assumed(row))


# ── rows ───────────────────────────────────────────────────────────────────


def _archetype(inp: _Inputs) -> str:
    """The project's site type as the study runs it (``flow_service._archetype``): a stored reliability goal
    first, then the template's recommendation."""
    from services.flow_service import _archetype as archetype

    return archetype(inp.meta or None, _read_json(inp.dir / "solver_config.json") or {})


def _scr_rows(inp: _Inputs) -> list[dict]:
    from services.adequacy.scr_gate import PASS_SCR, evaluate_network_scr_gate

    fault = inp.marking("fault_level")
    fault_assumed = _marking_assumed(fault)
    target = _target("connection", "Bus", (fault or {}).get("entity"), "eh_sk_mva")
    base = dict(limit=PASS_SCR, unit=None, rule=RULE_SCR,
                source=("Screening rule: an SCR of 3.0, the edge between moderate and strong grids; "
                        "assumed, not a grid-code value"),
                section="connection", target=target)
    if inp.n is None:
        return [_row("scr", "Short-circuit ratio at the connection point", project_value=None,
                     verdict="unknown", assumed=True, note="The project has no saved network",
                     **base)]
    arch = _arch_offer(inp)
    from services.dc_architecture import LABEL, behind_architecture
    behind = behind_architecture(inp.n, inp.island, arch[0] if arch else None)
    gates, status, payload, note = evaluate_network_scr_gate(inp.n, behind=behind)
    # A capped gate (not_established with a computed payload) still shows its figure.
    if payload is None or payload.get("min_scr") is None:
        from services.adequacy.scr_gate import unattributed_converters
        off = unattributed_converters(inp.n, behind)
        return [_row("scr", "Short-circuit ratio at the connection point", project_value=None,
                     verdict="unknown", assumed=True,
                     note=("No short-circuit level and inverter capacity at every point of connection, "
                           "so the SCR is not known: enter the fault level and, where the network has no "
                           "inverter-based generator or battery to derive it from (or has several points of "
                           "connection), the IBR capacity field of each point of connection's bus"
                           + (f". Converters on no point of connection's bus, so their point of connection is "
                              f"unknown: {', '.join(map(_display, off))}" if off else "")),
                     **base)]
    # GK A (walkthrough 05, GK A 31): the gate itself withholds a Pass when any
    # PoC's capacity is capped (stated below its converters, or a converter not
    # sized yet), for every caller. It reads unknown, not warn, so the verdict
    # stays the declared rule's wherever it is given (checked results S9: a
    # checker withholds unknown). A real SCR below 3.0 still warns.
    verdict = "unknown" if gates is None else _judge(float(payload["min_scr"]), PASS_SCR, RULE_SCR)
    extra = "; below it an EMT study is recommended" if gates is not None and gates.emt_recommended else ""
    low = next(r for r in payload["buses"] if r["bus"] == payload["min_bus"])
    label = LABEL[arch[0]] if arch else None
    capped = [r for r in payload["buses"] if r["bus"] in payload.get("capped_pocs", ())]
    others = "".join(f". At {r['bus']} (SCR {r['scr']:.4g}): {_capacity_words(r, label)}"
                     for r in capped if r is not low)
    return [_row("scr", "Short-circuit ratio at the connection point", project_value=round(payload["min_scr"], 3),
                 verdict=verdict, assumed=True,
                 note=(f"Lowest SCR, at {payload['min_bus']}: fault level over inverter-based capacity "
                       f"(MVA){extra}; " + ("fault level assumed" if fault_assumed
                                            else "fault level as entered")
                       + f". {_capacity_words(low, label)}{others}"),
                 **base)]


def _display(name: str) -> str:
    from services.run_actions import _display_name
    return _display_name(name)


def _stated_below(row: dict) -> bool:
    from services.adequacy.scr_gate import stated_below
    return stated_below(row)


def _unsized(row: dict) -> bool:
    from services.adequacy.scr_gate import unsized
    return unsized(row)


def _capacity_words(row: dict, architecture: str | None) -> str:
    """Where the SCR's inverter capacity comes from (DC grid-readiness walkthrough 05)."""
    mva, assets, derived = row["ibr_mva"], row.get("ibr_assets") or {}, row.get("ibr_derived_mva")
    solved = set(row.get("ibr_solved") or ())
    listed = ", ".join(f"{_display(k)} {v:.4g}" + (" (from the last solve)" if k in solved else "")
                       for k, v in assets.items() if v > 0) or "none sized"
    if row.get("ibr_source") == "stated":
        text = (f"Inverter capacity {mva:.4g} MVA, stated in the PoC bus's IBR capacity field; "
                "assumed unless you sourced it")
        if _stated_below(row):
            text += (f". It is below the converter-coupled assets the network now holds ({derived:.4g} MVA: "
                     f"{listed}): it predates them, so a Pass is not established; clear it to derive "
                     "the capacity from them")
    else:
        text = (f"Inverter capacity {mva:.4g} MVA, derived from the converter-coupled assets ({listed}), "
                "installed MW read as MVA (assumed)")
    if _unsized(row):
        text += (f"; not sized yet, counted 0: {', '.join(map(_display, row['ibr_unsized']))}, so a "
                 "Pass is not established before sizing")
    if row.get("ibr_excluded") and architecture:
        text += (f"; not counted: behind the {architecture} ({', '.join(map(_display, row['ibr_excluded']))}). "
                 "The architecture's own grid-facing converter is not in this figure")
    return text


def _in_hour_step(inp: _Inputs, period: str) -> tuple[float, str] | None:
    """The in-hour step above the hourly mean for the phase in service in
    ``period``, and its words for the note. The step is the training part's
    (DC 01's ``peak_note``): IT MW × (full share − training hourly mean) × PUE at
    design, times the training share of the stored kind (DC 05c): all of it for
    AI training (and any kind not listed here), ``workload_mix.training_share``
    for mixed, none modelled for inference and flat, whose hourly shape is the load. None without a readable spec.
    With the cooling plant on (DC 13, GK A S2-4) the PUE factor is the plant's peak
    hourly PUE with no storage dispatch for the phase in service, never the PUE at
    design or the annual PUE; ``dc_cooling_plant.CoolingPlantUnreadable`` when the
    plant's figures cannot be computed."""
    if not inp.dc_spec:
        return None
    from models.dc_compute_spec import WorkloadMixSpec
    from models.flex_archetypes import DataCentreLoadSpec
    from services.dc_load_profile import training_utilisation, workload

    try:
        spec = DataCentreLoadSpec.model_validate(inp.dc_spec)
    except ValueError as exc:
        if inp.dc_spec.get("cooling") is None:
            return None
        # A stored plant that does not validate is refused by name (S2-2), not
        # skipped: skipping would let the headroom read as met.
        from services.dc_cooling_plant import CoolingPlantUnreadable

        raise CoolingPlantUnreadable(
            f"dc_load: the stored data-centre spec with its cooling plant does not "
            f"validate ({exc.__class__.__name__})",
            "dc_load.cooling",
        ) from exc
    kind = spec.utilisation
    if kind in ("inference", "flat"):
        return 0.0, (f"the {_KIND_WORDS[kind]}: no in-hour step is modelled above the hourly mean "
                     "(its hourly shape is assumed)")
    # Mixed: the training share of the same mix the hourly shape blends. Any
    # other kind, AI training or one added later, keeps the full training step.
    share = (spec.workload_mix or WorkloadMixSpec()).training_share if kind == "mixed" else 1.0
    w = workload(spec)
    year = int(period) if period.isdigit() else None
    live = [p for p in spec.phases if year is None or p.cod.year <= year] or list(spec.phases)
    factor, plant_words = spec.pue_at_design, ""
    if spec.cooling is not None:
        from project_templates.eh_templates import _dc_timezone
        from services import dc_cooling_plant
        from services.dc_load_profile import _basis_snapshots

        phase = live[-1]
        index = next(i for i, p in enumerate(spec.phases) if p is phase)
        it, facility = dc_cooling_plant.no_storage_parts(
            spec, index, _basis_snapshots(spec), phase.it_mw, _dc_timezone(inp.meta.get("id")))
        factor = dc_cooling_plant.peak_pue(it, facility)
        plant_words = (f" (times the cooling plant's peak hourly PUE {factor:.3g}, with no "
                       "chilled-water storage)")
    mw = live[-1].it_mw * share * (w.full_share - training_utilisation(w)) * factor
    words = _KIND_WORDS.get(kind, "load")
    load = f"{words} (its {share:g} training share)" if kind == "mixed" else words
    return mw, (f"the in-hour step of the {load} is about {mw:.3g} MW above the hourly mean"
                f"{plant_words}, so headroom below that is a warning")


def _peak_rows(inp: _Inputs) -> list[dict]:
    from services.adequacy.site_peak import describe, peak_check, unset_periods

    loss = inp.marking("import_efficiency")
    target = _target("connection", "Link", inp.link, "eh_energization_mw")
    req = ("Load within the energized import (after its efficiency) plus firm gensets and batteries, "
           "hour by hour")
    if inp.n is None or not inp.links:
        return [_row("energization_peak", req, limit=None, unit="MW", source="the network",
                     project_value=None, verdict="unknown", assumed=True,
                     note="No grid connection is tagged on this project" if inp.n is not None
                     else "The project has no saved network",
                     section="connection", target=target)]
    checked = peak_check(inp.n, inp.island_raw, unset=unset_periods(inp.meta))
    if all(r["energized_max_mw"] <= 0 for r in checked):
        return [_row("energization_peak", req, limit=None, unit="MW", source="the network",
                     project_value=None, verdict="unknown", assumed=True,
                     note=("The grid connection is normally open, so there is no import to check: the "
                           "island's adequacy is the reliability study's (the LOLE row)"),
                     section="connection", target=target)]
    from services.adequacy.demand import loads_off_note, off_words
    if any(r["all_off"] for r in checked):
        return [_row("energization_peak", req, limit=None, unit="MW", source="the network",
                     project_value=None, verdict="unknown", assumed=True,
                     note=(f"not evaluated: every load is switched off ({off_words(checked[0]['loads_off'])}). "
                           "Switch one on to check the peak."),
                     section="connection", target=target)]
    from services.dc_cooling_plant import CoolingPlantUnreadable

    rows = []
    for r in checked:
        if r["unset"]:
            # A placeholder growth value (E1): the example's same-stage figure,
            # so the period's verdict is not established.
            rows.append(_row(f"energization_peak:{r['period']}", f"{req} ({r['period']})",
                             limit=None, unit="MW", source="the template's growth inputs",
                             project_value=None, verdict="unknown", assumed=True,
                             note=(f"{r['period']}: not set ({', '.join(r['unset'])}): the "
                                   "period takes the example's same-stage value, a placeholder "
                                   "that is not a value to check against, so the period stays unknown "
                                   "until it is set; editing the period's series sets it"),
                             section="connection", target=target))
            continue
        try:
            step = _in_hour_step(inp, r["period"])
        except CoolingPlantUnreadable as exc:
            # DC 13: the step's PUE is the plant's; never the PUE at design instead.
            step = (None, f"the in-hour step is not known: {exc}")
        uplift = None if step is None else step[0]
        if r["headroom_mw"] < -1e-9:
            verdict = "fail"
        elif step is not None and uplift is None:
            verdict = "unknown"
        elif uplift is not None and r["headroom_mw"] < uplift:
            verdict = "warn"
        else:
            verdict = "pass"
        loss_src = (_marking_source(loss)[0] if loss is not None
                    else "the import Link's efficiency, as entered")
        if loss is not None and abs(float(loss["value"]) - r["efficiency"]) > 1e-9:
            loss_src += (f"; the network's {r['efficiency']:.4g} is used, not the ledger's "
                         f"{float(loss['value']):.4g} (the Link was edited)")
        notes = [f"{r['period']}: binding hour {r.get('binding_hour', r['binding_snapshot'])}, hourly-mean load "
                 f"{r['load_mw']:.4g} MW against {describe(r)} (checked hour by hour; the period's "
                 f"peak is {r['peak_mw']:.4g} MW)",
                 "energization schedule" if r["scheduled"] else "no energization schedule: the connection's capacity",
                 f"import efficiency from {loss_src}",
                 "fixed loads only (a flexible conversion unit is a decision, not counted)"]
        if r.get("not_electric"):
            notes.append("not electric load: " + ", ".join(r["not_electric"]))
        if r.get("loads_off"):
            notes.append(loads_off_note(r["loads_off"]))
        if step is not None:
            notes.append(step[1])
        rows.append(_row(f"energization_peak:{r['period']}", f"{req} ({r['period']})",
                         limit=round(r["cap_mw"], 4), unit="MW",
                         source=("The energization schedule (a template assumption) and the island "
                                 "requirements' genset N+k and ride-through" if r["scheduled"]
                                 else "The connection's capacity and the island requirements' genset N+k and ride-through"),
                         project_value=round(r["load_mw"], 4), verdict=verdict,
                         assumed=_marking_assumed(loss) or bool(inp.meta.get("energization")),
                         note="; ".join(notes), section="connection", target=target))
    return rows


def _limit_from(inp: _Inputs, item: str, generic: float | None, generic_note: str):
    """(value, source text, assumed) from the user's limit, else the ledger
    row, else the generic placeholder."""
    row = inp.marking(item)
    if row is not None:
        src, assumed = _marking_source(row)
        return float(row["value"]), src, assumed
    if generic is None:
        return None, generic_note, True
    return generic, f"assumed (generic placeholder): {generic_note}", True


def _setting(inp: _Inputs, item: str, generic: float | None, origin: str = "placeholder") -> dict:
    """What the panel's inline field edits (DC 03 slice 6): the user's own
    limit (or None) and the value a reset returns to, the template's ledger
    row or the fallback ``generic`` (``origin``: the generic placeholder, or
    for the ramp the PQ profile's, DC40C-RAMP (a))."""
    row = inp.template_marking(item)
    if row is not None:
        default = {"value": float(row["value"]), "source": str(row.get("source") or "assumed"),
                   "origin": "template"}
    else:
        default = {"value": generic, "source": "assumed", "origin": origin,
                   **({"title": _pq_title()} if origin == "pq_profile" else {})}
    user = inp.user_limits.get(item)
    # Who set it stays in the sidecar: the scorecard also reaches the copilot.
    shown = {k: v for k, v in user.items() if k != "set_by"} if user is not None else None
    return {"item": item, "user": shown, "default": default}


def _ramp_limit(inp: _Inputs) -> tuple[float | None, str, bool]:
    """(value, source text, assumed) of the ramp limit: the study basis's
    ``poc_ramp``, the one source (DC40C-RAMP (a)). Its words: the user's own
    when the basis overrides it, else the template's ledger row, else the PQ
    profile's fallback, which is assumed and not scaled to the connection.
    A basis that cannot be read gives no value and says why."""
    # A limit that cannot be read is unknown, not assumed (UX, #2889): no Assumed chip.
    if inp.ramp_problem is not None:
        return None, RAMP_UNREADABLE.format(inp.ramp_problem), False
    from services.study_chain import basis as B
    crit = inp.basis_view["basis"]["criteria"]["poc_ramp"]
    if not crit["value"] > 0:
        return None, RAMP_UNREADABLE.format("the study basis's ramp limit is not above 0 MW/min"), False
    value = float(crit["value"])
    user = inp.user_limits.get("connection_ramp")
    row = inp.template_marking("connection_ramp")
    if user is not None:
        src, assumed = _marking_source({**user, "origin": "user"})
    elif row is not None and float(row["value"]) == value:
        src, assumed = _marking_source(row)
    elif crit.get("source") == B.CODE:
        src, assumed = str(crit.get("cite") or _pq_title()), False
    elif row is None:
        src, assumed = PQ_RAMP_LABEL.format(_pq_title()), True
    else:
        # a stored basis whose ramp is neither the template's row nor the user's own: its own words
        src, assumed = f"Study basis: {crit.get('note') or 'assumed'}", True
    return value, src, assumed


def _pq_title() -> str:
    """The PQ profile's title, the words the ramp's fallback is named by (never its id, UX)."""
    from services.study_chain import basis as B
    return str(B._load_profile(B.PQ_PROFILE).get("title") or "generic assumed limits")


def _ramp_default(inp: _Inputs) -> float | None:
    """The value a reset of the ramp returns to: the basis default's poc_ramp (None when the basis cannot be read)."""
    if inp.ramp_problem is not None:
        return None
    crit = (inp.basis_view.get("defaults") or {}).get("poc_ramp") or inp.basis_view["basis"]["criteria"]["poc_ramp"]
    return float(crit["value"])


def _ramp_row(inp: _Inputs) -> dict:
    limit, source, assumed = _ramp_limit(inp)
    target = _target("connection", "Link", inp.link, "connection_ramp")
    req = "Load ramp rate at the PoC within the connection ramp limit"
    if inp.envelope is None or limit is None:
        return _row("ramp_rate", req, rule=RULE_RAMP, limit=limit, unit="MW/min", source=source,
                    project_value=None, verdict="unknown", assumed=assumed,
                    note="; ".join(([source] if limit is None else [])
                                   + ([_no_envelope(inp)] if inp.envelope is None else [])),
                    section="connection", target=target)
    per_s = float(inp.envelope["max"]["max_dp_dt_mw_per_s"])
    per_min = mw_per_s_to_mw_per_min(per_s)
    return _row("ramp_rate", req, rule=RULE_RAMP, limit=limit, unit="MW/min", source=source,
                project_value=round(per_min, 4), verdict=_judge(per_min, limit, RULE_RAMP),
                assumed=assumed or _envelope_assumed(inp),
                note=(f"Steepest load change {per_s:.4g} MW/s = {per_min:.4g} MW/min (the steeper of the "
                      f"load step and the oscillation); {_before_mitigation(inp)}"),
                section="connection", target=target)


def mw_per_s_to_mw_per_min(v: float) -> float:
    """The one MW/s → MW/min conversion the ramp row uses."""
    return float(v) * 60.0


def _oscillation_row(inp: _Inputs) -> dict:
    limit, source, assumed = _limit_from(inp, "oscillation", GENERIC_OSCILLATION_PCT,
                                         f"{GENERIC_OSCILLATION_PCT:g} % of the connection")
    target = _target("connection", "Link", inp.link, "oscillation")
    lo, hi = OSCILLATION_BAND_HZ
    req = f"Power oscillation at the PoC ({lo:g}-{hi:g} Hz band) within the limit"
    if inp.envelope is None or not inp.connection_mw:
        return _row("oscillation", req, limit=limit, unit="% of connection, peak-to-peak",
                    source=source, project_value=None, verdict="unknown", assumed=assumed,
                    note=_no_envelope(inp) if inp.envelope is None else "No grid connection to compare against",
                    section="connection", target=target)
    amp = float(inp.envelope["max"]["oscillation_amplitude_mw"])
    period = float(inp.envelope["max"]["oscillation_period_s"])
    hz = 1.0 / period if period > 0 else float("inf")
    pct = 2.0 * amp / inp.connection_mw * 100.0
    in_band = lo <= hz <= hi
    verdict = "pass" if (pct <= limit or not in_band) else "fail"
    band = (f"at {hz:.3g} Hz, inside the band" if in_band
            else f"at {hz:.3g} Hz, outside the assumed {lo:g}-{hi:g} Hz band of concern")
    return _row("oscillation", req, limit=limit, unit="% of connection, peak-to-peak",
                source=source, project_value=round(pct, 4), verdict=verdict,
                assumed=assumed or _envelope_assumed(inp),
                note=(f"{2 * amp:.4g} MW peak-to-peak over the {inp.connection_mw:g} MW connection, "
                      f"{band}; {_before_mitigation(inp)}"),
                section="connection", target=target)


def _rvc_infrequent_row(inp: _Inputs) -> dict:
    """The infrequent tier of a two-tier RVC limit (``rvc_limit_infrequent_pct``):
    the whole connection switched at once, connection / fault level × 100."""
    target = _target("connection", "Bus", (inp.marking("fault_level") or {}).get("entity"),
                     "eh_sk_mva")
    req = "Rapid voltage change at the PoC on an infrequent event (the whole connection switched)"
    unit = "% of nominal"
    lim = (inp.profile or {}).get("rvc_limit_infrequent_pct")
    if not isinstance(lim, dict):
        return _row("rapid_voltage_change_infrequent", req, rule=RULE_RVC, limit=None, unit=unit,
                    source=inp.profile_error or "no limit set", project_value=None, verdict="unknown",
                    assumed=True, note="No limit set: the grid code sets no infrequent rapid-voltage-change tier",
                    section="connection", target=target)
    limit, source = float(lim["value"]), f"{_profile_title(inp)}: {lim['clause']}"
    lim_assumed = lim.get("source") != "code"
    sk = _poc_sk_mva(inp.n) if inp.n is not None else None
    fault_assumed = _marking_assumed(inp.marking("fault_level"))
    if not inp.connection_mw or sk is None:
        return _row("rapid_voltage_change_infrequent", req, rule=RULE_RVC, limit=limit, unit=unit, source=source,
                    project_value=None, verdict="unknown", assumed=lim_assumed or fault_assumed,
                    note="No short-circuit level at the point of connection" if sk is None
                    else "No connection capacity", section="connection", target=target)
    d = inp.connection_mw / sk * 100.0
    return _row("rapid_voltage_change_infrequent", req, rule=RULE_RVC, limit=limit, unit=unit, source=source,
                project_value=round(d, 4), verdict=_judge(d, limit, RULE_RVC), assumed=lim_assumed or fault_assumed,
                note=(f"Voltage change ≈ connection capacity / fault level × 100 = {inp.connection_mw:g} MW / "
                      f"{sk:g} MVA: a screening upper bound (IEC 61000-3-7 style) that ignores the grid X/R; "
                      "above the limit a power-flow or EMT study is needed"),
                section="connection", target=target)


def _rvc_forms(p_mw: float, swing_mw: float, tan_phi: float, sk: float, limit: float,
               xr: float | None = None) -> dict:
    """The rapid voltage change of a real step ``p_mw`` with the load's reactive swing
    ``tan φ·swing_mw`` (a battery takes P only; ``Q_res`` floored at 0), in % of nominal (AS-16, owner
    decision AS11B-RVC-1): the voltage form ``(cos ψ·ΔP + sin ψ·ΔQ)/S_k`` at the PoC X/R and the
    X/R-free bound ``√(ΔP² + ΔQ²)/S_k`` (the form's maximum over ψ). ``xr`` is the X/R the project
    enters (AS-17); None assumes ``fi.DEFAULT_XR``, and then a pass needs both under the limit
    (GK A); otherwise the value shown is the one that decided the verdict, so the stored value
    re-judges to it. An entered X/R is judged on the voltage form alone."""
    from services.adequacy import flicker_inputs as fi

    _, q = fi.residual_swing(swing_mw, 0.0, 0.0, tan_phi)
    p = max(0.0, float(p_mw))
    form = fi.voltage_form_mva(p, q, fi.DEFAULT_XR if xr is None else xr) / sk * 100.0
    bound = math.hypot(p, q) / sk * 100.0
    # The guard holds only while the PoC X/R is assumed (AS11B-RVC-1).
    only_xr = (xr is None and _judge(form, limit, RULE_RVC) == "pass"
               and _judge(bound, limit, RULE_RVC) != "pass")
    value = bound if only_xr else form
    return {"value": value, "form": form, "bound": bound, "q": q, "only_xr": only_xr,
            "verdict": _judge(value, limit, RULE_RVC),
            "words": (f"the voltage form at the assumed X/R {fi.DEFAULT_XR:g} passes ({form:.4g} %), the X/R-free "
                      f"bound √(ΔP² + ΔQ²)/S_k does not ({bound:.4g} %); enter the network operator's X/R in Project info, Settings"
                      if only_xr else "")}


def _xr_words(inp: _Inputs) -> str:
    """The PoC X/R and where it comes from: the assumed default's words, unchanged, or the entered
    value at the PoC it is applied to, the governing (lowest S_k'') one when there are several (GK A)."""
    from services.adequacy import flicker_inputs as fi

    if inp.poc_xr is None:
        return f"X/R {fi.DEFAULT_XR:g} ({fi.XR_ASSUMED})"
    bus, count = _governing_poc(inp.n) if inp.n is not None else (None, 0)
    at = "" if bus is None else f", at PoC {bus}" + (
        f", the governing (lowest S_k'') of {count} PoCs" if count > 1 else "")
    return f"X/R {inp.poc_xr:g} (entered for the project){at}"


def _rvc_tan_phi(inp: _Inputs) -> tuple[float, str]:
    """The envelope's ``tan_phi_swing`` and its words; the AI workload's assumed default when the
    envelope has none."""
    from models.flex_archetypes import AiWorkloadSpec

    raw = ((inp.envelope or {}).get("max") or {}).get("tan_phi_swing")
    if raw is None:
        assumed = float(AiWorkloadSpec.model_fields["tan_phi_swing"].default)
        return assumed, f"assumed tan φ_swing {assumed:g} (the envelope has none)"
    return float(raw), f"tan φ_swing {float(raw):g} from the envelope"


def _rvc_row(inp: _Inputs) -> dict:
    target = _target("connection", "Bus", (inp.marking("fault_level") or {}).get("entity"),
                     "eh_sk_mva")
    req = f"Rapid voltage change at the PoC on the {_load_words(inp)} step"
    lim = (inp.profile or {}).get("rvc_limit_pct")
    if not isinstance(lim, dict):
        return _row("rapid_voltage_change", req, rule=RULE_RVC, limit=None, unit="% of nominal",
                    source=inp.profile_error or "The grid code sets no rapid-voltage-change limit",
                    project_value=None, verdict="unknown", assumed=True,
                    note="The grid code sets no rapid-voltage-change limit", section="connection", target=target)
    limit, source = float(lim["value"]), f"{_profile_title(inp)}: {lim['clause']}"
    lim_assumed = lim.get("source") != "code"
    sk = _poc_sk_mva(inp.n) if inp.n is not None else None
    fault_assumed = _marking_assumed(inp.marking("fault_level"))
    if inp.envelope is None or sk is None:
        return _row("rapid_voltage_change", req, rule=RULE_RVC, limit=limit, unit="% of nominal", source=source,
                    project_value=None, verdict="unknown", assumed=lim_assumed or fault_assumed,
                    note=_no_envelope(inp) if inp.envelope is None
                    else "No short-circuit level at the point of connection",
                    section="connection", target=target)
    swing = float(inp.envelope["max"]["swing_mw"])
    tan_phi, tan_words = _rvc_tan_phi(inp)
    xr_assumed = inp.poc_xr is None                    # AS-17: else the X/R the project enters
    f = _rvc_forms(swing, swing, tan_phi, sk, limit, inp.poc_xr)
    row = _row("rapid_voltage_change", req, rule=RULE_RVC, limit=limit, unit="% of nominal", source=source,
               project_value=round(f["value"], 4), verdict=f["verdict"],
               assumed=lim_assumed or fault_assumed or _envelope_assumed(inp) or xr_assumed,
               note=(f"Voltage change on the voltage form (cos ψ·ΔP + sin ψ·ΔQ)/S_k, ψ = atan(X/R), IEC TR 61000-3-7: "
                     f"ΔP {swing:.4g} MW, ΔQ {f['q']:.4g} Mvar ({tan_words}), {_xr_words(inp)} "
                     f"gives {f['form']:.4g} %; the X/R-free bound √(ΔP² + ΔQ²)/S_k is {f['bound']:.4g} %"
                     + (f"; {f['words']}" if f["words"] else "")
                     + f"; for reference the P-only ΔS/S_k = {swing:.4g} MW / {sk:g} MVA = {swing / sk * 100.0:.4g} %; "
                     "S_k is the entered S_k'' with the IEC 60909 c factor, so d may be understated by up to 1.1; "
                     f"above the limit a power-flow or EMT study is needed; {_before_mitigation(inp)}"),
               section="connection", target=target)
    if xr_assumed:
        row["xr_assumed"] = True                       # AS-18: the scorecard links to the PoC X/R field
    row["voltage_form_pct"] = round(f["form"], 4)
    row["xr_free_bound_pct"] = round(f["bound"], 4)
    return row


_HARMONIC_SCREENING = ("a screening estimate (IEC 61000-3-6 summation, U_h = I_h · h / S_k) that ignores network "
                       "resonance, background distortion and the operator's allocation of the planning level; above "
                       "the limit a harmonic study is needed")


def _harmonic_row(inp: _Inputs) -> dict:
    """The harmonic voltage distortion the site's equipment causes at the PoC (grid-to-process issue 17,
    ``gridspine.static.harmonics``): every unit lumped at the PoC, S_k from ``_poc_sk_mva``, judged on whichever
    of ``thd_limit_pct`` and ``harmonic_limits_pct`` the profile sets."""
    import pandas as pd

    rid, req = "harmonic_distortion", "Harmonic voltage distortion at the PoC from the site's equipment"
    unit_target = _target("assets", "Link", None, "harmonic_source")
    try:
        from gridspine.schema.contracts import ContractError
        from gridspine.static import harmonics as hm
    except ImportError as exc:  # pragma: no cover - build-shape branch
        note = f"The harmonic screen needs the grid study engine ({exc})"
        return _row(rid, req, rule=RULE_HARMONIC, limit=None, unit="% of nominal", source=note,
                    project_value=None, verdict="unknown", assumed=True, note=note, section="assets",
                    target=unit_target)
    limits, cited = hm.limits_from_profile(inp.profile)
    if not cited:
        return _row(rid, req, rule=RULE_HARMONIC, limit=None, unit="% of nominal",
                    source=inp.profile_error or "The grid code sets no harmonic limit", project_value=None,
                    verdict="unknown", assumed=True, note="The grid code sets no harmonic limit",
                    section="assets", target=unit_target)
    lim_assumed = any(c["source"] != "code" for c in cited)
    by_thd = limits.thd_pct is not None
    limit = limits.thd_pct if by_thd else None
    unit = "% THD" if by_thd else "% of nominal"
    part = {"thd_limit_pct": "THD", "harmonic_limits_pct": "Individual orders"}
    source = f"{_profile_title(inp)}: " + "; ".join(f"{part[c['key']]}: {c['clause']}" for c in cited)
    units = inp.harmonic_units
    if units is None or units.empty:
        return _row(rid, req, rule=RULE_HARMONIC, limit=limit, unit=unit, source=source, project_value=None,
                    verdict="unknown", assumed=True,
                    note="No load, generator, battery or process unit on an electrical bus of this project: the "
                         "screen reads each one's Harmonic source and Rated apparent power",
                    section="assets", target=_target("assets", "Link", None, "eh_process"))
    sk = _poc_sk_mva(inp.n)
    fault_assumed = _marking_assumed(inp.marking("fault_level"))
    if sk is None:
        return _row(rid, req, rule=RULE_HARMONIC, limit=limit, unit=unit, source=source, project_value=None,
                    verdict="unknown", assumed=True, note="No short-circuit level at the point of connection",
                    section="assets",
                    target=_target("connection", "Bus", (inp.marking("fault_level") or {}).get("entity"),
                                   "eh_sk_mva"))
    for rec in units.to_dict("records"):
        try:
            hm.unit_spectrum(rec["harmonic_source"], rec["harmonic_spectrum"])
        except ContractError as exc:
            # One unit's malformed stored input reads as unknown here, not a failed scorecard.
            field = "harmonic_spectrum" if str(exc).startswith("Harmonic spectrum") else "harmonic_source"
            return _row(rid, req, rule=RULE_HARMONIC, limit=limit, unit=unit, source=source, project_value=None,
                        verdict="unknown", assumed=True, note=f"{hm.name_list([hm.unit_label(rec)])}: {exc}", section="assets",
                        target=_target("assets", rec["component"], rec["unit"], field))
    study = hm.harmonic_table(units, {"PoC": sk}, limits)
    poc = study.pocs.iloc[0]
    by_label = {hm.unit_label(rec): rec for rec in study.units.to_dict("records")}
    demo = [name for name, rec in by_label.items() if str(rec["spectrum_source"]).startswith("demo")]
    linear = [name for name, rec in by_label.items() if rec["spectrum_source"] == hm.DECLARED_LINEAR]
    missing = list(poc["no_input_units"])
    first = missing[0] if missing else (demo[0] if demo else None)
    field = ("rated_mva" if missing and "rated_mva" in by_label[first]["note"]
             else "harmonic_source" if missing else "harmonic_spectrum" if demo else "harmonic_source")
    if first and by_label[first]["component"] == "Store":
        field = "bus"
    target = (_target("assets", by_label[first]["component"], by_label[first]["unit"], field) if first
              else _target("assets", "Link", None, field))
    thd, worst = _num(poc["thd_pct"]), _num(poc["worst_u_h_pct"])
    # With a unit missing the figure is a floor: shown when it already fails, never as a low number that reads fine.
    floor = bool(missing) and poc["verdict"] != "fail"
    value = None if floor else thd if by_thd else worst
    if not by_thd:
        limit = _num(poc["worst_limit_pct"])
    # A connection point that is not judged at all has no figures: its own note says why.
    notes = [] if thd is not None else [hm.NOT_JUDGED]
    if thd and missing:
        notes.append("at least, from the units with inputs")
    if thd is not None and (thd or not missing):
        notes.append(f"THD {thd:.4g} %" + (f" (limit {limits.thd_pct:g} %)" if by_thd else ""))
    if worst is not None and pd.notna(poc["worst_order"]):
        lim_h = _num(poc["worst_limit_pct"])
        notes.append(f"worst order {int(poc['worst_order'])}: {worst:.4g} %"
                     + (f" (limit {lim_h:g} %)" if lim_h is not None else ""))
    if poc["failing_orders"]:
        notes.append("orders over their limit: " + ", ".join(map(str, poc["failing_orders"])))
    if missing:
        notes.append("no input for " + hm.name_list(missing) + ": a unit without its inputs blocks a pass")
        notes += [note.rstrip(".") for note in _store_note(missing, by_label, hm)]
    notes += filter(None, (hm.too_large(units.to_dict("records")), hm.counted_twice(units.to_dict("records"))))
    if demo:
        notes.append("demo default spectrum for " + hm.name_list(demo)
                     + " (no vendor spectrum entered)")
    if linear:
        notes.append("declared linear, so counted as no emission: " + hm.name_list(linear))
    notes.append(f"S_k {sk:g} MVA; {_HARMONIC_SCREENING}")
    verdict = {"pass": "pass", "fail": RULE_HARMONIC["otherwise"]}.get(poc["verdict"], "unknown")
    row = _row(rid, req, rule=RULE_HARMONIC, limit=limit, unit=unit, source=source, project_value=value,
               verdict=verdict, assumed=lim_assumed or fault_assumed or bool(demo), note="; ".join(notes),
               section="assets", target=target)
    row["harmonics"] = {"sk_mva": sk, "thd_pct": thd, "worst_order": None if pd.isna(poc["worst_order"])
                        else int(poc["worst_order"]), "worst_u_h_pct": worst,
                        "failing_orders": list(poc["failing_orders"] or []), "no_input_units": missing[:hm.NAMES_SHOWN], "no_input_count": len(missing),
                        "demo_spectrum_units": demo[:hm.NAMES_SHOWN], "demo_spectrum_count": len(demo)}
    return row


_TDD_UNIT = "%\u00a0of\u00a0I_L"
#: Where the TDD row's short-circuit level and load current come from (``current_tdd.tdd_table``'s ``basis``).
#: S_sc is the entered S_k'' as is: the Isc/IL ratio derives no impedance, so no c factor (GK ruling on #754).
_TDD_SK_NOTE = ("S_sc: the fault level entered at the PoC, not IEEE 519's maximum short-circuit current, so the "
                "band can differ from the standard's")
_TDD_IL_IMPORT = "I_L: the connection's rated import at the PoC, not IEEE 519's average monthly maximum demand"
_TDD_IL_PROCESS = ("I_L: the process units' rated load only, not the site's maximum demand; the band may be "
                   "looser than IEEE 519's")


def _poc_vn_kv(n) -> float | None:
    """The nominal voltage of the PoC bus whose S_k'' is ``_poc_sk_mva``'s (the smallest)."""
    if "eh_poc" not in n.buses.columns or "eh_sk_mva" not in n.buses.columns:
        return None
    pocs = [(_num(n.buses.at[b, "eh_sk_mva"]), _num(n.buses.at[b, "v_nom"])) for b in n.buses.index
            if n.buses.at[b, "eh_poc"] is True or str(n.buses.at[b, "eh_poc"]).lower() in ("true", "1")]
    pocs = [(sk, vn) for sk, vn in pocs if sk is not None and sk > 0]
    return min(pocs)[1] if pocs else None


def _ups_names(island) -> set:
    """The storage units the project's island data marks as UPSs."""
    units = island.get("units") if isinstance(island, dict) else None
    return {k for k, u in units.items() if isinstance(u, dict) and u.get("kind") == "ups"} if isinstance(units, dict) else set()


def _store_note(missing, by_label, hm) -> list:
    """What the user does (``harmonics.STORE_ADVICE``) about a store on an AC bus, which has no harmonic fields to fill in."""
    stores = [m for m in missing if by_label[m]["component"] == "Store"]
    return [f"{hm.name_list(stores)} {'has' if len(stores) == 1 else 'have'} no harmonic inputs: {hm.STORE_ADVICE}."] if stores else []


def _tdd_row(inp: _Inputs) -> dict:
    """The current distortion the site's equipment draws at the PoC (DC grid readiness 12 part 1,
    ``gridspine.static.current_tdd``): the single-PoC form of ``tdd_table``, every unit lumped at the PoC,
    S_sc from ``_poc_sk_mva``, I_L the connection's rated import (else the process units' rated load), judged on
    the standard the profile's ``current_tdd_standard`` names. Every row is assumed: I_L is not IEEE 519's."""
    import pandas as pd

    rid, req = "current_distortion", "Current distortion (TDD) at the PoC from the site's equipment"
    unit_target = _target("assets", "Link", None, "harmonic_source")
    try:
        from gridspine.drivers.campus_study import synchronous_generation
        from gridspine.schema.contracts import ContractError
        from gridspine.static import current_tdd as td
        from gridspine.static import harmonics as hm
    except ImportError as exc:  # pragma: no cover - build-shape branch
        note = f"The current-distortion screen needs the grid study engine ({exc})"
        return _row(rid, req, rule=RULE_TDD, limit=None, unit=_TDD_UNIT, source=note, project_value=None,
                    verdict="unknown", assumed=True, note=note, section="assets", target=unit_target)
    standard, cited = td.standard_from_profile(inp.profile)
    if standard is None:
        return _row(rid, req, rule=RULE_TDD, limit=None, unit=_TDD_UNIT,
                    source=inp.profile_error or "The grid code names no current-distortion standard",
                    project_value=None, verdict="unknown", assumed=True,
                    note="The grid code names no current-distortion standard", section="assets",
                    target=unit_target)
    source = f"{_profile_title(inp)}: {cited[0]['clause']}"
    units = inp.harmonic_units
    if units is None or units.empty:
        return _row(rid, req, rule=RULE_TDD, limit=None, unit=_TDD_UNIT, source=source, project_value=None,
                    verdict="unknown", assumed=True,
                    note="No load, generator, battery or process unit on an electrical bus of this project: the "
                         "screen reads each one's Harmonic source and Rated apparent power",
                    section="assets", target=_target("assets", "Link", None, "eh_process"))
    sk = _poc_sk_mva(inp.n)
    if sk is None:
        return _row(rid, req, rule=RULE_TDD, limit=None, unit=_TDD_UNIT, source=source, project_value=None,
                    verdict="unknown", assumed=True, note="No short-circuit level at the point of connection",
                    section="assets",
                    target=_target("connection", "Bus", (inp.marking("fault_level") or {}).get("entity"),
                                   "eh_sk_mva"))
    demo, linear = [], []
    for rec in units.to_dict("records"):
        try:
            _, spectrum_source = hm.unit_spectrum(rec["harmonic_source"], rec["harmonic_spectrum"])
        except ContractError as exc:
            # One unit's malformed stored input reads as unknown here, not a failed scorecard.
            field = "harmonic_spectrum" if str(exc).startswith("Harmonic spectrum") else "harmonic_source"
            return _row(rid, req, rule=RULE_TDD, limit=None, unit=_TDD_UNIT, source=source, project_value=None,
                        verdict="unknown", assumed=True, note=f"{hm.name_list([hm.unit_label(rec)])}: {exc}", section="assets",
                        target=_target("assets", rec["component"], rec["unit"], field))
        if spectrum_source.startswith("demo"):
            demo.append(hm.unit_label(rec))
        elif spectrum_source == hm.DECLARED_LINEAR:
            linear.append(hm.unit_label(rec))
    by_label = {hm.unit_label(rec): rec for rec in units.to_dict("records")}
    # The fallback I_L stays the process units' alone: a load behind one would count twice and relax the limit.
    process = inp.process_units
    rated = process["rated_mva"].map(hm.rating).astype(float)
    if inp.connection_mw:
        i_l, i_l_note = inp.connection_mw, _TDD_IL_IMPORT
    else:
        # A linear unit may leave its rating out, but then this sum would miss its current.
        unrated_linear = any(hm.unit_spectrum(rec["harmonic_source"], rec["harmonic_spectrum"])[1] == hm.DECLARED_LINEAR
                             for rec in process[rated.isna()].to_dict("records"))
        i_l = float(rated.sum()) if rated.notna().any() and not unrated_linear else None
        i_l_note = _TDD_IL_PROCESS
    vn_kv = _poc_vn_kv(inp.n)
    poc = td.tdd_table(units, {"PoC": sk}, {"PoC": i_l}, {"PoC": vn_kv}, standard,
                       basis=(_TDD_SK_NOTE, i_l_note),
                       generation_by_poc={"PoC": synchronous_generation(inp.n)}).iloc[0]
    tdd, limit = _num(poc["tdd_pct"]), _num(poc["tdd_limit_pct"])
    missing = list(poc["no_input_units"] or [])
    if poc["verdict"] == "unknown" and poc["band"] is None:
        # tdd_table's own guards: no voltage, or no load current at the PoC. Without a connection rating I_L
        # is the process units' rated load, so Go to field opens the first unit without a rating.
        unrated = process.loc[rated.isna(), "unit"]
        if vn_kv is None:
            target = _target("connection", "Bus", None, "v_nom")
        elif i_l_note == _TDD_IL_PROCESS and len(unrated):
            target = _target("assets", "Link", unrated.iloc[0], "rated_mva")
        else:
            target = _target("connection", "Link", inp.link, "p_nom")
        return _row(rid, req, rule=RULE_TDD, limit=None, unit=_TDD_UNIT, source=source, project_value=None,
                    verdict="unknown", assumed=True, note=str(poc["note"]), section="assets", target=target)
    if missing:
        first = by_label[missing[0]]
        rated = hm.rating(first["rated_mva"])
        target = (_target("assets", "Store", first["unit"], "bus") if first["component"] == "Store" else
                  _target("assets", first["component"], first["unit"], "rated_mva" if pd.isna(rated) else "harmonic_source"))
    elif demo:
        # As the harmonic row: Go to field opens the first unit whose spectrum is a topology's demo default.
        target = _target("assets", by_label[demo[0]]["component"], by_label[demo[0]]["unit"], "harmonic_spectrum")
    else:
        target = unit_target
    notes = []
    if missing:
        notes.append(f"{hm.name_list(missing)} {'has' if len(missing) == 1 else 'have'} no Harmonic source "
                     "or Rated apparent power; a unit without them blocks a pass.")
        notes += _store_note(missing, by_label, hm)
        if tdd:
            notes.append(f"At least {tdd:.4g} % of the load current from the units with inputs, against {limit:g} %.")
    else:
        notes.append(f"Current distortion {tdd:.4g} % of the load current against {limit:g} %.")
    notes.append(f"IEEE 519-2014 {poc['table']}: short-circuit ratio {poc['isc_il']:.3g}, "
                 f"band {str(poc['band']).replace('<=', '≤')}.")
    worst, worst_lim = _num(poc["worst_i_h_pct"]), _num(poc["worst_limit_pct"])
    if not missing and worst is not None and pd.notna(poc["worst_order"]):
        notes.append(f"Worst order {int(poc['worst_order'])}: {worst:.3g} %"
                     + (f" (limit {worst_lim:g} %)." if worst_lim is not None else "."))
    if poc["failing_orders"]:
        notes.append("Orders over their limit: " + ", ".join(map(str, poc["failing_orders"])) + ".")
    if demo and not missing:
        notes.append("Demo default spectrum for " + hm.name_list(demo) + " (no vendor spectrum entered).")
    if linear:
        notes.append("Declared linear, so counted as no emission: " + hm.name_list(linear) + ".")
    notes += [f"{note}." for note in (hm.too_large(by_label.values()), hm.counted_twice(by_label.values())) if note]
    if poc["generation_units"]:
        notes.append(f"The limit is {limit:g} % because the site has generation: "
                     + hm.name_list(poc["generation_units"]) + ".")
        if poc["own_row_band"] != poc["band"]:
            own_band = str(poc["own_row_band"]).replace("<=", "≤")
            own = {"pass": "passes", "fail": "fails"}.get(poc["own_row_verdict"], "cannot be judged")
            notes.append(f"On the ordinary row for its short-circuit ratio (band {own_band}) the site {own}.")
            if poc["verdict"] == "fail" and poc["own_row_verdict"] != "fail":
                notes.append(f"It fails {td.READING_ONLY}.")
            elif poc["reading_only_orders"]:
                notes.append("Over the limit " + td.READING_ONLY + ": "
                             + ", ".join(f"order {h}" for h in poc["reading_only_orders"]) + ".")
            notes.append(td.READING + ".")
    notes.append(f"{_TDD_SK_NOTE}. {i_l_note}. Screening: above the limit, run a harmonic load-flow study.")
    verdict = {"pass": "pass", "fail": RULE_TDD["otherwise"]}.get(poc["verdict"], "unknown")
    row = _row(rid, req, rule=RULE_TDD, limit=limit, unit=_TDD_UNIT, source=source,
               project_value=None if missing and poc["verdict"] != "fail" else round(tdd, 4), verdict=verdict, assumed=True,
               note=" ".join(notes), section="assets", target=target)
    row["tdd"] = {"sk_mva": sk, "i_l_mva": i_l, "isc_il": float(poc["isc_il"]), "table": poc["table"],
                  "band": poc["band"], "tdd_pct": tdd, "tdd_limit_pct": limit,
                  "worst_order": None if pd.isna(poc["worst_order"]) else int(poc["worst_order"]),
                  "failing_orders": list(poc["failing_orders"] or []),
                  "no_input_units": missing[:hm.NAMES_SHOWN], "no_input_count": len(missing),
                  "label": td.LABEL}
    return row


#: The scorecard has one S_k'' per PoC and no sequence network, so its row is the single-PoC form of
#: ``gridspine.static.unbalance``: S_sc2 = S_k'' / c_max (S_k'' = c U^2 / |Z|; the largest c gives the smallest
#: S_sc2, conservative whichever case S_k'' is) with Z2 = Z1, no transfer from other PoCs and no min/max bands.
_UNBALANCE_BAND = "PoC S_k''"
#: Non-breaking spaces: the unit wraps to the next line as a whole, never inside "positive sequence".
_UNBALANCE_UNIT = "%\u00a0of\u00a0positive\u00a0sequence"
_UNBALANCE_SCREENING = ("It assumes every unit sits on one phase pair at the PoC, equal negative- and "
                        "positive-sequence impedance, and no background unbalance. The negative-sequence "
                        "short-circuit power is the entered fault level divided by the IEC 60909 voltage factor "
                        "(c max). Above the limit, run an unbalanced load-flow study.")


def _unbalance_row(inp: _Inputs) -> dict:
    """The negative-sequence voltage unbalance the single-phase process load causes at the PoC (DC grid
    readiness 12, ``gridspine.static.unbalance``): S_unbal = Σ single_phase_share · rated_mva over the
    process units, S_sc2 from ``_poc_sk_mva``, judged on the profile's ``unbalance_limit_pct``."""
    import pandas as pd

    rid, req = "voltage_unbalance", "Voltage unbalance at the PoC from the site's single-phase load"
    unit_target = _target("assets", "Link", None, "single_phase_share")
    try:
        from gridspine.schema.contracts import ContractError
        from gridspine.static import harmonics as hm
        from gridspine.static import unbalance as ub
        from gridspine.static.island_sc_seq import c_factor
    except ImportError as exc:  # pragma: no cover - build-shape branch
        note = f"The unbalance screen needs the grid study engine ({exc})"
        return _row(rid, req, rule=RULE_UNBALANCE, limit=None, unit=_UNBALANCE_UNIT, source=note,
                    project_value=None, verdict="unknown", assumed=True, note=note, section="assets",
                    target=unit_target)
    limit, cited = ub.limit_from_profile(inp.profile)
    if not cited:
        return _row(rid, req, rule=RULE_UNBALANCE, limit=None, unit=_UNBALANCE_UNIT,
                    source=inp.profile_error or ub.NO_LIMIT, project_value=None, verdict="unknown",
                    assumed=True, note=ub.NO_LIMIT, section="assets", target=unit_target)
    source = f"{_profile_title(inp)}: {cited[0]['clause']}"
    lim_assumed = cited[0]["source"] != "code"
    units = inp.process_units
    if units is None or units.empty:
        return _row(rid, req, rule=RULE_UNBALANCE, limit=limit, unit=_UNBALANCE_UNIT, source=source,
                    project_value=None, verdict="unknown", assumed=True,
                    note="No process unit on this project: the screen reads each unit's Single-phase share "
                         "and Rated apparent power",
                    section="assets", target=_target("assets", "Link", None, "eh_process"))
    shares = (inp.n.links["single_phase_share"] if "single_phase_share" in inp.n.links.columns
              else pd.Series(None, index=inp.n.links.index, dtype=object))
    loads = pd.DataFrame({"load": units["unit"], "poc": units["poc"], "s_mva": units["rated_mva"].map(hm.rating),
                          "single_phase_share": list(shares.reindex(units["unit"]))})
    try:
        s_unbal, _, missing = ub.unbalanced_mva(loads)
    except ContractError as exc:
        # One unit's malformed stored share reads as unknown here, not a failed scorecard.
        return _row(rid, req, rule=RULE_UNBALANCE, limit=limit, unit=_UNBALANCE_UNIT, source=source,
                    project_value=None, verdict="unknown", assumed=True, note=str(exc), section="assets",
                    target=unit_target)
    missing = missing["PoC"]
    sk = _poc_sk_mva(inp.n)
    if sk is None:
        return _row(rid, req, rule=RULE_UNBALANCE, limit=limit, unit=_UNBALANCE_UNIT, source=source,
                    project_value=None, verdict="unknown", assumed=True,
                    note="No short-circuit level at the point of connection", section="assets",
                    target=_target("connection", "Bus", (inp.marking("fault_level") or {}).get("entity"),
                                   "eh_sk_mva"))
    s_sc2 = sk / c_factor(None, "max")
    u2 = ub.u2_pct(s_unbal["PoC"], s_sc2)
    verdict, margin = ub.judge(u2, limit)
    if missing:
        if verdict != "fail":
            verdict = "unknown"
        # A unit without inputs leaves u2 a floor, so the row shows no number; a floor above 0 is said in words.
        notes = [f"{hm.name_list(missing)} {'has' if len(missing) == 1 else 'have'} no Single-phase share "
                 "or Rated apparent power; a unit without them blocks a pass."]
        if u2 > 0:
            notes.append(f"At least {u2:.4g} % from the units with inputs.")
    else:
        notes = [f"Screening upper bound: {s_unbal['PoC']:.4g} MVA of single-phase load ÷ {s_sc2:.4g} MVA "
                 f"negative-sequence short-circuit power = {u2:.2g} %."]
    notes.append(_UNBALANCE_SCREENING)
    verdict = {"pass": "pass", "fail": RULE_UNBALANCE["otherwise"]}.get(verdict, "unknown")
    row = _row(rid, req, rule=RULE_UNBALANCE, limit=limit, unit=_UNBALANCE_UNIT, source=source,
               project_value=None if missing else round(u2, 4), verdict=verdict,
               assumed=True if missing else lim_assumed or _marking_assumed(inp.marking("fault_level")),
               note=" ".join(notes), section="assets",
               target=_target("assets", "Link", missing[0], "single_phase_share") if missing else unit_target)
    row["unbalance"] = {"s_unbalanced_mva": s_unbal["PoC"], "s_sc2_mva": s_sc2, "margin_pct": margin,
                        "band": _UNBALANCE_BAND, "no_input_units": missing[:hm.NAMES_SHOWN], "no_input_count": len(missing), "label": ub.LABEL}
    return row


_FLICKER_SCREENING = ("a screening estimate (IEC 61000-3-7 analytic method, d = step / S_k, rectangular steps, "
                      "Plt = Pst for a steady pattern) that ignores the grid X/R and the operator's allocation of the "
                      "planning level; units summed with alpha 3 (assumed; units stepping together are not "
                      "covered); S_k is the entered S_k'' with the IEC 60909 c factor, so d may be understated "
                      "by up to 1.1; above the limit a flicker-meter study is needed")


def _quoted(names) -> str:
    """Asset ids as the app reads them, each in quotes: “a”, “b” and “c”."""
    *most, last = (f"“{_display(n)}”" for n in names)
    return f"{', '.join(most)} and {last}" if most else last


def _smoothing_words(phase: dict, env_unit: dict) -> str | None:
    """What the battery or UPS takes off the swing in the phase that decides the flicker row; None without one."""
    units = phase.get("units")
    if not units:
        return None
    many = len(units) > 1
    takes, its = f"{_quoted(units)} {'take' if many else 'takes'}", "their" if many else "its"
    off = env_unit["p_sm_mw"]
    if off > 0:
        return f"{takes} {off:.3g} MW off the swing of {off + env_unit['p_res_mw']:.3g} MW"
    left = "no energy is" if phase.get("reserve_mwh", 0.0) <= 0 else "too little power or energy is"
    return f"{takes} nothing off the swing: {left} left after {its} backup duty"


def _taken_off(phase: dict, after: dict | None) -> float:
    """What the battery or UPS takes off the swing of one screened phase, MW. The screen gives the oscillation it
    covers for all units together, so it is left out when one of them is a UPS that isn't counted."""
    if after is None:
        return 0.0
    smoothed = after["amplitude_mw"] - after["residual_amplitude_mw"]
    return after["covered_step_mw"] + (0.0 if _not_counted(phase, after) else smoothed)


def _not_counted(phase: dict, after: dict | None) -> tuple[list[str], bool] | None:
    """``(units, for want of a walk-in time)`` that the flicker row leaves out of one screened phase, else None.
    A phase that is short of power or energy still counts its batteries, but not a UPS without its walk-in."""
    units, missing = phase.get("units") or [], bool(phase.get("missing"))
    if after is not None:
        units = [x["unit"] for x in phase["latency"] if x["kind"] == "ups" and x["unit"] in units] if missing else []
    return (units, missing) if units else None


def _not_counted_words(units: list[str], no_walk_in: bool, above: bool | None, complete: bool) -> str:
    """Why a battery or UPS isn't counted in the flicker row, what that does to the result, and what to do.
    ``above``: the figure without it is over the limit, None with no figure; ``complete``: the figure holds every
    unit."""
    many = len(units) > 1
    if no_walk_in:
        why = "the UPS walk-in time is not known" if many else "its walk-in time is not known"
        fix = "Set the walk-in time in the island settings"
    else:
        why = "the ramp limit of the connection can't be read"
        fix = "Correct the ramp limit in the study basis"
    without = "them" if many else "it"
    said = f"{_quoted(units)} {'are' if many else 'is'} not counted, because {why}"
    if above is None:
        return f"{said}. {fix}, then check again"
    if above:
        return (f"{said}. Without {without} the flicker is above the limit. With {without}, it may be lower. "
                f"{fix}, then check again")
    if complete:
        return f"{said}; the flicker is below the limit without {without}"
    return f"{said}. Without {without} the flicker of the units that could be calculated is below the limit"


def _flicker_row(inp: _Inputs) -> dict:
    """The flicker severity the process units cause at the PoC (grid-to-process issue 17,
    ``gridspine.static.flicker``): every unit lumped at the PoC, S_k from ``_poc_sk_mva``, judged on whichever
    of ``pst_limit`` and ``plt_limit`` the profile sets."""
    rid, req = "flicker", "Flicker severity at the PoC from the site's stepping loads"
    unit_target = _target("assets", "Link", None, "flicker_step_mva")
    try:
        from gridspine.drivers.campus_study import flicker_units
        from gridspine.static import flicker as fl
    except ImportError as exc:  # pragma: no cover - build-shape branch
        note = f"The flicker screen needs the grid study engine ({exc})"
        return _row(rid, req, rule=RULE_FLICKER, limit=None, unit="Pst", source=note, project_value=None,
                    verdict="unknown", assumed=True, note=note, section="assets", target=unit_target)
    limits, cited = fl.limits_from_profile(inp.profile)
    if not cited:
        return _row(rid, req, rule=RULE_FLICKER, limit=None, unit="Pst",
                    source=inp.profile_error or "The grid code sets no flicker limit", project_value=None,
                    verdict="unknown", assumed=True, note="The grid code sets no flicker limit",
                    section="assets", target=unit_target)
    lim_assumed = any(c["source"] != "code" for c in cited)
    # Plt equals Pst in this screen, so the smaller limit binds: the row shows that quantity.
    by_pst = limits.pst is not None and (limits.plt is None or limits.pst <= limits.plt)
    limit, unit = (limits.pst, "Pst") if by_pst else (limits.plt, "Plt")
    part = {"pst_limit": "Pst", "plt_limit": "Plt"}
    source = f"{_profile_title(inp)}: " + "; ".join(f"{part[c['key']]}: {c['clause']}" for c in cited)
    units = flicker_units(inp.n, "PoC") if inp.n is not None else None
    env_unit = not_counted = smoothing = None
    if units is not None and inp.envelope is not None:
        import pandas as pd
        from services.adequacy import flicker_inputs as fi

        # What the smoothing screen covers with the power AND the energy left after the backup duty.
        screened = _screened_phases(inp, _ramp_limit(inp)[0], None)
        p_sm = [_taken_off(ph, after) for ph, after in screened] or [0.0] * len(inp.envelope["phases"])
        not_counted = next((words for words in (_not_counted(ph, after) for ph, after in screened) if words), None)
        env_unit = fi.envelope_unit(inp.envelope, p_sm, fi.DEFAULT_XR if inp.poc_xr is None else inp.poc_xr)
        cycles, deciding = env_unit.pop("cycles_per_min"), env_unit.pop("phase")
        if screened and not_counted is None:
            smoothing = _smoothing_words(screened[deciding][0], env_unit)
        env_unit["changes_per_min"] = fl.changes_per_min(cycles) if cycles is not None else None
        units = pd.concat([units, pd.DataFrame([{"unit": env_unit["unit"], "poc": "PoC",
                                                 "step_mva": env_unit["step_mva"],
                                                 "changes_per_min": env_unit["changes_per_min"]}])],
                          ignore_index=True)
    if units is None or units.empty:
        return _row(rid, req, rule=RULE_FLICKER, limit=limit, unit=unit, source=source, project_value=None,
                    verdict="unknown", assumed=True,
                    note="No process unit on this project: the screen reads each unit's Largest power step and "
                         "Changes per minute",
                    section="assets", target=_target("assets", "Link", None, "eh_process"))
    sk = _poc_sk_mva(inp.n)
    fault_assumed = _marking_assumed(inp.marking("fault_level"))
    if sk is None:
        return _row(rid, req, rule=RULE_FLICKER, limit=limit, unit=unit, source=source, project_value=None,
                    verdict="unknown", assumed=True, note="No short-circuit level at the point of connection",
                    section="assets",
                    target=_target("connection", "Bus", (inp.marking("fault_level") or {}).get("entity"),
                                   "eh_sk_mva"))
    labels = {"flicker_step_mva": fl.STEP_LABEL, "flicker_changes_per_min": fl.RATE_LABEL}
    for rec in units.to_dict("records"):
        for field, col in (("flicker_step_mva", "step_mva"), ("flicker_changes_per_min", "changes_per_min")):
            v = _num(rec[col])
            if v is not None and v < 0:
                # One unit's malformed stored input reads as unknown here, not a failed scorecard.
                return _row(rid, req, rule=RULE_FLICKER, limit=limit, unit=unit, source=source,
                            project_value=None, verdict="unknown", assumed=True,
                            note=f"{rec['unit']}: {labels[field]} must be 0 or more, got {v:g}", section="assets",
                            target=_target("assets", "Link", rec["unit"], field))
    study = fl.flicker_table(units, {"PoC": sk}, limits)
    poc = study.pocs.iloc[0]
    by_unit = study.units.set_index("unit")
    missing, outside = list(poc["no_input_units"]), list(poc["outside_range_units"])
    notes, first = [], None
    for name in missing:
        u = by_unit.loc[name]
        fields = [f for f, v in (("flicker_step_mva", u["step_mva"]), ("flicker_changes_per_min",
                                                                       u["changes_per_min"])) if _num(v) is None]
        first = first or (name, fields[0])
        notes.append(f"{name}: " + " and ".join(labels[f] for f in fields)
                     + (" is" if len(fields) == 1 else " are") + " not set")
    for name in outside:
        u = by_unit.loc[name]
        too_fast = 60.0 / u["changes_per_min"] < fl.MIN_INTERVAL_S - fl.TOLERANCE if u["changes_per_min"] else False
        first = first or (name, "flicker_changes_per_min" if too_fast else "flicker_step_mva")
        notes.append(f"{name}: outside the analytic method ({u['note']})")
    known = study.units.dropna(subset=["pst"])
    if first is None and not known.empty:
        first = (known.loc[known["pst"].idxmax(), "unit"], "flicker_step_mva")
    target = _target("assets", "Link", first[0] if first else None, first[1] if first else "flicker_step_mva")
    p, plt = _num(poc["pst"]), _num(poc["plt"])
    if p is not None:
        notes.insert(0, f"Pst {p:.4g}" + (f" (limit {limits.pst:g})" if by_pst else "")
                     + f", Plt {plt:.4g}" + (f" (limit {limits.plt:g})" if limits.plt is not None else ""))
    if limits.pst is None or limits.plt is None:
        notes.append(f"judged on {unit} only: the grid code sets no {'Plt' if by_pst else 'Pst'} limit")
    elif p is not None:
        notes.append(f"{unit} binds: Plt equals Pst for a steady pattern")
    if missing or outside:
        notes.append("a unit without its inputs or outside the method blocks a pass")
    notes.append(f"S_k {sk:g} MVA; {_FLICKER_SCREENING}")
    verdict = {"pass": "pass", "fail": RULE_FLICKER["otherwise"]}.get(poc["verdict"], "unknown")
    if not_counted is not None:
        # Without it the row can still pass; above the limit it is not known whether the battery would help.
        verdict = "pass" if verdict == "pass" else "unknown"
        shown = p if by_pst else plt
        above = None if shown is None else _judge(shown, limit, RULE_FLICKER) != "pass"
        smoothing = _not_counted_words(*not_counted, above, verdict == "pass")
    if smoothing is not None:
        notes.insert(0 if p is None else 1, smoothing)          # it is what moves the result: right after the figures
    row = _row(rid, req, rule=RULE_FLICKER, limit=limit, unit=unit, source=source,
               project_value=p if by_pst else plt, verdict=verdict, assumed=lim_assumed or fault_assumed,
               note="; ".join(notes), section="assets", target=target)
    row["flicker"] = {"sk_mva": sk, "pst": p, "plt": plt, "pst_limit": limits.pst, "plt_limit": limits.plt,
                      "no_input_units": missing, "outside_range_units": outside}
    if env_unit is not None:
        row["flicker"]["envelope"] = env_unit
        row["assumed"] = True
        if inp.poc_xr is None:
            row["xr_assumed"] = True                   # AS-18: the scorecard links to the PoC X/R field
        row["note"] += (f"; GPU envelope (the one row that applies the grid X/R, through the voltage form) after smoothing: {env_unit['p_res_mw']:.3g} MW and "
                        f"{env_unit['q_res_mvar']:.3g} Mvar residual ({env_unit['p_sm_mw']:.3g} MW smoothed), "
                        f"step cos ψ·ΔP + sin ψ·ΔQ = {env_unit['step_mva']:.3g} MVA at {env_unit['changes_per_min']:g} "
                        f"voltage changes/min (two per cycle), {_xr_words(inp)}; tan φ_swing is assumed")
    return row


_MOTOR_START_SCREENING = ("a screening estimate (dU = (S_start · sin φ_start − Q_gfm) / S_sc, the grid's R ignored, "
                          "one motor starting at a time); the start current multiples and starting power factors are "
                          "demo values; above the limit a motor-start load-flow or RMS study is needed")
_MOTOR_FIELDS = ("motor_kw", "start_method", "i_start_pu")


def _poc_sk_min(inp: _Inputs):
    """``(S_k''min MVA, PoC kV)`` from the project's campus description when it states a minimum case of its own
    for a PoC bus (``campus_study._sk_source`` reads SK_CAMPUS: not the bus's S_k'' copied, not the typical
    fallback), else ``(None, None)``."""
    try:
        import yaml
        from gridspine.drivers.campus_study import SK_CAMPUS, _pcc_sk_min, _sk_source
        from gridspine.schema.refusal import load_yaml
    except ImportError:  # pragma: no cover - build-shape branch
        return None, None
    try:
        campus = load_yaml((inp.dir / "campus_electrical" / "campus_input.yaml").read_bytes())
        pcc = campus["campus"]["pcc"]
        bus = pcc.get("pypsa_name")
        if bus not in inp.n.buses.index or not _truthy(inp.n.buses.at[bus, "eh_poc"]):
            return None, None
        if _sk_source(campus, inp.n)[0] != SK_CAMPUS:
            return None, None
        return _pcc_sk_min(pcc), _num(pcc.get("vn_kv"))
    except (OSError, yaml.YAMLError, KeyError, TypeError, ValueError):
        # No, or no readable, campus description: the entered S_k'' is used, and the row says so.
        return None, None


def _process_units(links) -> list[str]:
    """The Links flagged ``eh_process``, by the one flag rule (``process_chain.truthy``)."""
    try:
        from gridspine.drivers.process_chain import truthy
    except ImportError:  # no gridspine in this build: no process units to screen
        return []
    if links is None or "eh_process" not in links.columns:
        return []
    return [u for u in links.index if truthy(links.at[u, "eh_process"])]


def _q_gfm_mvar(inp: _Inputs) -> tuple[float | None, str | None]:
    """The reactive power the grid-forming storage at the PoC can give, Mvar: Σ rating · tan(acos pf_rated) over
    the island's battery units offering grid forming, as the reactive-range row counts it; None when the project
    has no island requirements. A unit without a size or rated power factor counts zero, named in the note."""
    services = _services(inp)
    if services is None:
        return None, None
    have, parts, unstated = 0.0, [], []
    for name, u in services["units"].items():
        if u["kind"] != "bess" or "grid_forming" not in u["services"]:
            continue
        pf = _num(inp.island["units"][name].get("values", {}).get("pf_rated"))
        rating, _ = _unit_rating(inp.n, name)
        if pf is None or not rating or not 0 < pf <= 1:
            unstated.append(name)
            continue
        q = rating * math.tan(math.acos(pf))
        have += q
        parts.append(f"{name} {q:.3g} Mvar")
    note = (f"Q_gfm {have:.4g} Mvar ({', '.join(parts) or 'no grid-forming storage'}) as rating × tan(acos rated "
            "power factor), an assumed capability")
    if unstated:
        note += f"; {', '.join(unstated)} counted zero: no size or no rated power factor"
    return have, note


def _motor_start_rows(inp: _Inputs) -> list[dict]:
    """The voltage change at the PoC when each process unit's motor starts (grid-to-process issue 18,
    ``gridspine.static.motor_start``): one row per process unit, for its own start method, judged on the
    profile's ``rvc_limit_pct``. With no process unit, one ``unknown`` row says so."""
    req = "Voltage change at the PoC when the unit's motor starts"
    unit_target = _target("assets", "Link", None, "motor_kw")
    try:
        import pandas as pd
        from gridspine.schema.contracts import ContractError
        from gridspine.static import motor_start as ms
    except ImportError as exc:  # pragma: no cover - build-shape branch
        note = f"The motor-start screen needs the grid study engine ({exc})"
        return [_row("motor_start", req, rule=RULE_MOTOR_START, limit=None, unit="% of nominal", source=note,
                     project_value=None, verdict="unknown", assumed=True, note=note, section="assets",
                     target=unit_target)]
    limit, clause = ms.limit_from_profile(inp.profile)
    source = (f"{_profile_title(inp)}: {clause}" if limit is not None
              else inp.profile_error or "The grid code sets no rapid-voltage-change limit")
    lim = (inp.profile or {}).get("rvc_limit_pct")
    lim_assumed = limit is None or lim.get("source") != "code"
    links = inp.n.links if inp.n is not None else None
    process = _process_units(links)
    if not process:
        return [_row("motor_start", req, rule=RULE_MOTOR_START, limit=limit, unit="% of nominal", source=source,
                     project_value=None, verdict="unknown", assumed=True,
                     note="No process unit on this project: the screen reads each unit's Motor rating and Start "
                          "method",
                     section="assets", target=_target("assets", "Link", None, "eh_process"))]
    units = pd.DataFrame({"unit": process, "poc": "PoC",
                          **{c: [links.at[u, c] if c in links.columns else None for u in process]
                             for c in _MOTOR_FIELDS}})
    sk_min, vn = _poc_sk_min(inp)
    sources = {"PoC": ms.Source(sk_mva=_poc_sk_mva(inp.n), sk_min_mva=sk_min,
                                vn_kv=vn if vn is not None else _poc_vn_kv(inp.n))}
    q_gfm, q_note = _q_gfm_mvar(inp)
    fault_assumed = _marking_assumed(inp.marking("fault_level"))
    rows = []
    for rec in units.to_dict("records"):
        rid, name = f"motor_start:{rec['unit']}", rec["unit"]
        try:
            r = ms.motor_start_table(pd.DataFrame([rec]), sources, {"PoC": q_gfm}, limit).iloc[0]
        except ContractError as exc:
            # One unit's malformed stored input reads as unknown on its own row, not a failed scorecard.
            rows.append(_row(rid, f"{req}: {name}", rule=RULE_MOTOR_START, limit=limit, unit="% of nominal",
                             source=source, project_value=None, verdict="unknown", assumed=True, note=str(exc),
                             section="assets", target=_target("assets", "Link", name, "motor_kw")))
            continue
        d = _num(r["du_pct"])
        if r["note"] == ms.NO_SK:
            target = _target("connection", "Bus", (inp.marking("fault_level") or {}).get("entity"), "eh_sk_mva")
        else:
            # A missing input first, else the start method: the lever on the voltage change.
            field = "motor_kw" if d is None and _num(rec["motor_kw"]) is None else "start_method"
            target = _target("assets", "Link", name, field)
        notes = [r["note"]]
        own_k = _num(rec["i_start_pu"])
        # What a computed value rests on, and what would help a failed start (integrated design, issue 28).
        rests_on = [] if d is None else ms.assumed_inputs(own_k, limit is not None and lim_assumed, fault_assumed)
        options = ms.start_method_options(rec, sources["PoC"], q_gfm, limit) if r["verdict"] == "fail" else []
        remedy = ms.remedy_text(options, limit, own_k)
        if remedy:
            # Directly after the result: the table's note goes on with the short-circuit level it used.
            basis = ms.short_circuit_power(sources["PoC"])[-1]
            head, _, tail = r["note"].partition(f"; {basis}")
            notes = [head, remedy, f"Assumed data behind this result: {', '.join(rests_on)}.", basis + tail]
        if d is not None:
            notes += [q_note] if q_note else []
            notes.append(_MOTOR_START_SCREENING)
        verdict = {"pass": "pass", "fail": RULE_MOTOR_START["otherwise"]}.get(r["verdict"], "unknown")
        # A computed value rests on the demo start multiples and power factors, so it is always assumed.
        row = _row(rid, f"{req}: {name}", rule=RULE_MOTOR_START, limit=limit, unit="% of nominal", source=source,
                   project_value=None if d is None else round(d, 4), verdict=verdict,
                   assumed=lim_assumed or fault_assumed or d is not None, note="; ".join(notes), section="assets",
                   target=target)
        row["motor_start"] = {k: (r[k] if isinstance(r[k], str) or r[k] is None else _num(r[k]))
                              for k in ("motor_kw", "start_method", "start_multiple", "start_pf", "s_start_mva",
                                        "q_gfm_mvar", "sk_mva", "sk_case", "c", "s_sc_mva", "du_pct")}
        row["motor_start"].update(options=options, remedy=remedy, assumed_inputs=rests_on)
        rows.append(row)
    return rows


#: The P–V/Q–V placeholders when neither the profile nor the user sets a least margin (GK A, 28 Oct).
GENERIC_PV_MARGIN_PCT = 5.0
GENERIC_QV_MARGIN_MVAR = 0.0
_VS_PLACEHOLDER = "planning practice placeholder, not a requirement of this project's grid code"
_VS_SCREENING = "A screening estimate: an RMS study gives the binding answer."
_VS_NO_NOSE = "the sweep did not reach the nose"
_VS_NO_QMIN = "the sweep did not reach the Q–V minimum"
#: Why both rows leave the scorecard on an off-grid project.
VS_OFF_GRID = "off-grid, so there is no grid connection to check"
_VS = {
    "voltage_stability_pv": {"req": "Voltage stability margin (P–V)", "key": "pv_margin_min_pct",
                             "generic": GENERIC_PV_MARGIN_PCT, "unit": "% of planned load", "rule": RULE_PV,
                             "value": "margin_pct", "bound": "nose_is_lower_bound", "no_bound": _VS_NO_NOSE,
                             "placeholder": f"P–V margin of at least {GENERIC_PV_MARGIN_PCT:g} % of the planned "
                                            f"load, {_VS_PLACEHOLDER}"},
    "voltage_stability_qv": {"req": "Voltage stability margin (Q–V)", "key": "qv_margin_min_mvar",
                             "generic": GENERIC_QV_MARGIN_MVAR, "unit": "Mvar", "rule": RULE_QV,
                             "value": "q_margin_mvar", "bound": "qmin_at_sweep_edge", "no_bound": _VS_NO_QMIN,
                             "placeholder": "Q–V margin of at least 0 Mvar (the Q–V curve's minimum at or below "
                                            f"zero injection at the operating voltage), {_VS_PLACEHOLDER}"},
}


def _vs_blank_reason(rid: str, row) -> str:
    """Why a period has no value for the row, in plain words, from the period's own record: the nose below the
    planned load, the load flow at the planned load not solving (the engine's note), else that no Q–V point solved."""
    if rid != "voltage_stability_qv":
        return "the check gave no P–V margin"
    engine = row["engine_note"] if isinstance(row.get("engine_note"), str) else ""
    if str(row["nose_below_planned"]) == "True":
        cause = "the grid connection can't carry the planned load (its maximum power is below it)"
    elif "did not converge" in engine:
        cause = "the load flow at the planned load did not solve"
    else:
        cause = "no Q–V point could be solved"
    return f"no Q–V margin, because {cause}"


def _vs_limit(inp: _Inputs, spec: dict) -> tuple[float | None, str, bool]:
    """(least margin, its source, assumed): the profile's own key (the row cites the profile), else
    ``_limit_from`` (the user's limit, the ledger row, else the placeholder)."""
    lim = (inp.profile or {}).get(spec["key"])
    if isinstance(lim, dict) and _num(lim.get("value")) is not None:
        return (float(lim["value"]), f"{_profile_title(inp)}: {lim.get('clause') or spec['key']}",
                lim.get("source") != "code")
    return _limit_from(inp, spec["key"], spec["generic"], spec["placeholder"])


def judge_bounded(periods: list[tuple], limit: float, rule: dict) -> tuple[str, tuple]:
    """The verdict of per-period margins ``[(period, value, is_lower_bound)]`` against ``limit``, worst period
    first: a found value is judged by ``rule``; a lower bound at or above the limit passes (the margin is at
    least that), one below it is ``unknown``, never ``otherwise``, since it says nothing about the margin.
    Returns ``(verdict, the period shown)``: the worst warning period, else the worst bound below the limit,
    else the worst period."""
    judged = [(per, v, b, (("pass" if v >= limit - rule["tolerance"] else "unknown") if b
                           else _judge(v, limit, rule))) for per, v, b in periods]
    for want in (rule["otherwise"], "unknown", "pass"):
        hit = [j for j in judged if j[3] == want]
        if hit:
            return want, min(hit, key=lambda j: j[1])[:3]
    raise ValueError("no period to judge")


#: What a screening row says before the reason, when it stays below its limit on links that may be one connection.
SPLIT_SCREEN_NOTE = "Links that may be one connection count as two here, which may be the only cause: "

#: What the run writes on a screen it did not evaluate for that reason (``campus_study.SCREEN_UNJUDGED_NOTE``).
SPLIT_SCREEN_OPEN = "links that may be one connection count as two"


def _links_not_stated(rows: list[dict], ce, run: pathlib.Path, meta: dict) -> list[dict]:
    """The rows of a screen on a run that does not say whether two links are one connection (``meta``'s
    ``unstated_connections``, or a run from before it was recorded): a pass reads unknown without its value, a
    row over its limit stays, each with the reason and the way to the field that settles it."""
    said = meta.get("unstated_connections")
    said = said if isinstance(said, dict) else {}
    why = said.get("reason")
    if not why and any(r["verdict"] == "pass" for r in rows) and ce.unstated_not_recorded(run):
        why = ce.UNSTATED_NOT_RECORDED
    links = said.get("links")
    for row in rows if why else ():
        if row["verdict"] == "pass":
            row.update(verdict="unknown", project_value=None, note=f"Not judged: {why}")
            row.pop("project_value_is_lower_bound", None)
        elif row["verdict"] in ("warn", "fail"):
            row["note"] = f"{SPLIT_SCREEN_NOTE}{why} {row['note']}"
        elif SPLIT_SCREEN_OPEN in row["note"]:           # the run already kept its "clear" from counting
            row["note"] = f"Not judged: {why}"
        else:
            continue
        if links:
            row["target"] = _target("connection", "Link", str(links[0]), "physical_connection")
    return rows


def _vs_rows(inp: _Inputs) -> list[dict]:
    """The P–V and Q–V margins at the PoC (study harness issue 18, ``campus_study.voltage_stability_campus``),
    worst over the campus run's periods, each against its least margin: screening, so below warns."""
    import pandas as pd

    target = _target("connection", "Bus", (inp.marking("fault_level") or {}).get("entity"), "eh_sk_mva")
    try:
        from gridspine.drivers.campus_study import NO_SK_MIN, VOLTAGE_STABILITY_CSV, VS_NO_OPERATING_POINT
    except ImportError as exc:  # pragma: no cover - build-shape branch
        note = f"The voltage stability screen needs the grid study engine ({exc})"
        return [_row(rid, spec["req"], rule=spec["rule"], limit=None, unit=spec["unit"], source=note,
                     project_value=None, verdict="unknown", assumed=True, note=note, section="connection",
                     target=target) for rid, spec in _VS.items()]
    from services import campus_electrical_service as ce

    run = inp.dir / ce.SUBDIR / "run"
    error = ce.closed_now(run) or _read_json(run / ce.VOLTAGE_STABILITY_ERROR)
    reason, frame = None, None
    if isinstance(error, dict):
        text = str(error.get("error") or "")
        reason = ("No minimum short-circuit power entered at the PCC: the screen needs the grid's weakest state"
                  if text == NO_SK_MIN else text if text == ce.NOT_CALCULATED else f"The P–V/Q–V screen could not run: {text}")
    elif not (run / ce.VOLTAGE_STABILITY_META).is_file() or not (run / VOLTAGE_STABILITY_CSV).is_file():
        reason = "No grid study with the voltage stability check yet: run the grid study"
    else:
        frame = pd.read_csv(run / VOLTAGE_STABILITY_CSV)
        bad = frame[frame["verdict"] != "solved"]
        if not bad.empty:
            r = bad.iloc[0]
            why = ("no operating point" if r["verdict"] == VS_NO_OPERATING_POINT
                   else "the intact case does not solve")
            reason = f"Period {int(r['period'])}: {why} ({r['note']})"
        elif frame.empty:
            reason = "The campus run has no period to screen"
    rows = []
    for rid, spec in _VS.items():
        limit, source, _ = _vs_limit(inp, spec)
        common = dict(rule=spec["rule"], limit=limit, unit=spec["unit"], source=source, assumed=True,
                      section="connection", target=target)
        if reason is not None:
            rows.append(_row(rid, spec["req"], project_value=None, verdict="unknown",
                             note=f"{reason}. {_VS_SCREENING}", **common))
            continue
        # A flag read back as anything but True/False (a blank cell) is no answer, never a bound.
        blank = [int(r["period"]) for _, r in frame.iterrows()
                 if not math.isfinite(float(r[spec["value"]])) or str(r[spec["bound"]]) not in ("True", "False")]
        periods = [(int(r["period"]), float(r[spec["value"]]), str(r[spec["bound"]]) == "True")
                   for _, r in frame.iterrows()]
        if blank:
            gap = _vs_blank_reason(rid, frame[frame["period"] == blank[0]].iloc[0])
            rows.append(_row(rid, spec["req"], project_value=None, verdict="unknown",
                             note=f"Period {blank[0]}: {gap}. {_VS_SCREENING}", **common))
            continue
        verdict, (period, value, bound) = judge_bounded(periods, limit, spec["rule"])
        shown = f"≥ {value:.4g}" if bound else f"{value:.4g}"
        words = {"pass": "within the screening margin", "warn": "below the screening margin",
                 "unknown": spec["no_bound"]}[verdict]
        r = frame[frame["period"] == period].iloc[0]
        note = (f"Worst period {period}: {shown} {spec['unit']}, {words}; planned load {r['planned_mw']:.4g} MW "
                f"({r['note']}). {_VS_SCREENING}")
        row = _row(rid, spec["req"], project_value=round(value, 4), verdict=verdict, note=note, **common)
        row["project_value_is_lower_bound"] = bound
        row["period"] = period
        rows.append(row)
    return _links_not_stated(rows, ce, run, _read_json(run / ce.VOLTAGE_STABILITY_META) or {})


# ── the SSTI and sub-synchronous screens (grid-compliance GC-08, TRGC 19, 20) ──

SSTI_SCREENING = "This is a screening. The EMT study gives the binding answer."
#: The engine's own comparisons, exactly (tolerance 0): UIF above the threshold flags (equal clears); a torsional
#: margin below the clearance flags. The row takes the engine's verdict; the rule lets a checker recompute it.
RULE_UIF = {"comparator": "<=", "otherwise": "warn", "tolerance": 0.0}
RULE_SUBSYNC = {"comparator": ">=", "otherwise": "warn", "tolerance": 0.0}
SSTI_UIF, SUBSYNC_SR, SSCI = "ssti_uif", "subsync_series_resonance", "ssci"
_SSTI_REQ = {SSTI_UIF: "Sub-synchronous torsional interaction: unit interaction factor (TRGC 19)",
             SUBSYNC_SR: "Sub-synchronous resonance: series resonance against torsional modes (TRGC 20)",
             SSCI: "Sub-synchronous control interaction (TRGC 20)"}
#: The engine's verdict → the row's: a flag warns (screening), a clear passes, and a screen that
#: could not decide (``check``: no torsional modes; ``not evaluated``) is unknown with its reason.
#: Any other verdict is unknown with the raw string (fail closed, GK A2 R2).
SSTI_VERDICTS = {SSTI_UIF: {"flag": "warn", "clear": "pass", "not evaluated": "unknown"},
                 SUBSYNC_SR: {"flag": "warn", "clear": "pass", "check": "unknown", "not evaluated": "unknown"}}
#: The rows scanned from the PCC: off-grid there is no PCC to scan from, so they leave the scorecard.
SUBSYNC_PCC_ROWS = (SUBSYNC_SR, SSCI)
SUBSYNC_OFF_GRID = "off-grid, so there is no grid connection to scan from"
#: Why the UIF row is unknown on an off-grid project whose tie is open: the screen counts the
#: grid's infeed in every fault level, which understates the islanded UIF.
SSTI_ISLAND = "the screen counts the grid's infeed; the islanded case is not evaluated"
#: A judged UIF row's scope (GK A2 R4d) on a campus the run did not screen islanded (no island rows).
SSTI_GRID_ONLY = "the grid-connected state only"
#: The scope on a campus the run screened islanded (GC-08e): both states for a grid project, the island
#: alone for an islanded one. These notes take UX 29's sentence shape; GC-08g moves the rest of the set to it.
SSTI_BOTH_STATES = "the grid-connected and islanded states"
SSTI_ISLAND_ONLY = "the islanded state only"
#: A run with island rows whose record has no islanded verdict (written before the card judged them, GC-08b):
#: never judged on its grid rows alone.
SSTI_ISLAND_PREDATES = "This run was saved before islanded cases were judged. Run the grid study again"
#: Any disagreement between the run's island rows and its record: one plain line; the cause goes to the log
#: (UX 29, UX-RULES-1122).
SSTI_ISLAND_UNCHECKED = ("The islanded UIF result could not be checked: the run's results are incomplete or disagree with each "
                         "other. Run the grid study again")
#: An island bus no synchronous machine feeds (the engine's ``NO_ISLAND_SOURCE``): no UIF there.
SSTI_ISLAND_UNFED = "no synchronous machine feeds {it} with the grid out"
#: The UIF table's judged roles: a converter bus with the grid in, and an island converter bus with the grid
#: out. ``UIF_ROLE_ISLAND`` is ``gridspine.static.ssti_uif.ROLE_ISLAND`` (a test holds them equal, and pins the
#: tuple whole); the second island role is the one GC-08b wrote, so a saved run of that time still reads its
#: island rows (GC-08e, GK A2 C4).
UIF_ROLE_GRID = "converter bus"
UIF_ROLE_ISLAND = "island converter bus"
UIF_ROLES_ISLAND = (UIF_ROLE_ISLAND, "island converter bus (not judged)")
SSCI_REASON = "not evaluated: converter damping not modelled"
NO_MODES = "no torsional modes given"
UIF_CHANGED = "the UIF threshold changed since the run: rerun the grid study"
CLEARANCE_CHANGED = "the torsional clearance changed since the run: rerun the grid study"
#: The UIF table's columns the worst row is read from (the UIF, then where it sits).
UIF_ROW_COLUMNS = ("uif", "bus", "case", "machine")
#: The resonance table's columns the least-margin row's note names.
SUBSYNC_ROW_COLUMNS = ("f_comp_hz", "mode_hz", "machine", "case")
SSTI_RECORD_UNREADABLE = "The SSTI screens' record is unreadable: rerun the grid study"


def _finite_number(v) -> float | None:
    """A JSON number that is finite (never a bool or a numeric string: the engine writes numbers)."""
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return None
    return float(v)


def _ssti_shown(v) -> str:
    """A value the run wrote, as a note shows it: plainly, with an empty or blank cell named (GC-08c: never
    "( )")."""
    if v is None or (isinstance(v, float) and math.isnan(v)) or (isinstance(v, str) and not v.strip()):
        return "an empty value"
    if not isinstance(v, (str, int, float)):
        return "an unreadable value"
    return str(v)


def _ssti_unchecked(rid: str, what: str, cause: str, unknown: dict) -> dict:
    """A screening row whose run disagrees with itself or holds a value the card cannot read: one plain line
    on the card, the cause in the log (UX 29, UX-RULES-1122, GC-08g)."""
    logger.warning("SSTI %s: the result could not be checked: %s", what, cause)
    return _row(rid, _SSTI_REQ[rid], note=_ssti_say(
        f"The {what} result could not be checked: the run's results are incomplete or disagree with each other. "
        "Run the grid study again"), **unknown)


def _ssti_verdict(screen: dict, verdicts: dict) -> tuple[str | None, str | None]:
    """(the run's verdict, None) when it is one the map reads, else (None, why the row is unknown). A blank,
    non-string or unknown verdict is refused, never raised on (GK A2 R2, B1)."""
    verdict = screen.get("verdict")
    if not isinstance(verdict, str):
        return None, ("The screen gave no verdict" if verdict is None else "The screen's verdict is unreadable")
    if not verdict.strip():
        return None, "The screen gave no verdict"
    if verdict not in verdicts:
        return None, f"The screen returned {verdict}"
    return verdict, None


def _ssti_notes(notes) -> str:
    """The engine's notes as one reason: a string is one note; a list joins its string entries, skipping
    blank ones as ``_subsync_reasons`` does (GC-08c); anything else reads unreadable (B4)."""
    if notes is None:
        return ""
    if isinstance(notes, str):
        return ssti_words(notes.strip())
    if not isinstance(notes, list):
        return "the screen's notes are unreadable"
    return "; ".join(ssti_words(x.strip()) if isinstance(x, str) else "an unreadable note"
                     for x in notes if not isinstance(x, str) or x.strip())


#: The engine's note for a normal case not given names its input field (``pcc.sk_normal_mva``); the app names
#: none, so the scorecard and the pack say it in words (GC-08c, UX; the harmonic panel's ``_scan_note``).
SSTI_NO_NORMAL = "no normal short-circuit level is entered, so the normal case is not scanned"
#: The engine's scope note, said without its bracketed clause (GC-08c, UX).
SSTI_NO_MACHINES = "the scan covers the network's branches, banks and grid only, not synchronous machine impedance"


def ssti_words(note: str) -> str:
    """An engine note in the app's words: each "; " clause that names an input field, or brackets its
    scope, is said plainly."""
    try:
        from gridspine.static.harmonic_scan import NO_NORMAL
        from gridspine.static.subsync_scan import NO_MACHINES
    except ImportError:  # pragma: no cover - build-shape branch
        return note
    said = {NO_NORMAL: SSTI_NO_NORMAL, NO_MACHINES: SSTI_NO_MACHINES}
    return "; ".join(said.get(c, c) for c in note.split("; "))


def _subsync_reasons(resonance, series: str, verdict: str) -> str:
    """The engine's own reasons for a series-resonance verdict with no judged margin (GK A2 B7, GC-TEXT-1): the
    distinct notes on the series rows that carry that verdict, as plain text, in the run's order."""
    import pandas as pd

    if resonance is None or not {"kind", "verdict", "note"} <= set(resonance.columns):
        return ""
    rows = resonance[(resonance["kind"].astype(str) == series) & (resonance["verdict"].astype(str) == verdict)]
    seen: list[str] = []
    for v in rows["note"]:
        text = "" if pd.isna(v) else ssti_words(v.strip()) if isinstance(v, str) else "an unreadable note"
        if text and text not in seen:
            seen.append(text)
    return "; ".join(seen)


def _ssti_hz(v) -> float | None:
    """A frequency or margin the run wrote: a finite number, never a bool (B2, B3)."""
    import pandas as pd

    return None if pd.api.types.is_bool(v) else _num(v)


def _ssti_say(text: str) -> str:
    """A screening row's note: each "; " clause of ``text`` as its own sentence, then the screening caveat
    (GC-08c, UX: short sentences, never a "; " chain)."""
    clauses = [c.strip().rstrip(".").strip() for c in text.split("; ")]
    clauses = [c for c in clauses if c] or ["no reason given"]
    return " ".join(f"{c[0].upper()}{c[1:]}." for c in clauses) + f" {SSTI_SCREENING}"


def _ssti_limit_source(screen: dict, what: str) -> tuple[str, bool]:
    """(the source of the limit the run judged on, assumed): the profile clause the run cited, else the
    assumed screening default. Read from the run's meta only, never from today's profile, whose title
    may have changed since the run (GK A2 R1; the profile id in the meta is GC-08b)."""
    clause, source = screen.get("clause"), screen.get("source")
    if source == "code" and clause:
        return str(clause), False
    if clause:
        return f"{clause} ({source or 'assumed'})", True
    if source == "code":
        return f"The grid code's {what}, its clause not recorded by the run (assumed)", True
    return f"Assumed screening {what} (the grid code sets none)", True


def _profile_moved(inp: _Inputs, key: str, default: float, judged_on, changed: str) -> str | None:
    """Why the run's limit no longer stands, or None: today's profile sets ``key`` (or its absence the
    ``default``) to other than what the run judged on, compared exactly (GK #1386 A3: the engine judged on
    the profile's value as written), or today's profile or its key is unreadable (GK #1390 F2)."""
    if inp.profile is None:
        return f"today's grid-code profile is unreadable ({inp.profile_error}): its limit is unknown"
    lim = inp.profile.get(key)
    if lim is None:
        now = default
    elif isinstance(lim, dict):
        now = _finite_number(lim.get("value"))
    else:
        now = None
    # a None ``now`` never equals the run's limit, which the callers checked is a finite number
    return changed if now != judged_on else None


def _uif_row(inp: _Inputs, screen: dict, table, common: dict, case: str = "grid") -> dict:
    """The UIF row from the run's meta ``screen`` and UIF table (GK A2 R1, R2, R9), for a project in ``case``
    (``grid_case``). On a campus the run screened islanded the row judges the rows ``uif_judged`` picks: the
    worst over both states for a grid project, the island alone for an islanded one (GC-08e)."""
    import pandas as pd

    try:
        from gridspine.static.ssti_uif import DEFAULT_THRESHOLD, ISLAND_CASES, PROFILE_KEY
    except ImportError as exc:  # pragma: no cover - build-shape branch
        return _row(SSTI_UIF, _SSTI_REQ[SSTI_UIF], project_value=None, verdict="unknown",
                    note=_ssti_say(f"The SSTI screens need the grid study engine ({exc})"), **common)

    limit = _finite_number(screen.get("threshold"))
    source, assumed_limit = _ssti_limit_source(screen, "threshold")
    unknown = dict(common, limit=limit, source=source, unit="UIF", project_value=None, verdict="unknown")
    verdict, why = _ssti_verdict(screen, SSTI_VERDICTS[SSTI_UIF])
    if why:
        return _ssti_unchecked(SSTI_UIF, "UIF", why, unknown)
    if verdict == "not evaluated":
        why = _ssti_notes(screen.get("notes")) or "the screen was not evaluated"
        return _row(SSTI_UIF, _SSTI_REQ[SSTI_UIF], note=_ssti_say(why),
                    **dict(unknown, verdict=SSTI_VERDICTS[SSTI_UIF][verdict]))
    worst = _finite_number(screen.get("worst_uif"))
    if limit is None or worst is None:
        bad = "threshold" if limit is None else "worst UIF"
        raw = screen.get("threshold" if limit is None else "worst_uif")
        return _ssti_unchecked(SSTI_UIF, "UIF", f"the run's {bad} is not a finite number ({_ssti_shown(raw)})",
                               unknown)
    if moved := _profile_moved(inp, PROFILE_KEY, DEFAULT_THRESHOLD, limit, UIF_CHANGED):
        return _row(SSTI_UIF, _SSTI_REQ[SSTI_UIF], note=_ssti_say(moved), **unknown)
    # GC-08e: the rows the card judges (``uif_judged``, which the pack reads too): the converter-bus rows and,
    # on a campus the run screened islanded, the island rows; an islanded project's island rows alone
    chosen = table[uif_judged(table, case)] if table is not None else None
    in_island = uif_island(chosen) if chosen is not None else None
    island_rows = chosen[in_island] if chosen is not None else None
    judged = chosen[~in_island] if chosen is not None else None
    alone = uif_islanded(table, case) == "screened"
    pairs, flagged, scope, unfed = [], False, SSTI_GRID_ONLY, []
    if alone:
        missing = [c for c in UIF_ROW_COLUMNS if c not in island_rows]
        if missing:
            return _row(SSTI_UIF, _SSTI_REQ[SSTI_UIF],
                        note=_ssti_say(f"The run's UIF table has no {', '.join(missing)} column"), **unknown)
    else:
        if judged is None or judged.empty:
            return _row(SSTI_UIF, _SSTI_REQ[SSTI_UIF],
                        note=_ssti_say("The run wrote no UIF rows at a converter bus"), **unknown)
        # The worst row names where the worst UIF sits; a table that cannot say so, or that disagrees with the
        # meta's worst UIF, reads unknown rather than naming the wrong bus (GK A2 R2).
        missing = [c for c in UIF_ROW_COLUMNS if c not in judged]
        if missing:
            return _row(SSTI_UIF, _SSTI_REQ[SSTI_UIF],
                        note=_ssti_say(f"The run's UIF table has no {', '.join(missing)} column"), **unknown)
        uifs = [None if pd.api.types.is_bool(v) else _num(v) for v in judged["uif"]]
        if any(u is None for u in uifs):
            bad = next(v for v, u in zip(judged["uif"], uifs) if u is None)
            return _ssti_unchecked(SSTI_UIF, "UIF", "the run's UIF table has a UIF that is not a finite number "
                                   f"({_ssti_shown(bad)})", unknown)
        if max(uifs) != worst:
            return _ssti_unchecked(SSTI_UIF, "UIF", f"the run's UIF table's worst UIF {max(uifs):.6g} is not the "
                                   f"worst UIF {worst:.6g} its record gives", unknown)
        if (worst > limit) != (verdict == "flag"):
            return _ssti_unchecked(SSTI_UIF, "UIF", f"the run's worst UIF {worst:.6g} contradicts its verdict "
                                   f"{_ssti_shown(verdict)} against the threshold {limit:g}", unknown)
        pairs, flagged = list(zip(uifs, (r for _, r in judged.iterrows()))), verdict == "flag"
    if island_rows is None or island_rows.empty:
        if screen.get("island_verdict", "not evaluated") != "not evaluated":
            return _uif_unchecked(
                f"the record gives the islanded verdict {_ssti_shown(screen.get('island_verdict'))}, but the UIF "
                "table has no islanded rows", unknown)
    else:
        island = _uif_island(screen, island_rows, limit)
        if island == SSTI_ISLAND_PREDATES:
            return _row(SSTI_UIF, _SSTI_REQ[SSTI_UIF], note=_ssti_say(island), **unknown)
        if isinstance(island, str):
            return _uif_unchecked(island, unknown)
        island_verdict, island_pairs, unfed = island
        if alone:
            pairs, flagged, scope = island_pairs, island_verdict == "flag", SSTI_ISLAND_ONLY
        else:
            pairs, flagged, scope = pairs + island_pairs, flagged or island_verdict == "flag", SSTI_BOTH_STATES
        if not flagged and island_verdict == "not evaluated":
            return _row(SSTI_UIF, _SSTI_REQ[SSTI_UIF], note=_ssti_say(_uif_unfed(unfed)), **unknown)
    # the first worst row on a tie: the grid rows come first, as the run wrote them
    value, top = max(pairs, key=lambda p: p[0])
    blank = [c for c in UIF_ROW_COLUMNS[1:] if pd.isna(top[c]) or not str(top[c]).strip()]
    if blank:
        return _ssti_unchecked(SSTI_UIF, "UIF", f"the run's UIF table's worst row has no {', '.join(blank)}",
                               unknown)
    against = "the assumed screening threshold" if assumed_limit else "the threshold"
    words = "above" if flagged else "at or below"
    from services.grid_compliance.ssti_source import _text

    where = (f"islanded, {ISLAND_CASES.get(str(top['case']), top['case'])}"
             if str(top["role"]) in UIF_ROLES_ISLAND else top["case"])
    shown, bound = ssti_apart(value, limit)  # the note is the pack's caption: never "0.1 above 0.1"
    note = (f"Worst UIF {shown} · bus {_text(top['bus'])} · {where} fault level · machine "
            f"{_text(top['machine'])}. This is {words} {against} {bound}, so "
            + ("an EMT SSTI study is warranted" if flagged else "no EMT SSTI study is indicated")
            + f" for {scope}. " + (f"{_uif_unfed(unfed)}. " if unfed else "") + SSTI_SCREENING)
    return _row(SSTI_UIF, _SSTI_REQ[SSTI_UIF], limit=limit, source=source, unit="UIF", rule=RULE_UIF,
                project_value=value, verdict=SSTI_VERDICTS[SSTI_UIF]["flag" if flagged else "clear"], note=note,
                **{k: v for k, v in common.items() if k not in ("limit", "source", "unit", "rule")})


def ssti_apart(x: float, y: float) -> tuple[str, str]:
    """``x`` and the limit ``y`` it is judged against, in four significant figures, with more where four would
    print two different values alike (GK A2 B3: 0.10004 against 0.1 never reads "0.1"). The pack's cells and
    the islanding UIF notes share it."""
    figures = 4
    a, b = f"{x:.{figures}g}", f"{y:.{figures}g}"
    while a == b and x != y and figures < 17:
        figures += 1
        a, b = f"{x:.{figures}g}", f"{y:.{figures}g}"
    return a, b


def _uif_unchecked(cause: str, unknown: dict) -> dict:
    """The UIF row when the run's island rows and its record disagree: one plain line on the card, the cause
    in the log (UX-RULES-1122)."""
    logger.warning("SSTI UIF: the islanded result could not be checked: %s", cause)
    return _row(SSTI_UIF, _SSTI_REQ[SSTI_UIF], note=_ssti_say(SSTI_ISLAND_UNCHECKED), **unknown)


def _uif_unfed(buses: list[str]) -> str:
    """Why the islanded UIF is missing at ``buses``: no machine feeds them with the grid out."""
    many = len(buses) > 1
    return (f"The islanded UIF is not evaluated at bus{'es' if many else ''} {', '.join(buses)}: "
            + SSTI_ISLAND_UNFED.format(it="them" if many else "it"))


def _uif_island(screen: dict, island, limit: float):
    """The island rows checked against the run's record, as the grid rows are (GK A2 R2, GC-08e C7): (the
    islanded verdict, the (UIF, row) pairs with a finite UIF, the buses no machine feeds islanded), or why
    the row is unknown. A run whose record has no islanded verdict predates it (``SSTI_ISLAND_PREDATES``)."""
    import pandas as pd

    from services.grid_compliance.ssti_source import _text

    if "island_verdict" not in screen:
        return SSTI_ISLAND_PREDATES
    verdict = screen["island_verdict"]
    if not isinstance(verdict, str) or verdict not in SSTI_VERDICTS[SSTI_UIF]:
        return f"the screen returned {_ssti_shown(verdict)} for the islanded case"
    raw = screen.get("island_worst_uif")
    worst = _finite_number(raw)
    if raw is not None and worst is None:
        return f"the islanded worst UIF is not a finite number ({_ssti_shown(raw)})"
    pairs, unfed = [], []
    for _, r in island.iterrows():
        v = r["uif"]
        u = None if pd.api.types.is_bool(v) else _num(v)
        if u is not None:
            pairs.append((u, r))
        elif not isinstance(v, str) and pd.isna(v) and str(r.get("verdict")) == "not evaluated":
            if _text(r["bus"]) not in unfed:
                unfed.append(_text(r["bus"]))
        else:
            return f"the UIF table has an islanded UIF that is not a finite number ({_ssti_shown(v)})"
    top = max((u for u, _ in pairs), default=None)

    def num(x):
        return "no value" if x is None else f"{x:.6g}"

    if top != worst:
        return (f"the UIF table's worst islanded UIF {num(top)} is not the worst islanded UIF "
                f"{num(worst)} the record gives")
    expect = "flag" if worst is not None and worst > limit else "not evaluated" if unfed or worst is None else "clear"
    if verdict != expect:
        return (f"the worst islanded UIF {num(worst)} contradicts the islanded verdict "
                f"{_ssti_shown(verdict)} against the threshold {limit:g}")
    return verdict, pairs, unfed


def uif_island(table):
    """True on the UIF table's island rows (the grid out, GC-08b), under either role a run has written them;
    none in a table without roles."""
    import pandas as pd

    if table is None or "role" not in table:
        return pd.Series(False, index=getattr(table, "index", None), dtype=bool)
    return table["role"].astype(str).isin(UIF_ROLES_ISLAND)


def uif_judged(table, case: str):
    """True on the UIF rows the card judges for a project in ``case`` (``grid_case``), which the pack prints
    judged (GC-08e, GK A2 C1): the converter-bus rows and the island rows, or the island rows alone for an
    islanded project when the run wrote any. Islanded with no island rows (a run before GC-08b), the
    converter-bus rows stay, and the card reads them unknown (``SSTI_ISLAND``)."""
    import pandas as pd

    if table is None or "role" not in table:
        return pd.Series(False, index=getattr(table, "index", None), dtype=bool)
    island = uif_island(table)
    if uif_islanded(table, case) == "screened":
        return island
    return (table["role"].astype(str) == UIF_ROLE_GRID) | island


def uif_islanded(table, case: str) -> str | None:
    """How the run screened an islanded project (``case``, ``grid_case``): ``"screened"`` when it wrote island
    rows, which the card and the pack judge alone; ``"unscreened"`` when it did not, so its grid rows counted
    an infeed the island lacks (``SSTI_ISLAND``); None for any other project (GC-08e, GK A2 N2)."""
    if case != "islanded":
        return None
    return "screened" if uif_island(table).any() else "unscreened"


def _subsync_row(inp: _Inputs, screen: dict, resonance, common: dict) -> dict:
    """The series-resonance row from the run's meta ``screen`` and resonance table (GK A2 R1-R3)."""
    import pandas as pd

    try:
        from gridspine.static.subsync_scan import DEFAULT_CLEARANCE_HZ, PROFILE_KEY, SERIES
    except ImportError as exc:  # pragma: no cover - build-shape branch
        return _row(SUBSYNC_SR, _SSTI_REQ[SUBSYNC_SR], project_value=None, verdict="unknown",
                    note=_ssti_say(f"The SSTI screens need the grid study engine ({exc})"), **common)

    limit = _finite_number(screen.get("clearance_hz"))
    source, _ = _ssti_limit_source(screen, "torsional clearance")
    unknown = dict(common, limit=limit, source=source, unit="Hz", project_value=None, verdict="unknown")
    verdict, why = _ssti_verdict(screen, SSTI_VERDICTS[SUBSYNC_SR])
    if why:
        return _ssti_unchecked(SUBSYNC_SR, "series resonance", why, unknown)
    if verdict in ("check", "not evaluated"):
        why = (_subsync_reasons(resonance, SERIES, verdict) or _ssti_notes(screen.get("notes"))
               or (NO_MODES if verdict == "check" else "the scan was not evaluated"))
        return _row(SUBSYNC_SR, _SSTI_REQ[SUBSYNC_SR], note=_ssti_say(why),
                    **dict(unknown, verdict=SSTI_VERDICTS[SUBSYNC_SR][verdict]))
    if limit is None:
        return _ssti_unchecked(SUBSYNC_SR, "series resonance", "the run's torsional clearance is not a finite "
                               f"number ({_ssti_shown(screen.get('clearance_hz'))})", unknown)
    if moved := _profile_moved(inp, PROFILE_KEY, DEFAULT_CLEARANCE_HZ, limit, CLEARANCE_CHANGED):
        return _row(SUBSYNC_SR, _SSTI_REQ[SUBSYNC_SR], note=_ssti_say(moved), **unknown)
    series = (resonance[resonance["kind"].astype(str) == SERIES] if resonance is not None and "kind" in resonance
              else None)
    if series is not None:
        # a row worse than the run's verdict contradicts it (GK A2 H2); margins come from judged rows only (G1)
        if worse := _worse_rows(series, verdict):
            return _ssti_unchecked(SUBSYNC_SR, "series resonance", "the run's resonance table has a row with "
                                   f"verdict {_ssti_shown(worse[0])}, worse than its verdict {_ssti_shown(verdict)}",
                                   unknown)
        # only far-side rows with no crossing in the scan band (clear, no f_er, no margin): the run found no
        # series resonance to judge a margin on, so the row passes on the band its notes name (GC-08d2)
        band = _band_clear(series) if verdict == "clear" else None
        if band is not None:
            return _row(SUBSYNC_SR, _SSTI_REQ[SUBSYNC_SR], note=_ssti_say(_subsync_reasons(band, SERIES, "clear")),
                        **dict(unknown, verdict=SSTI_VERDICTS[SUBSYNC_SR]["clear"], project_value=SUBSYNC_NO_RESONANCE))
        series = series[subsync_judged(series)]
    if series is None or series.empty or "margin_hz" not in series:
        return _ssti_unchecked(SUBSYNC_SR, "series resonance",
                               "the run wrote no torsional margin for a series resonance", unknown)
    # Fail closed like the UIF row (GK A2 R2): a margin that is not a number, a least margin that
    # contradicts the run's verdict, or a least-margin row that cannot say where it sits reads unknown.
    margins = [(_ssti_hz(r["margin_hz"]), r) for _, r in series.iterrows()]
    if bad := [r["margin_hz"] for m, r in margins if m is None]:
        return _ssti_unchecked(SUBSYNC_SR, "series resonance", "the run's resonance table has a torsional "
                               f"margin that is not a finite number ({_ssti_shown(bad[0])})", unknown)
    margin, r = min(margins, key=lambda mr: mr[0])
    if (margin < limit) != (verdict == "flag"):
        return _ssti_unchecked(SUBSYNC_SR, "series resonance", f"the run's least margin {margin:.6g} Hz "
                               f"contradicts its verdict {_ssti_shown(verdict)} against the clearance {limit:g} Hz",
                               unknown)
    if blank := [c for c in SUBSYNC_ROW_COLUMNS if c not in r or pd.isna(r[c]) or not str(r[c]).strip()]:
        return _ssti_unchecked(SUBSYNC_SR, "series resonance",
                               f"the run's resonance table's least-margin row has no {', '.join(blank)}", unknown)
    f_comp, f_mode = _ssti_hz(r["f_comp_hz"]), _ssti_hz(r["mode_hz"])
    if f_comp is None or f_mode is None:
        return _ssti_unchecked(SUBSYNC_SR, "series resonance", "the run's resonance table's least-margin row "
                               "has a frequency that is not a finite number "
                               f"({_ssti_shown(r['f_comp_hz'] if f_comp is None else r['mode_hz'])})", unknown)
    words = "below" if verdict == "flag" else "at or above"
    note = (f"Least margin {margin:.4g} Hz: the electrical resonance's complement {f_comp:g} Hz "
            f"against the torsional mode {f_mode:g} Hz of {r['machine']} ({r['case']}), {words} "
            f"the clearance {limit:g} Hz. {_assumed_modes(series) if verdict == 'clear' else ''}{SSTI_SCREENING}")
    return _row(SUBSYNC_SR, _SSTI_REQ[SUBSYNC_SR], limit=limit, source=source, unit="Hz", rule=RULE_SUBSYNC,
                project_value=margin, verdict=SSTI_VERDICTS[SUBSYNC_SR][verdict], note=note,
                **{k: v for k, v in common.items() if k not in ("limit", "source", "unit", "rule")})


def subsync_judged(series):
    """True on the series-resonance rows the card judges a margin on (GC-01c, GK A2 G1, H1): not a row the
    scan left undecided (check, not evaluated), not a band row with no series resonance in it (no f_er, no
    margin); none at all in a table without verdicts or margins (fail closed). The pack reads the same."""
    import pandas as pd

    if "margin_hz" not in series or "verdict" not in series:
        return pd.Series(False, index=series.index)
    undecided = series["verdict"].astype(str).isin(("check", "not evaluated"))
    no_resonance = (series["f_er_hz"].isna() if "f_er_hz" in series else True) & series["margin_hz"].isna()
    return ~undecided & ~no_resonance


#: The series-resonance row's value when the run found no series resonance in the scan band (GC-08d2): a pass
#: with no margin to show says why, never "not known" beside it.
SUBSYNC_NO_RESONANCE = "no series resonance in the scan band"


def _band_clear(series):
    """``series`` when every row is a far-side band row the engine wrote for a scan with no crossing
    (``gridspine.static.ssti_uif.band_clear``), else None (GC-08d2, GK A2 H1-H3). A table without those columns
    has none, and a blank or unreadable note is not one (fail closed)."""
    try:
        from gridspine.static.ssti_uif import band_clear
    except ImportError:  # pragma: no cover - build-shape branch: fail closed, as the caller already does
        return None

    return series if not series.empty and band_clear(series).all() else None


#: ``gridspine.drivers.campus_study.SUBSYNC_VERDICT_ORDER`` for a build without gridspine (worst first);
#: ``test_grid_readiness_ssti`` holds it equal to the engine's.
FALLBACK_SUBSYNC_VERDICT_ORDER = ("flag", "check", "not evaluated", "clear")


def _worse_rows(series, verdict: str) -> list:
    """The series rows' verdicts worse than the run's ``verdict`` (``SUBSYNC_VERDICT_ORDER``, worst first; a
    blank, non-string or other value outside it counts as worst), GK A2 H2, J1."""
    try:
        from gridspine.drivers.campus_study import SUBSYNC_VERDICT_ORDER as order
    except ImportError:  # a build without gridspine: the engine's order, pinned by a test
        order = FALLBACK_SUBSYNC_VERDICT_ORDER

    if "verdict" not in series:
        return []
    rank = {v: i for i, v in enumerate(order)}
    return [v for v in series["verdict"] if rank.get(v if isinstance(v, str) else None, -1) < rank[verdict]]


def _assumed_modes(series) -> str:
    """The sentence a pass resting on assumed torsional modes adds (GC-01c, GK A2 G2, H3): the engine's
    ``assumed_modes`` of the first judged row that has one, else ``""``."""
    try:
        from gridspine.drivers.campus_study import ASSUMED_MODES
    except ImportError:  # pragma: no cover - build-shape branch
        return ""
    for said in series["assumed_modes"] if "assumed_modes" in series else ():
        if isinstance(said, str) and said.strip():
            clause = ASSUMED_MODES.format(said.strip())
            return f"{clause[0].upper()}{clause[1:]}. "
    return ""


def _ssti_read(project_dir: pathlib.Path) -> dict:
    """The campus run's SSTI files, read once for the scorecard rows and the report pack (GC-08 slice B, GK A2
    S1). ``state`` is ``read`` (with ``meta``, a dict, and the ``uif`` and ``resonance`` tables, each a frame or
    None when unreadable), ``pending`` (no run with the screens yet), ``error`` (the stage failed or gridspine
    is missing) or ``unreadable`` (the meta is not a record); every state but ``read`` carries the
    ``reason`` the rows state."""
    import pandas as pd

    try:
        from gridspine.drivers.campus_study import SSTI_UIF_CSV, SUBSYNC_RESONANCE_CSV
    except ImportError as exc:  # pragma: no cover - build-shape branch
        return {"state": "error", "reason": f"The SSTI screens need the grid study engine ({exc})"}
    from services import campus_electrical_service as ce

    run = pathlib.Path(project_dir) / ce.SUBDIR / "run"
    if closed := ce.closed_now(run):
        return {"state": "error", "reason": closed["error"]}
    error = _read_json(run / ce.SSTI_SCREENS_ERROR)
    if isinstance(error, dict) or (run / ce.SSTI_SCREENS_ERROR).exists():
        reason = error.get("error") if isinstance(error, dict) else None
        text = ("its error file is unreadable" if not isinstance(error, dict)
                else (reason.strip() or "no reason given") if isinstance(reason, str)
                else "no reason given" if reason is None else "its error is unreadable")
        return {"state": "error", "reason": f"The SSTI screens could not run: {text}"}
    meta = _read_json(run / ce.SSTI_SCREENS_META)
    # a meta path that is there but not a file (a directory) is unreadable, as an error path is (GC-08c, N2)
    if (run / ce.SSTI_SCREENS_META).exists() and not (run / ce.SSTI_SCREENS_META).is_file():
        return {"state": "unreadable", "reason": SSTI_RECORD_UNREADABLE}
    if not (run / ce.SSTI_SCREENS_META).is_file():
        ran = run.is_dir() and any(run.iterdir())
        return {"state": "pending",
                "reason": "The grid study ran before the SSTI screens were added: rerun the grid study" if ran
                else "No grid study with the SSTI screens yet: run the grid study"}
    if not isinstance(meta, dict):
        return {"state": "unreadable", "reason": SSTI_RECORD_UNREADABLE}

    def table(name):
        try:
            return pd.read_csv(run / name, float_precision="round_trip")
        except (OSError, ValueError):
            return None

    return {"state": "read", "meta": meta, "uif": table(SSTI_UIF_CSV), "resonance": table(SUBSYNC_RESONANCE_CSV),
            "files": {"uif": f"{ce.SUBDIR}/run/{SSTI_UIF_CSV}", "resonance": f"{ce.SUBDIR}/run/{SUBSYNC_RESONANCE_CSV}"}}


def ssti_record(meta: dict, screen: str) -> dict | None:
    """The run's record of one SSTI screen (``"uif"`` or ``"subsync"``), or None when it is not a record:
    the one test the card and the report pack both use, so a defect in one screen's record blanks that
    screen alone in both (GK A2 N1, N3; GC-08c)."""
    record = meta.get(screen)
    return record if isinstance(record, dict) else None


def _ssti_rows(inp: _Inputs) -> list[dict]:
    """The three SSTI screening rows of the campus run (see ``_ssti_judged``)."""
    return _ssti_judged(inp, _ssti_read(inp.dir))


def _ssti_judged(inp: _Inputs, read: dict) -> list[dict]:
    """The SSTI unit-interaction-factor screen and the sub-synchronous scan of the campus run (grid-compliance
    GC-08, ``campus_study.ssti_screens_campus``): three screening rows, judged as the run judged them (the
    threshold and clearance from the run's meta), so a flag warns and anything the screens could not decide
    reads unknown with its reason. SSCI is never evaluated here (converter damping is not modelled)."""
    # The screens read the campus run, not the PoC's entered fault level: the target is the section, where
    # the grid study runs.
    target = _target("connection")
    common = dict(rule=None, limit=None, unit=None, source="the campus run", assumed=True,
                  section="connection", target=target)

    def all_unknown(reason: str) -> list[dict]:
        return [_row(rid, req, project_value=None, verdict="unknown", note=_ssti_say(reason),
                     **common) for rid, req in _SSTI_REQ.items()]

    if read["state"] != "read":
        return all_unknown(read["reason"])
    meta = read["meta"]

    # A defect in one screen's record blanks that screen's row only (GK A2 N1).
    def unreadable(rid):
        return _row(rid, _SSTI_REQ[rid], project_value=None, verdict="unknown",
                    note=_ssti_say(SSTI_RECORD_UNREADABLE), **common)

    case, (ce, run) = grid_case(inp), _gc03_run(inp)
    screen = ssti_record(meta, "uif")
    if screen is not None and isinstance(meta.get("unstated_connections"), dict):
        screen = _uif_as_drawn(screen, read["uif"])
    uif = (_uif_row(inp, screen, read["uif"], common, case) if ssti_record(meta, "uif") is not None
           else unreadable(SSTI_UIF))
    # an islanded project the run did not screen islanded: its grid rows count an infeed the island lacks
    if uif["verdict"] in ("pass", "warn") and uif_islanded(read["uif"], case) == "unscreened":
        uif.update(verdict="unknown", project_value=None,
                   note=_ssti_say(SSTI_ISLAND))
    sub = (_subsync_row(inp, meta["subsync"], read["resonance"], common)
           if ssti_record(meta, "subsync") is not None else unreadable(SUBSYNC_SR))
    ssci = _row(SSCI, _SSTI_REQ[SSCI], project_value=None, verdict="unknown",
                note=_ssti_say(SSCI_REASON), **common)
    return [*_links_not_stated([uif, sub], ce, run, meta), ssci]


def _uif_as_drawn(screen: dict, table) -> dict:
    """The run's UIF record with the verdicts its own figures give, where links that may be one connection kept
    a clear from counting (``campus_study.ssti_screens_campus``): the row is then read as on any other run, so a
    flag of one state is not lost behind the other, and ``_links_not_stated`` turns a pass into unknown."""
    limit = _finite_number(screen.get("threshold"))
    unfed = table is not None and "uif" in table and bool(table.loc[uif_island(table), "uif"].isna().any())
    out = dict(screen)
    for verdict, worst, blank in (("verdict", "worst_uif", False), ("island_verdict", "island_worst_uif", unfed)):
        value = _finite_number(screen.get(worst))
        if screen.get(verdict) == "not evaluated" and not blank and None not in (limit, value) and value <= limit:
            out[verdict] = "clear"
    return out


def readiness_fact(card: dict, row_id: str):
    """A scorecard row as a gate fact (study harness 10's ``dc.readiness.<id>``): the row's verdict, or
    ``run_gates.NoEvidence`` with the reason when the row was excluded or is not on the scorecard, so an
    excluded row never passes and never raises."""
    from services.run_gates import NoEvidence

    for r in card.get("rows") or []:
        if r["id"] == row_id:
            return r["verdict"]
    for r in card.get("excluded") or []:
        if r["id"] == row_id:
            return NoEvidence("excluded", f"excluded: {r['reason']}")
    return NoEvidence("missing", f"no scorecard row {row_id!r}")


def _poc_sks(n) -> list[tuple[float, str]]:
    """``(S_k'' MVA, bus)`` of every marked PoC bus with a positive short-circuit level."""
    if "eh_poc" not in n.buses.columns or "eh_sk_mva" not in n.buses.columns:
        return []
    vals = [(_num(n.buses.at[b, "eh_sk_mva"]), b) for b in n.buses.index
            if n.buses.at[b, "eh_poc"] is True or str(n.buses.at[b, "eh_poc"]).lower() in ("true", "1")]
    return [(v, b) for v, b in vals if v is not None and v > 0]


def _poc_sk_mva(n) -> float | None:
    vals = _poc_sks(n)
    return min(v for v, _ in vals) if vals else None


#: Public readers of the governing PoC, for the power-quality check (DC 46b), so
#: the check and the scorecard read the same S_k'' and voltage.
poc_sk_mva = _poc_sk_mva
poc_vn_kv = _poc_vn_kv


def _governing_poc(n) -> tuple[str | None, int]:
    """The PoC bus whose S_k'' governs (the lowest), and how many PoCs there are. On a tie the first of the
    tied buses in `n.buses` index order governs (`min` keeps the first minimum); not the name order."""
    vals = _poc_sks(n)
    return (min(vals, key=lambda vb: vb[0])[1], len(vals)) if vals else (None, 0)


def _services(inp: _Inputs):
    if inp.island is None:
        return None
    arch = _arch_offer(inp)
    return grid_facing_offer(inp.n, inp.island, arch[0] if arch else None)


def grid_facing_offer(n, island: dict, architecture: str | None) -> dict:
    """The island's ``offered_services`` as the PoC sees them (DC grid-readiness
    walkthrough 03). Under a set power ``architecture`` a unit behind it
    (``dc_architecture.behind_architecture``) reaches the grid only through
    the architecture's converters, so its services are not credited here: the
    architecture's own (assumed) services stand in for them. ``behind`` names
    those units; ``sources`` maps each credited service to the units offering
    it. An unset architecture keeps every unit, as before."""
    from services.adequacy.island_config import SERVICES, offered_services
    from services.dc_architecture import behind_architecture

    got = offered_services(island)
    behind = behind_architecture(n, island, architecture)
    units = {k: v for k, v in got["units"].items() if k not in behind}
    sources: dict[str, list[str]] = {}
    for name, u in units.items():
        for x in u["services"]:
            sources.setdefault(x, []).append(name)
    order = list(SERVICES) or list(sources)
    services = got["services"] if not behind else [x for x in order if x in sources]
    return {**got, "units": units, "services": services, "behind": behind, "sources": sources}


def _no_island_note(inp: _Inputs) -> str:
    return (f"The island requirements are not valid: {inp.island_error}" if inp.island_error
            else "The project has no island requirements yet")


def _unit_rating(n, name: str) -> tuple[float | None, bool]:
    """(rating MW, extendable-without-a-size) of a component by name."""
    for frame in ("storage_units", "generators", "links"):
        df = getattr(n, frame)
        if name in df.index:
            p_nom = _num(df.at[name, "p_nom"]) or 0.0
            opt = _num(df.at[name, "p_nom_opt"]) if "p_nom_opt" in df.columns else None
            ext = bool(df.at[name, "p_nom_extendable"]) if "p_nom_extendable" in df.columns else False
            if ext:
                return (opt, False) if opt and opt > 0 else (None, True)
            return p_nom, False
    return None, False


_REACTIVE_REQ = "Reactive power range at the PoC"
#: How the row can be read from the campus study (REACT-ROW-1).
_REACTIVE_RUN = "Run the campus study to judge the reactive exchange at the PoC"


def _reactive_row(inp: _Inputs) -> dict:
    """The site's reactive exchange at the PoC against the band, as the last campus study solved it with the
    site's own inverters and compensation (``campus_compliance.own_exchange``, owner decision REACT-ROW-1).
    A pass needs a current run held to this limit in which every hour is solved."""
    lim = (inp.profile or {}).get("q_range_demand")
    common = dict(rule=RULE_REACTIVE, unit="Mvar", section="assets",
                  target=_target("assets", None, None, "control"))
    source = f"{_profile_title(inp)}: {lim['clause']}" if isinstance(lim, dict) else None

    no_range = inp.profile_error or "The grid code sets no reactive range"

    def unknown(why, *, limit=None):
        return _row("reactive_range", _REACTIVE_REQ, project_value=None, verdict="unknown", limit=limit,
                    assumed=not isinstance(lim, dict) or lim.get("source") != "code",
                    source=source or no_range, note=why, **common)

    try:
        run = _reactive_run(inp)
    except _RunUnreadable as exc:
        return unknown(str(exc))
    if source is None and (run is None or run["pf"] is None):
        return unknown(no_range)
    if not inp.connection_mw:
        return unknown("No grid connection is tagged on this project")
    if run is None:
        return unknown(f"No campus study yet. {_REACTIVE_RUN}")
    if run["generating_plant"] and run["pf"] is None:
        return unknown("Not checked: this site is a generating plant, and this limit is for demand sites")
    limit = run["limit"]
    if run["pf"] is not None:
        source = f"Power factor {run['pf']:g} entered for the campus study"
    elif not math.isclose(limit, float(lim["value"]) * run["p_ref"], rel_tol=1e-6):
        return unknown("The last campus study was held to another reactive limit than this grid code sets. "
                       "Run the campus study again.")
    if inp.campus_outdated:
        return unknown(inp.campus_outdated, limit=round(limit, 4))
    own = run["own"]
    hours = f"{len(own.unsolved)} hour{'s' if len(own.unsolved) != 1 else ''}"
    gap = f" The load flow found no solution in {hours}, so the row cannot pass." if own.unsolved else ""
    if own.hour is None:
        return unknown("No hour of the campus study has a load-flow solution.", limit=round(limit, 4))
    way = "drawn from" if own.q_mvar >= 0 else "fed into"
    # What is still to be bought is taken off a solved flow, and the losses move a little with it.
    about = "about " if own.status == "fail" else ""
    note = (f"The largest exchange with the site's own equipment is {about}{abs(own.q_mvar):.4g} Mvar {way} the "
            f"grid, in {own.period}, hour {own.hour}. "
            + (f"The inverters supply {abs(own.inverters_mvar):.4g} Mvar in that hour, which assumes that they "
               "regulate voltage." if own.inverters_mvar else "The inverters supply nothing in that hour."))
    if own.status == "fail":
        note += f" {run['proposal']}"
    source = f"{source}. {limit:.4g} Mvar at {run['p_ref']:g} MW, from the last campus study"
    return _row("reactive_range", _REACTIVE_REQ, limit=round(limit, 4), source=source,
                project_value=round(abs(own.q_mvar), 4), assumed=True,     # the units' ratings and their control
                verdict={"pass": "pass", "fail": RULE_REACTIVE["otherwise"], "unknown": "unknown"}[own.status],
                note=note + gap, **common)


class _RunUnreadable(Exception):
    """The campus study's reactive tables cannot be read; the message is the row's note."""


def _reactive_run(inp: _Inputs) -> dict | None:
    """What the last campus study says of the reactive exchange; None without a run."""
    import pandas as pd

    try:
        ce, run = _gc03_run(inp)
        from gridspine.drivers import campus_study as cs
        from gridspine.static import campus_reactive as cr
        from gridspine.static.campus_compliance import own_exchange
    except ImportError as exc:  # pragma: no cover - build-shape branch
        raise _RunUnreadable(f"The campus study needs gridspine ({exc})") from exc
    if not (run / cs.CAMPUS_YAML).is_file():
        return None
    try:
        req = json.loads((run / cs.REQUIREMENT_JSON).read_text())
        limit, p_ref, pf = float(req["q_limit_mvar"]), float(req["p_ref_mw"]), req.get("pf")
        own = own_exchange(pd.read_csv(run / cs.REACTIVE_CSV), limit)
        proposal = _reactive_proposal(cs, cr, run, limit) if own.status == "fail" else ""
        return {"limit": limit, "p_ref": p_ref, "pf": None if pf is None else float(pf), "own": own,
                "generating_plant": bool(req.get("generating_plant")), "proposal": proposal}
    except Exception as exc:  # noqa: BLE001 - whatever is wrong with a stored run, the row says so and never passes
        logger.warning("the campus study's reactive tables could not be read", exc_info=True)
        raise _RunUnreadable("The campus study's reactive results could not be read. Run the campus study "
                             "again") from exc


def _reactive_proposal(cs, cr, run: pathlib.Path, limit: float) -> str:
    """What the study proposes for the site, as the entry the campus file takes. ``cs`` and ``cr`` are gridspine's
    ``campus_study`` and ``campus_reactive``, which the caller imports inside its guard."""
    import pandas as pd

    comp = pd.read_csv(run / cs.SIZING_COMP_CSV)
    campus = cs.load_run_campus(run)
    net = campus.net
    taken = {str(x) for t in ("trafo", "line", "load", "sgen", "gen", "shunt", "ext_grid", "impedance")
             for x in net[t]["name"]} | set(map(str, campus.units.index))
    entries = cr.proposed_entries(comp, limit, cr.compensation_bus(campus), taken)
    spec = cs._run_campus_spec(run)["campus"]
    text = json.dumps(entries)
    put = (f"add this to its compensation list: {text[1:-1]}" if spec.get("compensation")
           else f'add this line under "campus": compensation: {text}')
    return (f"The site needs more compensation. The study proposes {_proposal_words(entries)}. To include it, open "
            f"the campus file on the Grid study page in the Text view, {put} Then run the campus study again.")


def _proposal_words(entries: list[dict]) -> str:
    """``proposed_entries`` in words: a capacitor bank with its steps, a STATCOM, or the reactors of one size."""
    def mvar(e):
        return f"{e['q_mvar']['value']:.4g} Mvar"

    words = []
    reactors = [e for e in entries if e["kind"] == "shunt_reactor"]
    for e in entries:
        if e["kind"] == "capacitor_bank":
            words.append(f"a capacitor bank of {mvar(e)} in {e['steps']} step{'s' if e['steps'] != 1 else ''}")
        elif e["kind"] == "statcom":
            words.append(f"a STATCOM of {mvar(e)}")
    if len(reactors) == 1:
        words.append(f"a shunt reactor of {mvar(reactors[0])}")
    elif reactors:
        words.append(f"{len(reactors)} shunt reactors of {mvar(reactors[0])} each")
    return " and ".join(words)


def service_verdict(offered, arch_counted=(), *, wanted=None, conditional=(),
                    architecture: str | None = None,
                    offered_sources: dict[str, list[str]] | None = None) -> dict:
    """The support rule (DC 05, shared with the architecture compare): a
    service the island's units offer passes; one only the power architecture
    can offer is assumed and reads warn, never pass on that alone (GK A C6);
    a service waiting for DC-bus storage is listed as conditional and never
    counts. ``wanted`` defaults to the frequency services; an explicit
    ``wanted`` also limits the value to those services, so the voltage-control
    cell does not repeat the frequency ones (DC walk 05 shots). ``offered`` None
    (no island) with nothing from the architecture is unknown.
    ``offered_sources`` (``grid_facing_offer``'s ``sources``) names the units
    offering each service, in the value and in ``sources``
    ([{service, label, units}], each service's credited units in full)."""
    shown = (lambda xs: [x for x in xs if x in wanted]) if wanted else list
    wanted = tuple(wanted or _FREQUENCY_SERVICES)
    arch = [x for x in (arch_counted or ()) if x not in (offered or [])]
    have = [x for x in (offered or []) if x in wanted]
    arch_have = [x for x in arch if x in wanted]
    cond = [x for x in (conditional or ()) if x in wanted]
    if offered is None and not arch and not cond:
        return {"verdict": "unknown", "project_value": None, "assumed_from_architecture": [],
                "sources": [], "value_rest": None}
    own, arch, cond_shown = shown(offered or []), shown(arch), shown(conditional or ())
    sources = ([{"service": x, "label": SERVICE_WORDS.get(x, x),
                 "units": [_display(u) for u in offered_sources.get(x, [])]}
                for x in own] if offered_sources is not None else [])
    parts = []
    if own:
        parts.append(" · ".join(f"{r['label']} ({', '.join(r['units'])})" for r in sources)
                     if sources else _services_text(own))
    if arch:
        # never counted toward a Pass (GK A C6), said in the value, not only the note (UX 2)
        parts.append(f"{_services_text(arch)} (assumed, {architecture or 'architecture'}: not counted)")
    if cond_shown:
        parts.append(f"{_services_text(cond_shown)} (conditional on DC-bus storage)")
    value = "; ".join(parts) if parts else "none"
    # ``value_rest``: the value after the unit-named services, for a UI that
    # renders ``sources`` itself (folded) and this text after it.
    return {"verdict": "pass" if have else "warn", "project_value": value,
            "assumed_from_architecture": arch_have, "conditional": cond, "sources": sources,
            "value_rest": "; ".join(parts[1:] if sources else parts) or None}


def _arch_offer(inp: _Inputs):
    """The services an explicitly set power architecture offers (DC 05); None
    when the stored spec names none, so an unset project reads as before."""
    from services import dc_architecture as A

    raw = inp.dc_spec
    if not A.is_set(raw):
        return None
    from models.flex_archetypes import DataCentreLoadSpec
    try:
        spec = DataCentreLoadSpec.model_validate(raw)
        return spec.architecture, A.services(spec.architecture, A.dc_bus_storage(spec))
    except (ValueError, A.DcArchitectureError):
        return None


def _support_rows(inp: _Inputs) -> list[dict]:
    services = _services(inp)
    offered = services["services"] if services else None
    target = _target("assets", None, None, "preset")
    arch = _arch_offer(inp)
    note = (_no_island_note(inp) if offered is None else
            f"Control preset: {(services['preset'] or 'none').replace('_', ' ')}; what each "
            "unit offers follows its control mode")
    if arch is None:
        freq = [s for s in (offered or []) if s in _FREQUENCY_SERVICES]
        verdict = "unknown" if offered is None else ("pass" if freq else "warn")
        value = _services_text(offered) if offered else ("none" if offered is not None else None)
    else:
        from services import dc_architecture as A
        got = service_verdict(offered, arch[1]["counted"], conditional=arch[1]["conditional"],
                              architecture=A.LABEL[arch[0]],
                              offered_sources=services["sources"] if services else None)
        verdict, value = got["verdict"], got["project_value"]
        note += f". Power architecture {A.LABEL[arch[0]]}: {A.SERVICE_WHY[arch[0]]}"
        if services and services["behind"]:
            note += (f"; behind it, not credited at the PoC: {', '.join(map(_display, services['behind']))}")
        if got["assumed_from_architecture"] or got.get("conditional"):
            note += f". {A.RMS_CAVEAT}"
    rows = [_row("frequency_support", "Frequency support offered by the site's converters",
                 limit="at least one of " + _services_text(_FREQUENCY_SERVICES), unit=None,
                 source="Assumed: the scorecard's own expectation for a large connection; the grid "
                        "code sets no limit", project_value=value,
                 verdict=verdict, assumed=True, note=note, section="assets", target=target)]
    if arch is not None:  # each credited service's units, for the UI to fold (unset: as before)
        rows[0]["sources"], rows[0]["value_rest"] = got["sources"], got["value_rest"]
    for r in (inp.profile or {}).get("dynamic_requirements") or []:
        rows.append(_row(f"dynamic:{r['id']}", r["requirement"], limit=r["value"], unit=None,
                         source=f"{_profile_title(inp)}: {r['clause']}",
                         project_value=(_services_text(offered) if offered else None),
                         verdict="unknown", assumed=r.get("source") != "code",
                         note=("Needs an RMS study (dynamic; EMT where the code asks for it); it applies to "
                               f"{_APPLIES_WORDS.get(r.get('applies_to', 'facility'), 'the site')}; a "
                               "steady-state screening never passes it"),
                         section="assets", target=target))
    return rows


def _island_rows(inp: _Inputs) -> list[dict]:
    target = _target("assets", None, None, "island")
    scenarios = list(((inp.island_raw or {}).get("requirements") or {}).get("scenarios") or [])
    if inp.island is None:
        return [_row("grid_former", "A unit that forms the island's voltage", limit="a grid-forming battery or a genset",
                     unit=None, source="The island study's rule: a grid-forming battery or a genset forms the voltage",
                     project_value=None, verdict="unknown", assumed=False,
                     note=f"Not assessed: {_no_island_note(inp)}", section="assets", target=target)]
    from services.adequacy.island_config import has_grid_former

    # A valid sidecar names at least one islanding scenario (gridspine's
    # schema), so with a sidecar the site is asked to island; without one the
    # row above reads unknown, "not assessed".
    rows = []
    gf = has_grid_former(inp.island)
    rows.append(_row("grid_former", "A unit that forms the island's voltage",
                     limit="a grid-forming battery or a genset", unit=None,
                     source="The island study's rule: a grid-forming battery or a genset forms the voltage",
                     project_value="yes" if gf else "none", verdict="pass" if gf else "fail",
                     assumed=False,
                     note=f"Islanding scenarios: {', '.join(SCENARIO_WORDS.get(x, x) for x in scenarios)}",
                     section="assets", target=target))
    vals = (inp.island_raw.get("requirements") or {})
    bridge = _num((vals.get("bridge_s") or {}).get("value") if isinstance(vals.get("bridge_s"), dict)
                  else vals.get("bridge_s"))
    storage = vals.get("ride_through_storage") or []
    from services.solver import island as study_rules

    variants = (inp.island_study or {}).get("variants") or {}
    unrun = _no_island_study(inp)
    fuel = _fuel_row(inp, [v for sc in scenarios if (v := variants.get(sc))], unrun, target)
    for sc in scenarios:
        v = variants.get(sc)
        value = None
        if unrun or v is None:
            verdict, note = "unknown", unrun or NO_ISLAND_STUDY
        elif v.get("status") == study_rules.NOT_CHECKED:
            verdict, note = "unknown", f"Not checked: {v.get('reason')}"
            if short := study_rules.fuel_shortfall(v.get("facts")):
                # A tank that is too small is arithmetic: it fails however the solve ended (GK A on #3078).
                verdict, value = "fail", "fuel too small"
                note = f"{study_rules.capital(short)}. The rest was not checked: {v.get('reason')}"
        else:
            short = study_rules.fuel_shortfall(v.get("facts")) if v.get("status") == "ok" else None
            if short:
                verdict, value, note = "fail", "fuel too small", study_rules.capital(short)
            elif v.get("status") == "ok":
                verdict, value, note = "pass", "feasible", "The plan, sized with the island rows, is feasible"
                if fuel and fuel["verdict"] == "fail":
                    note += f"; the project's own fuel tank is too small, see the \u201c{FUEL_ROW_TITLE}\u201d line"
            else:
                verdict, value = "fail", str(v.get("status"))
                note = (f"The island study's {SCENARIO_WORDS.get(sc, sc)} case: "
                        f"{study_rules.refusal_words(v.get('reason') or v.get('condition') or v.get('status'))}")
            note = note.removesuffix(".") + "; the study is the stored one, re-run it after a network edit"
        rows.append(_row(f"ride_through:{sc}", f"Island ride-through ({SCENARIO_WORDS.get(sc, sc)})",
                         limit=(f"bridge {bridge:g} s on {_asset_names(storage) or 'the site storage'}"
                                if bridge is not None else "the island requirements"),
                         unit=None, source="The island requirements (each value tagged with its source)",
                         project_value=value, verdict=verdict,
                         assumed=_sidecar_assumed(inp.island_raw), note=note, section="assets",
                         target=target))
    return [*rows, fuel] if fuel else rows


NO_ISLAND_STUDY = "No island study since the island requirements were saved"
FUEL_ROW_TITLE = "Fuel on site"


def _no_island_study(inp: _Inputs) -> str | None:
    """Why no island study can be read for this project, or None: a staged project has none that applies
    (the study runs on one planning period), and one may not have been run."""
    from services.solver import island as study_rules

    years = study_rules.stage_years(inp.n.snapshots) if inp.n is not None else []
    if years:
        return f"Not checked: {study_rules.multi_period_reason(years)}"
    return NO_ISLAND_STUDY if inp.island_study is None else None


def _fuel_row(inp: _Inputs, variants: list[dict], unrun: str | None, target: dict) -> dict | None:
    """The fuel autonomy the island requirements ask for, as its own line (GK A M3): fail on a shortfall any
    scenario of the study found or a tank of the solved project that the study had to enlarge, pass from a
    checked one (``facts["fuel"]``), unknown with the reason when none checked it or the study does not apply
    (``unrun``), and no line when no autonomy is asked for. The fuel does not depend on the scenario, so any
    one answers."""
    from services.solver import island as study_rules

    req = inp.island["requirements"]
    hours = _num(req["values"].get("fuel_autonomy_h"))
    if hours is None:
        return None
    found = [v["facts"] for v in variants if v.get("status") == "ok"]
    fuels = {(f.get("fuel") or {}).get("status"): f for f in found}
    verdict, value = "unknown", None
    if unrun:
        note = unrun
    elif short := next(filter(None, (study_rules.fuel_shortfall(v.get("facts")) for v in variants)), None):
        verdict, value, note = "fail", "too small", study_rules.capital(short)
    elif short := next(filter(None, (study_rules.fuel_enlarged(v.get("facts")) for v in variants)), None):
        verdict, value, note = "fail", "too small", study_rules.capital(short)
    elif why := next(filter(None, map(study_rules.fuel_not_held, found)), None):
        note = f"Not checked: {why}"
    elif "row" in fuels:
        verdict, value = "pass", "enough"
        facts = fuels["row"]
        note = (f"The fuel on site that an outage can use lasts the {hours:g} h asked for"
                if any(b.get("status") in ("row", "pass") for b in facts["fuel"].get("buses", {}).values()) else
                f"The pipeline is stated to hold for the {hours:g} h of the outage")
        note = f"{note}. {study_rules.fuel_notes(facts)}".removesuffix(" ")
    elif not found:
        reasons = list(dict.fromkeys(study_rules.refusal_words(v.get("reason") or study_rules.no_reason_words(v))
                                     for v in variants))
        if variants and all((v.get("facts") or {}).get("skipped") for v in variants):
            # The ride-through line above gives the whole reason (UX (60) on #3078).
            note = ("Not checked: the island study applied no island limit. The \u201cIsland ride-through\u201d "
                    "line says why.")
        else:
            note = (f"Not checked: {' '.join([reasons[0], *map(study_rules.capital, reasons[1:])])}" if reasons
                    else NO_ISLAND_STUDY)
    elif any((f.get("fuel") or {}).get("reason") == study_rules.NO_GENSETS for f in found):
        note = "Not checked: the network has none of the island's generators in service, so there is no fuel to check"
    else:
        note = "Not checked: the generators have no fuel tank in the model, so the study could not check it"
    return _row("fuel_on_site", FUEL_ROW_TITLE, limit=f"{hours:g} h of the critical load", unit=None,
                source="The island requirements' fuel autonomy", project_value=value, verdict=verdict,
                assumed=req["sources"].get("fuel_autonomy_h", "assumed") == "assumed", note=note,
                section="assets", target=target)


def _sidecar_assumed(raw: dict) -> bool:
    req = (raw or {}).get("requirements") or {}
    return any(isinstance(v, dict) and v.get("source") == "assumed" for v in req.values())


def _certification(inp: _Inputs) -> dict | None:
    report = (inp.eh_study or {}).get("report")
    cert = (report.get("sections") or {}).get("certification") if readable_report(report) else None
    payload = cert.get("payload") if isinstance(cert, dict) else None
    return payload if isinstance(payload, dict) else None


def _ends(ci, years: float = 1.0) -> tuple[float | None, float | None]:
    """Both ends of a stored range per year; ``math.inf`` for a missed goal's, which is open at the top (E4-32)."""
    if not isinstance(ci, (list, tuple)) or len(ci) != 2:
        return None, None
    lo, hi = _num(ci[0]), math.inf if ci[1] is None else _num(ci[1])
    return (None, None) if lo is None or hi is None else (lo / years, hi / years)


def _lole_rank(stage: dict, limit: float) -> tuple:
    """How bad one stage of the certification is against ``limit``: fail over
    undecided over pass (``_lole_row``'s rule), then the most hours per year."""
    lo, hi = _ends(stage["lole_ci_h_per_year"])
    bound = _num(stage.get("critical_pocket_bound_h_per_year")) or 0.0
    word = 2 if lo > limit else (0 if hi + bound <= limit else 1)
    return word, _num(stage.get("lole_h_per_year"))


def _lole_row(inp: _Inputs) -> dict:
    """LOLE against the goal. The goal is the one the study certified against
    (its ``target_lole_h``, set in Scenarios) when a study has one, else the
    template's ``lole_goal`` marking. Verdict on the MC CI, annualised: pass
    when its upper bound is within the goal, fail when its lower bound is
    above it, warn (inconclusive) between or without a CI."""
    row = inp.marking("lole_goal")
    target = _target("scenarios", None, None, "target_lole_h", panel="simparams")
    req = "Loss of load expectation within the reliability goal"
    payload = _certification(inp)
    study_goal = _num((payload or {}).get("target_lole_h"))
    if study_goal is not None and (row is None or study_goal != float(row["value"])):
        limit, source, assumed = study_goal, "the reliability study's target_lole_h (Scenarios)", False
    elif row is not None:
        limit = float(row["value"])
        source, assumed = _marking_source(row)
    else:
        return _row("lole", req, limit=None, unit="h/yr", source="No LOLE goal in the template's assumptions",
                    project_value=None, verdict="unknown", assumed=True,
                    note="The project sets no LOLE goal (an ENS cap only, or none)",
                    section="scenarios", target=target)
    years = _num((payload or {}).get("horizon_years"))
    mean = _num((payload or {}).get("lole_h_per_year"))

    def unknown(note):
        return _row("lole", req, limit=limit, unit="h/yr", source=source, project_value=None,
                    verdict="unknown", assumed=assumed, note=note, section="scenarios", target=target)

    report = (inp.eh_study or {}).get("report")
    if not (report is None or readable_report(report)):
        return unknown(STUDY_UNREADABLE)
    if payload is None or mean is None or years is None or years <= 0:
        return unknown("No reliability study for this project since the app was opened" if inp.eh_study is None
                       else "The reliability study has no Monte-Carlo LOLE")
    if inp.study_corrected:
        from services.adequacy.engine_revision import cause_text
        from services.adequacy.front_words import corrected_text
        from services.study_state import corrected_since_field
        cause = corrected_since_field(inp.eh_study).get("corrected_since_text") or cause_text(inp.eh_study)
        return unknown(corrected_text(cause))
    if inp.study_edited is not False:
        return unknown("Stale: the network was edited since the study, re-run it" if inp.study_edited
                       else "The study's network revision is not known")
    lo, hi = _ends(payload.get("lole_ci"), years)
    if hi == math.inf and not payload.get("goal"):
        lo = hi = None  # only a study that draws until it is decided leaves the top open
    # GK R1 (shared gate): the certification's own feeder bound counts toward
    # "within the goal", a chained feeder has none, and a verdict the
    # certification withheld is never read as a pass here.
    bound = _num(payload.get("critical_pocket_bound_h_per_year"))
    # E4-11: a staged plan meets the limit in every stage, so the row judges and
    # shows the stage that comes out worst on this row's own rule.
    read = read_stages(payload)
    if read is None:
        return unknown(STAGES_UNREADABLE)
    stages = read[0]
    stage = max(stages, key=lambda s: _lole_rank(s, limit), default=None)
    if stage is not None:
        mean = _num(stage.get("lole_h_per_year"))
        lo, hi = _ends(stage["lole_ci_h_per_year"])
        bound = _num(stage.get("critical_pocket_bound_h_per_year"))
        years = _num(stage.get("years"))
    chained = sorted(str(f.get("name")) for f in payload.get("critical_feeders") or []
                     if isinstance(f, dict) and f.get("chained"))
    held = payload.get("verdict") == "inconclusive" and isinstance(payload.get("feeder_bound"), dict)
    if lo is None or hi is None:
        verdict, why = "warn", "the study gives no confidence interval"
    else:
        verdict = "pass" if hi + (bound or 0.0) <= limit else ("fail" if lo > limit else "warn")
        why = "pass needs the CI upper bound within the goal, fail the lower bound above it"
        pockets = (payload["feeder_bound"].get("pockets") or []) if held else []
        # DC COH 03: a held verdict names each pocket's bound below; said once.
        # A pocket with no recorded bound has no number there (GK A 52 N1), so
        # the total stays in the generic clause.
        every_bound = bool(pockets) and all(_num(p.get("bound_h_per_year")) is not None for p in pockets)
        if bound is not None and not every_bound:
            why += (f"; a must-stay-on bus behind its feeder adds up to {bound:.3g} h/yr to the upper bound "
                    "(an upper bound, so it never makes a fail)")
        if chained and verdict == "pass":
            verdict = "warn"
            why += f"; {', '.join(chained)} feeds a must-stay-on bus through a bus with no supply, which has no bound"
        if payload.get("verdict") in ("inconclusive", "fail") and verdict == "pass":
            verdict = "warn"
            why += f"; the reliability study did not show the goal reached ({payload.get('verdict')})"
        if held:
            # DC COH 03 (GK A 51): both measures in plain words, one sentence
            # each: the expected shortfall against the goal first, then each
            # pocket's bound as hours of that expectation the study did not resolve.
            where = "within" if hi <= limit else ("above" if lo > limit else "around")
            why += (f"; expected shortfall {mean:.3g} h/yr is {where} the {limit:g} h/yr goal, "
                    + (f"with a CI above {lo:.3g} h/yr" if hi == math.inf else f"with a CI of {lo:.3g} to {hi:.3g} h/yr"))
            for p in pockets:
                pb = _num(p.get("bound_h_per_year"))
                why += (f"; {', '.join(map(str, p.get('buses') or []))} behind "
                        f"{', '.join(map(str, p.get('feeders') or []))} could add "
                        + (f"up to {pb:.3g} h/yr the study did not resolve" if pb is not None
                           else "hours the study did not resolve, and its bound was not recorded"))
    if payload.get("common_cause_note"):
        # DC chain 72 1b: the certification it reads did not model the
        # project's stored common-cause groups, and this verdict says so.
        why += f"; {payload['common_cause_note']}"
    if payload.get("maintenance_note"):
        # DC chain 72 2b: nor its stored maintenance windows.
        why += f"; {payload['maintenance_note']}"
    from services.adequacy.grid_connection import stored_notes

    if notes := stored_notes(payload.get("batteries")):
        why += "; " + " ".join(notes)
    # DC COH 03: a horizon summed from snapshot weights carries float noise
    # (4.000000000000004); it is a count of years, read as one.
    years = round(years, 6)
    return _row("lole", req, limit=limit, unit="h/yr", source=source,
                project_value={"lole_h_per_year": round(mean, 4),
                               "ci_h_per_year": (
                                   None if hi is None else [round(lo, 4), None if hi == math.inf else round(hi, 4)]),
                               "horizon_years": years,
                               **({} if stage is None else {"period": stage["period"]})},
                verdict=verdict, assumed=assumed,
                note=("" if stage is None else f"This is the {stage['period']} period, the worst of {len(stages)}. "
                      "The goal has to be met in every period. ")
                     + f"Monte-Carlo LOLE annualised over {years:g} modelled year{'' if years == 1 else 's'}; {why}",
                section="scenarios", target=target)


# ── after mitigation (DC 03) ───────────────────────────────────────────────


_AFTER_IDS = ("ramp_rate", "oscillation", "rapid_voltage_change")


def _screened_phases(inp: _Inputs, ramp_limit: float | None, oscillation_limit: float | None) -> list[tuple]:
    """``[(phase, after_mitigation(phase))]`` of the smoothing screen; [] without an envelope or an island sidecar."""
    from services.adequacy.smoothing import after_mitigation, smoothing_screen

    screen = smoothing_screen(inp.n, inp.island_raw, inp.envelope, ramp_limit_mw_per_min=ramp_limit,
                              oscillation_limit_pct=oscillation_limit, connection_mw=inp.connection_mw,
                              band_hz=OSCILLATION_BAND_HZ)
    return [(ph, after_mitigation(ph)) for ph in (screen or {}).get("phases", [])]


def _after_battery(inp: _Inputs, rows: list[dict]) -> None:
    """Add ``after_battery: {value, verdict, rule, units, note}`` to the
    ramp, oscillation and voltage-change rows: the value the point of
    connection sees once the site's battery/UPS has done its smoothing duty
    (``services.adequacy.smoothing``), judged by the row's own limit under a
    declared rule. The row's own verdict stays before mitigation. Nothing is
    added without an AI-training envelope, an island sidecar or a committed
    battery/UPS; "not known yet" where the row itself has no value."""
    by_id = {r["id"]: r for r in rows if r["id"] in _AFTER_IDS}
    ramp, osc = by_id.get("ramp_rate"), by_id.get("oscillation")
    if inp.envelope is None or inp.n is None or inp.island_raw is None or ramp is None:
        return
    screened = [(ph, after) for ph, after in _screened_phases(inp, ramp["limit"], (osc or {}).get("limit"))
                if after is not None]
    if not screened:
        return
    units = sorted({u for ph, _ in screened for u in ph["units"]})
    # Each unit with its kind, assumed latency or walk-in, and where it is (DC 03).
    detail = list({x["unit"]: {**x, "target": _target("assets", "StorageUnit", x["unit"])}
                   for ph, _ in screened for x in ph.get("latency", [])}.values())
    before = ramp["project_value"]
    limit = ramp["limit"]

    def values(ph, after):
        """(ramp after, oscillation after, voltage change after, words) of one phase."""
        s = after["step_mw"]
        frac = after["residual_step_mw"] / s if s > 0 else 0.0
        a_res, period = after["residual_amplitude_mw"], after["period_s"]
        osc_slope = mw_per_s_to_mw_per_min(2.0 * math.pi * a_res / period) if period > 0 else 0.0
        # The batteries' share at the limit, the UPSs' at their walk-in rate,
        # the uncovered part at the envelope's rate (conservative); the residual
        # oscillation's slope 2π·A/T stands on its own.
        shaped = ((min(limit, before) if after["covered_battery_mw"] > 0 else 0.0)
                  + after["ups_ramp_mw_per_min"] + frac * before) if before is not None else None
        r = None if before is None else min(before, max(shaped, osc_slope))
        hz = 1.0 / period if period > 0 else math.inf
        o = (2.0 * a_res / inp.connection_mw * 100.0
             if inp.connection_mw and OSCILLATION_BAND_HZ[0] <= hz <= OSCILLATION_BAND_HZ[1] else None)
        # AS-16: the same voltage form as the row; the battery takes P only, so the load's reactive
        # swing tan φ·step stays.
        rv = (_rvc_forms(after["residual_step_mw"], s, tan_phi, sk, rvc_limit, inp.poc_xr)
              if sk and rvc_limit is not None else None)
        v = rv["value"] if rv else None
        parts = [f"{ph['cod'][:4] if ph.get('cod') else 'the phase'}: of the {s:.3g} MW step, batteries "
                 f"hold {after['covered_battery_mw']:.3g} MW to the {limit:g} MW/min limit"]
        if after["covered_ups_mw"] > 0:
            parts.append(f"the UPS walks {after['covered_ups_mw']:.3g} MW in over {after['ups_walk_in_s']:g} s "
                         f"({after['ups_ramp_mw_per_min']:.3g} MW/min)")
        parts.append(f"the uncovered part ({after['residual_step_mw']:.3g} MW) is counted at the envelope's "
                     f"rate, conservatively, and a {a_res:.3g} MW oscillation remains")
        if rv and rv["words"]:
            parts.append(f"for the voltage change {rv['words']}")
        return r, o, v, "; ".join(parts) + f"; {ph['verdict']} by the smoothing screen: {ph['note']}"

    sk = _poc_sk_mva(inp.n)
    tan_phi, _ = _rvc_tan_phi(inp)
    rvc_limit = (by_id.get("rapid_voltage_change") or {}).get("limit")
    per_phase = [values(ph, after) for ph, after in screened]

    def worst(i):
        """The worst after value over the screened phases for result ``i``, and its words."""
        got = [(x[i], x[3]) for x in per_phase if x[i] is not None]
        return max(got, key=lambda t: t[0]) if got else (None, None)

    def attach(row, i, rule):
        if row is None:
            return
        value, how = worst(i)
        if row["project_value"] is None or row["limit"] is None or value is None:
            if row is osc and value is None and row["project_value"] is not None:
                return                     # outside the band of concern: nothing to smooth
            row["after_battery"] = {"value": None, "verdict": "unknown", "rule": dict(rule), "units": units,
                                    "unit_detail": detail, "note": "Not known yet: the row itself has no value."}
            return
        v = round(value, 4)
        row["after_battery"] = {"value": v, "verdict": _judge(v, row["limit"], rule), "rule": dict(rule),
                                "units": units, "unit_detail": detail, "note": _after_note(how, units, names)}

    names = list(dict.fromkeys([*units, *(map(str, inp.n.storage_units.index) if inp.n is not None else [])]))
    attach(ramp, 0, RULE_RAMP)
    attach(osc, 1, RULE_OSC)
    rvc = by_id.get("rapid_voltage_change")
    if rvc is not None and rvc.get("rule") and sk:
        attach(rvc, 2, RULE_RVC)


# ── the scorecard ──────────────────────────────────────────────────────────


def _load_profile(profile_id: str, profile_dirs) -> tuple[dict | None, str | None]:
    try:
        from gridspine.drivers.campus_study import load_grid_code
        from gridspine.schema.contracts import ContractError
    except ImportError as exc:                  # pragma: no cover - build-shape branch
        return None, f"the grid-code profiles need the grid study engine ({exc})"
    try:
        return load_grid_code(profile_id, extra_dirs=tuple(profile_dirs)), None
    except ContractError as exc:
        return None, str(exc)


#: Why the SCR row and every row built from the PoC's entered S_k'' leave the
#: scorecard on an off-grid project (study harness 12, GK A).
SK_OFF_GRID = ("off-grid: the tie is open, so the PoC's fault level does not apply; "
               "the island's fault level comes from its own units")
#: The scorecard's row builders, in the scorecard's order.
def _grid_strength_rows(inp: _Inputs) -> list[dict]:
    """One warning per generator whose stored minimum short-circuit power is above its maximum (catalogue 06).

    Every edit path refuses such a pair, but an import (Excel workbook, DGS, PSS/E, legacy) loads it as the file
    gives it (C9). No row at all when no pair is reversed; no gate reads these two columns."""
    from services.adequacy.eh_columns import sk_number, sk_shown

    gens = getattr(inp.n, "generators", None)
    if gens is None or not {"sk_min_mva", "sk_max_mva"} <= set(gens.columns):
        return []
    rows = []
    for name, g in gens.iterrows():
        lo, hi = sk_number(g["sk_min_mva"]), sk_number(g["sk_max_mva"])
        if lo is None or hi is None or lo <= hi:
            continue
        rows.append(_row(
            f"grid_strength_pair:{name}", "Minimum short-circuit power not above the maximum",
            limit=hi, unit="MVA", source="the generator's entered short-circuit powers", project_value=lo,
            verdict="warn", assumed=False,
            note=(f"Generator {name}: the minimum short-circuit power ({sk_shown(lo)} MVA) is above the maximum "
                  f"({sk_shown(hi)} MVA). It was imported as given; correct one of the two. No check reads these "
                  "two values as they stand."),
            section="connection", target=_target("connection", "Generator", name, "sk_min_mva")))
    return rows


# ── planning criteria and grid strength in the campus run (grid-compliance GC-03, TRGC 15) ──

#: The strength rows' basis, once in each row's note.
STRENGTH_BASIS = "Static screen: the RMS or EMT study gives the final answer."
#: A strength ratio below the code's stated minimum warns: the static screen is not the binding study.
RULE_STRENGTH = RULE_SCR
PLANNING_ID = "planning_criteria"
_PLANNING_REQ = "Planning criteria under contingency (TRGC 15)"
#: The planning summary's verdict on the scorecard: anything but "pass" or "fail" (incomplete, not
#: evaluated, error, blank, a value from another version) is unknown, never a pass.
#: The planning row's line on an off-grid scorecard: the campus N-1 still applies, the TSO's code does not.
PLANNING_OFF_GRID = "Off-grid, this screens the campus's own N-1, and the TSO's grid code does not apply."
PLANNING_VERDICTS = {"pass": "pass", "fail": "fail"}
#: Each strength row: its profile key, its ratio, the run table and column it reads.
_STRENGTH = {
    "campus_scr": {"req": "Short-circuit ratio at each PoC, worst outage", "key": "scr_min", "what": "SCR",
                   "table": "pocs", "value": "scr_worst", "intact": "scr_intact", "where": "poc"},
    "campus_escr": {"req": "Effective short-circuit ratio at each PoC, worst outage", "key": "escr_min",
                    "what": "ESCR", "table": "pocs", "value": "escr_worst", "intact": "escr_intact", "where": "poc"},
    "campus_wscr": {"req": "Weighted short-circuit ratio of the PoCs, worst outage", "key": "wscr_min",
                    "what": "WSCR", "table": "groups", "value": "wscr_worst", "intact": "wscr_intact",
                    "where": "group"},
}


def planning_verdict(value) -> str:
    """The scorecard verdict of a planning summary's verdict string (``PLANNING_VERDICTS``, else unknown)."""
    return PLANNING_VERDICTS.get(value, "unknown") if isinstance(value, str) else "unknown"


def _count(v) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None


def _gc03_run(inp: _Inputs):
    from services import campus_electrical_service as ce

    return ce, inp.dir / ce.SUBDIR / "run"


def _gc03_failed(what: str, error: dict) -> str:
    """The note of a GC-03 screen that could not run, with the run's reason when it gave one."""
    from services import campus_electrical_service as ce

    why = error.get("error")
    if why == ce.NOT_CALCULATED:
        return why
    return (f"The {what} screen could not run: {why}" if isinstance(why, str) and why.strip()
            else f"The {what} screen could not run, and the run gave no reason")


def _gc03_missing(run: pathlib.Path, what: str, campus_yaml: str) -> str:
    """Why a GC-03 screen has no record: ``campus_yaml`` (``campus_study.CAMPUS_YAML``, imported by the
    caller under its ImportError guard) marks a run from before the screen."""
    if (run / campus_yaml).is_file():
        return f"This campus run is from before the {what}: rerun the campus study"
    return f"No campus run with the {what} yet: run the campus study"


#: A planning record from before every hour was judged (E9-01).
PLANNING_TWO_HOURS = ("Out of date: this run screened each outage at two hours per period only. An outage can "
                      "overload the plant at another hour")
_PLANNING_HOURS = ("hours_due", "hours_judged", "hours_failed", "failing_hours")


def _planning_failing(frame) -> str:
    """The failing outages of a planning table with their hours, the most failing hours first; the first three."""
    bad = frame[frame["verdict"].astype(str) == "fail"].copy()
    bad = bad.sort_values("hours_failed", ascending=False, kind="stable")
    words = []
    for r in bad.head(3).to_dict("records"):
        n, load, at = _num(r["hours_failed"]), _num(r.get("worst_loading_pct")), _num(r.get("worst_loading_hour"))
        worst = (f", {load:.1f} % loading at worst (hour {int(at)})"
                 if load is not None and at is not None and load > 100 else "")
        words.append(f"“{r['contingency_id']}” in {r['period']} fails at {int(n or 0)} of "
                     f"{int(_num(r['hours_due']) or 0)} hours{worst}.")
    if len(bad) > 3:
        words.append(f"{len(bad) - 3} more fail{'s' if len(bad) == 4 else ''}.")
    return " ".join(words)


def _planning_counts(meta: dict, frame, older: bool) -> tuple[str | None, str]:
    """(verdict, note) of a planning summary, judged on its own counts: a pass needs the summary's "pass"
    and no failing, non-converged, unscreened or excluded case; a summary whose verdict or counts disagree
    with themselves or with its table is unreadable (verdict None). ``older``: judged before every hour was."""
    cases, failures = _count(meta.get("cases")), _count(meta.get("failures"))
    lists = {k: meta.get(k) for k in ("not_converged", "unscreened", "excluded")}
    # The cases that were not judged, and why while the project does not say whether two links are one connection:
    # then they are the cases that would have passed.
    open_, said = _count(meta.get("not_judged", 0)), meta.get("unstated_connections", {})
    why = said.get("reason", "") if isinstance(said, dict) else None
    # Written for a connection that is normally open: no case is judged, whatever the links say.
    open_reason = meta.get("not_judged_reason")
    if (None in (cases, failures, open_) or not isinstance(why, str)
            or not (open_reason is None or (isinstance(open_reason, str) and open_reason.strip()))
            or not all(isinstance(v, list) for v in lists.values())):
        return None, "The run's planning record is unreadable"
    nc, un, ex = (len(lists[k]) for k in ("not_converged", "unscreened", "excluded"))
    due, judged = _count(meta.get("hours_total")), _count(meta.get("hours_judged"))
    if (older or due is None or judged is None
            or (cases and frame is not None and not set(_PLANNING_HOURS) <= set(frame.columns))):
        return None, PLANNING_TWO_HOURS
    if nc or failures:
        expect = "fail"
    elif cases == 0:
        expect = "not_evaluated"
    elif un or ex or open_ or judged < due:
        expect = "incomplete"
    else:
        expect = "pass"
    table_ok = (frame is not None and "verdict" in frame.columns and len(frame) == cases
                and int((frame["verdict"].astype(str) == "fail").sum()) == failures
                # without unstated connections only a missing hour leaves an outage not judged, and ``judged`` counts it
                and (not (why or open_reason) or int((frame["verdict"].astype(str) == "not_judged").sum()) == open_)) if cases else True
    if expect == "pass":  # a pass needs every row passing at every hour due
        table_ok = table_ok and bool((frame["verdict"].astype(str) == "pass").all()
                                     and (frame["hours_judged"] == frame["hours_due"]).all())
    if (meta.get("verdict") != expect or failures > cases or judged > due or not table_ok or (open_ and not (why or open_reason))
            or (why and expect == "pass") or (open_reason and (open_ != cases or failures or nc))):
        return None, "The run's planning record disagrees with its own counts"
    periods = frame["period"].nunique() if cases else 1
    words = [f"{cases} outage{'s' if cases != 1 else ''}{' (each period counted)' if periods > 1 else ''} screened at "
             + (f"every hour of the project ({due})." if judged == due else f"{judged} of {due} hours, so the screen "
                "cannot pass."), f"{failures} fail{'s' if failures == 1 else ''}."]
    if failures and (failing := _planning_failing(frame)):
        words.append(failing)
    if expect == "not_evaluated":
        words = ["No contingency was screened, so the screen cannot pass."]
    if open_reason:
        words = [f"Not judged: {open_reason}"]
    elif open_:
        words = [*words, f"{open_} not judged: {why}"] if failures else [f"Not judged: {why}"]
    elif why and failures:
        words.append(f"The split of the flow over two links may be the only cause: {why}")
    if nc:
        words.append("The load flow has no solution before any outage, which fails every outage of the hour "
                     f"({', '.join(map(str, lists['not_converged'][:3]))}{', …' if nc > 3 else ''}).")
    if un and not open_reason:
        words.append(f"No contingency to screen ({', '.join(map(str, lists['unscreened'][:3]))}{', …' if un > 3 else ''}).")
    if ex:
        words.append(f"{ex} contingenc{'ies' if ex != 1 else 'y'} of the list {'were' if ex != 1 else 'was'} "
                     f"left out{'' if open_reason else ', so the screen cannot pass'} "
                     f"({', '.join(map(str, lists['excluded'][:3]))}{', …' if ex > 3 else ''}).")
    return planning_verdict(expect), " ".join(words)


def _planning_rows(inp: _Inputs) -> list[dict]:
    """The planning-criteria row (``_planning_judged``); off-grid its note says the campus's own N-1 is
    screened and the TSO's code does not apply, unless the connection is normally open (``_run_not_screened``)."""
    rows = _planning_judged(inp)
    if grid_case(inp) != "grid" and not _run_not_screened(inp):
        for r in rows:
            r["note"] = f"{r['note'].rstrip('.')}. {PLANNING_OFF_GRID}"
    return rows


def _run_not_screened(inp: _Inputs) -> bool:
    """The campus run's own N-1 is not screened: its connection is normally open, or its campus file cannot be
    read. False without a run."""
    ce, run = _gc03_run(inp)
    kept = (ce.cs.CAMPUS_YAML, ce.PLANNING_META, ce.PLANNING_ERROR)
    return any((run / f).is_file() for f in kept) and ce.planning_not_judged(run, {}) is not None


def _planning_judged(inp: _Inputs) -> list[dict]:
    """The planning-criteria screen of the campus run (``campus_study.planning_campus``): thermal, voltage
    and angle limits after each contingency of the campus N-1 or of the TSO's stored list (GC-26), at every
    hour of the project (E9-01). A pass needs every case screened and passing (fail
    closed), and the run must have screened the list stored now."""
    import pandas as pd

    common = dict(limit=None, unit="violations", section="connection", target=_target("connection"),
                  source=inp.profile_error
                  or f"{_profile_title(inp)}: thermal, voltage and angle limits after each contingency, on the "
                         "campus as described, without the purchases")
    try:
        ce, run = _gc03_run(inp)
        from gridspine.drivers.campus_study import CAMPUS_YAML, PLANNING_CSV
        from gridspine.static.every_hour import out_of_date
    except ImportError as exc:  # pragma: no cover - build-shape branch
        return [_row(PLANNING_ID, _PLANNING_REQ, project_value=None, verdict="unknown", assumed=True,
                     note=f"The planning screen needs the grid study engine ({exc})", **common)]
    error = ce.closed_now(run) or _read_json(run / ce.PLANNING_ERROR)
    meta = _read_json(run / ce.PLANNING_META)
    if ((isinstance(error, dict) or isinstance(meta, dict)) and ce.contingency_list_changed(run.parent)
            and not ce.closed_now(run)):
        # GC-26: the run screened another list than the one stored now (or none): it no longer answers
        return [_row(PLANNING_ID, _PLANNING_REQ, project_value=None, verdict="unknown", assumed=True,
                     note=ce.CONTINGENCY_CHANGED, **common)]
    if isinstance(error, dict):
        return [_row(PLANNING_ID, _PLANNING_REQ, project_value=None, verdict="unknown", assumed=True,
                     note=_gc03_failed("planning", error),
                     **common)]
    if not isinstance(meta, dict):
        return [_row(PLANNING_ID, _PLANNING_REQ, project_value=None, verdict="unknown", assumed=True,
                     note=_gc03_missing(run, "planning screen", CAMPUS_YAML), **common)]
    why = ce.planning_not_judged(run, meta)
    if why:
        return [_row(PLANNING_ID, _PLANNING_REQ, project_value=None, verdict="unknown", assumed=True,
                     note=why, **common)]
    try:
        frame = pd.read_csv(run / PLANNING_CSV)
    except (OSError, ValueError):
        frame = None
    verdict, note = _planning_counts(meta, frame, out_of_date(meta))
    if verdict is None:
        return [_row(PLANNING_ID, _PLANNING_REQ, project_value=None, verdict="unknown", assumed=True,
                     note=f"{note}. Run the campus study again." if note == PLANNING_TWO_HOURS
                     else f"{note}: rerun the campus study", **common)]
    source = meta.get("source") if isinstance(meta.get("source"), str) else "the campus N-1"
    # the violations: the failing outages; hours without a load flow solution fail each of them, and count
    # by themselves only where nothing was screened
    violations = meta["failures"] or len(meta["not_converged"])
    if not violations and (meta.get("not_judged") or meta.get("not_judged_reason")):
        violations = None                              # the other cases were not judged: a zero would read as a result
    if verdict == "pass" and ce.unstated_not_recorded(run):
        return [_row(PLANNING_ID, _PLANNING_REQ, project_value=None, verdict="unknown", assumed=True,
                     note=ce.UNSTATED_NOT_RECORDED, **common)]
    links = (meta.get("unstated_connections") or {}).get("links")
    if links and not meta.get("not_judged_reason"):    # the way to the field that settles it
        common["target"] = _target("connection", "Link", str(links[0]), "physical_connection")
    return [_row(PLANNING_ID, _PLANNING_REQ, project_value=violations, verdict=verdict, assumed=True,
                 note=f"Contingencies from {source}. {note}{_planning_unmatched(ce, meta)}", **common)]


def _planning_unmatched(ce, meta: dict) -> str:
    """The TSO list's elements the screen left out (GC-26), each by its line in the list and why; first
    three, then a count. Empty for the campus N-1 or a run from before GC-26."""
    rows = [r for r in meta.get("unmatched") or [] if isinstance(r, dict)]
    if not rows:
        return ""
    words = []
    for r in rows[:3]:
        element = str(r.get("element") or "").strip()
        element = element if len(element) <= 60 else f"{element[:59]}…"
        why = ce.CONTINGENCY_REASONS.get(str(r.get("reason")), "not matched")
        words.append(f"line {r.get('line')} “{element}”: {why}" if element else f"line {r.get('line')}: {why}")
    more = f", and {len(rows) - 3} more" if len(rows) > 3 else ""
    return f" Not screened from the list: {' · '.join(words)}{more}."


def _outage_name(v) -> str | None:
    """An outage cell as text, None when empty (NaN)."""
    return None if v is None or (isinstance(v, float) and math.isnan(v)) else str(v)


def _strength_worst(frame, spec: dict) -> dict | None:
    """What a strength table says for ``spec`` over its connected rows (P = 0 rows have no converter and are
    left out), in (stage, PoC or group) order:

    - ``worst``: ``(value, row, outage)`` of the least finite ratio (ties go to the first row), or None;
    - ``gap``: ``(row, outage)`` of the first row with no ratio and no islanding outage to explain it, or None;
    - ``islands``: ``[(outage, row)]``, each outage that islands a PoC (or the group). The engine leaves those
      out of the worst (``static/strength.py``): a ratio under them is not evaluated, never 0.

    None when no row is connected."""
    from services.campus_electrical_service import islanding_outages

    worst, gap, islands, connected = None, None, [], False
    for _, r in frame.sort_values(["stage", spec["where"]], kind="mergesort").iterrows():
        p = _num(r.get("p_mw"))
        if p is not None and p == 0:
            continue
        connected = True
        isl = sorted(map(str, islanding_outages(r.get("islanding_outages"))))
        islands += [(o, r) for o in isl]
        v = _num(r.get(spec["value"]))
        if v is None or p is None:
            if gap is None and not (isl and p is not None):
                gap = (r, _outage_name(r.get("worst_outage")))
            continue
        if worst is None or v < worst[0]:
            worst = (v, r, _outage_name(r.get("worst_outage")))
    if not connected:
        return None
    return {"worst": worst, "gap": gap, "islands": islands}


def _strength_at(spec: dict, r) -> str:
    return f"{'PoC' if spec['where'] == 'poc' else 'group'} {r[spec['where']]!s}, stage {r['stage']!s}"


def _strength_rows(inp: _Inputs) -> list[dict]:
    """SCR, ESCR and WSCR at the PoCs of the campus run (``campus_study.strength_campus``): the least
    ratio over the PoCs and stages under the worst campus outage, each judged on the profile's own
    minimum for that ratio only (``scr_min``, ``escr_min``, ``wscr_min``). No minimum stated reads
    unknown with the value shown, never a pass."""
    import pandas as pd

    target = _target("connection", "Bus", (inp.marking("fault_level") or {}).get("entity"), "eh_sk_mva")
    try:
        ce, run = _gc03_run(inp)
        from gridspine.drivers.campus_study import CAMPUS_YAML, STRENGTH_CSV, STRENGTH_GROUPS_CSV
    except ImportError as exc:  # pragma: no cover - build-shape branch
        ce = run = None
        reason = f"The strength screen needs the grid study engine ({exc})"
    else:
        reason = None
        error = ce.closed_now(run) or _read_json(run / ce.STRENGTH_ERROR)
        meta = _read_json(run / ce.STRENGTH_META)
        tables = {}
        if isinstance(error, dict):
            reason = _gc03_failed("strength", error)
        elif not isinstance(meta, dict):
            reason = _gc03_missing(run, "strength screen", CAMPUS_YAML)
        elif meta.get("verdict") == ce.STRENGTH_NOT_EVALUATED:
            reason = f"{meta.get('note') or 'There is no grid infeed'}. Strength is not evaluated."
        elif isinstance(meta.get("unstated_connections"), dict):
            reason = f"Not judged: {meta['unstated_connections'].get('reason')}"
            links = meta["unstated_connections"].get("links")
            if links:
                target = _target("connection", "Link", str(links[0]), "physical_connection")
        elif ce.unstated_not_recorded(run):
            reason = ce.UNSTATED_NOT_RECORDED
        else:
            try:
                # ids and outage names stay text: "001" or "7" reads as written, never as a number
                names = dict.fromkeys(("poc", "group", "worst_outage", "islanding_outages"), str)
                tables = {"pocs": pd.read_csv(run / STRENGTH_CSV, dtype=names),
                          "groups": pd.read_csv(run / STRENGTH_GROUPS_CSV, dtype=names)}
            except (OSError, ValueError):
                reason = "The run's strength tables are missing or unreadable: rerun the campus study"
    rows = []
    for rid, spec in _STRENGTH.items():
        lim = (inp.profile or {}).get(spec["key"])
        limit = _num(lim.get("value")) if isinstance(lim, dict) else None
        if limit is not None:
            source = f"{_profile_title(inp)}: {lim.get('clause') or spec['key']}"
            assumed = lim.get("source") != "code"
        else:
            source, assumed = inp.profile_error or f"{_profile_title(inp)} states no {spec['what']} minimum", True
        common = dict(rule=RULE_STRENGTH, limit=limit, unit=None, source=source, section="connection",
                      target=target)

        def unknown(why, value=None):
            return _row(rid, spec["req"], project_value=value, verdict="unknown", assumed=True,
                        note=f"{why.rstrip('.')}. {STRENGTH_BASIS}", **common)

        if reason is not None:
            rows.append(unknown(reason))
            continue
        frame = tables[spec["table"]]
        missing = [c for c in ("stage", spec["where"], "p_mw", spec["value"], "worst_outage", "islanding_outages")
                   if c not in frame.columns]
        if missing:
            rows.append(unknown(f"The run's strength table has no {', '.join(missing)} column: "
                                "rerun the campus study"))
            continue
        hit = _strength_worst(frame, spec)
        if hit is None:
            rows.append(unknown(f"No converter is connected at any stage, so there is no {spec['what']} to judge"))
            continue
        kind = "PoC" if spec["where"] == "poc" else "group"
        extra = []
        if hit["gap"] is not None:
            r, outage = hit["gap"]
            gap_at = _strength_at(spec, r) + (f" (worst outage {outage})" if outage is not None else "")
            extra.append(f"No {spec['what']} at {gap_at}: the fault level under its worst outage was not found.")
        if hit["islands"]:
            k = len(hit["islands"])
            named = ", ".join(f"{o} at {_strength_at(spec, r)}" for o, r in hit["islands"][:3])
            extra.append(f"{k} outage{'s' if k != 1 else ''} island{'' if k != 1 else 's'} the {kind} from the "
                         f"grid, so the {spec['what']} under {'them' if k != 1 else 'it'} is not evaluated "
                         f"({named}{', …' if k > 3 else ''}). The planning-criteria row judges that loss of "
                         "supply.")
        if hit["worst"] is None:
            # every connected row islands under its outages or has no ratio: nothing to show
            rows.append(unknown(" ".join(extra)))
            continue
        value, r, outage = hit["worst"]
        how = f"worst outage {outage}" if outage is not None else "no outage lowers it"
        intact = _num(r.get(spec["intact"]))
        if limit is None:
            shown = f"{value:.4g}"
            words = f"the profile states no {spec['what']} minimum, so it is shown, not judged"
            verdict = "unknown"
        else:
            shown, lim_shown = ssti_apart(value, limit)
            verdict = _judge(value, limit, RULE_STRENGTH)
            words = (f"at or above the minimum {lim_shown}" if verdict == "pass"
                     else f"below the minimum {lim_shown}")
        if extra and verdict == "pass":
            # a ratio not evaluated somewhere can only be lower: never a pass (a warn found elsewhere stays)
            verdict = "unknown"
        note = (f"Lowest {spec['what']} {shown} at {_strength_at(spec, r)} ({how}"
                + (f" · intact {intact:.4g}" if intact is not None else "") + f"): {words}."
                + "".join(f" {e}" for e in extra) + f" {STRENGTH_BASIS}")
        rows.append(_row(rid, spec["req"], project_value=value, verdict=verdict, assumed=assumed,
                         note=note, **common))
    return rows


_BUILDERS = (_grid_strength_rows, _scr_rows, _peak_rows, _ramp_row, _oscillation_row, _rvc_row, _rvc_infrequent_row,
             _harmonic_row, _tdd_row, _flicker_row, _motor_start_rows, _unbalance_row, _vs_rows,
             _ssti_rows, _reactive_row, _support_rows, _island_rows, _lole_row,
             _planning_rows, _strength_rows)
#: The builders whose rows are judged against the PoC's fault level: the SCR
#: row and each builder that reads ``_poc_sk_mva`` (pinned by a test that
#: reads the builders' source, so a new S_k''-built row cannot stay on an
#: off-grid scorecard unnoticed).
SK_BUILDERS = frozenset({_scr_rows, _rvc_row, _rvc_infrequent_row, _harmonic_row, _tdd_row,
                         _flicker_row, _motor_start_rows, _unbalance_row})
#: Why the ramp, oscillation and energization-peak rows leave the scorecard on
#: an off-grid project whose connection cannot conduct (SH41-OFFGRID-1).
CONN_OFF_GRID = ("off-grid: the tie is open, so the island draws nothing through the connection; "
                 "the connection's ramp, oscillation and import limits do not apply")
#: The note those rows carry when the project is labelled off-grid but its
#: saved connection can still import, so they stay judged (GK A, SH 41 O1).
CONN_LABEL_ONLY = "labelled off-grid, but the connection can import"
#: The builders whose rows are judged against the grid connection's own limits.
CONN_BUILDERS = frozenset({_peak_rows, _ramp_row, _oscillation_row})


def grid_case(inp: _Inputs) -> str:
    """The scorecard's one off-grid rule (GK A2 S2), read by its off-grid exclusions, the SSTI UIF row and the
    report pack: ``"grid"``, ``"off_grid"`` (off-grid with the tie closed or labelled only, so the rows stay
    judged) or ``"islanded"`` (off-grid with the tie open)."""
    if _archetype(inp) != "off_grid":
        return "grid"
    return "islanded" if _tie_open(inp) else "off_grid"


def _tie_open(inp: _Inputs) -> bool:
    """True when the saved network shows the connection open: at least one bus
    is marked as the PoC, each is joined to the campus by Links alone, with at
    least one Link, every one held at 0 MW in every hour, and no Line or
    Transformer at it (SH 40's structural PCC rule, `_open_tie_rating`); and
    every import Link is held at 0 MW too. No saved network, no PoC, no Link at
    a PoC, or a conducting path reads False, so the rows stay judged (fail
    closed, GK A #1516)."""
    n = inp.n
    if n is None or "eh_poc" not in n.buses.columns:
        return False
    try:
        from gridspine.producers.campus import _never_conducts, _open_tie_rating
    except ImportError:  # a build without gridspine: the rows stay judged (fail closed)
        return False
    pocs = [b for b in n.buses.index if _truthy(n.buses.at[b, "eh_poc"])]
    return (bool(pocs) and all(_open_tie_rating(n, b) for b in pocs)
            and all(_never_conducts(n, x) for x in inp.links))


#: Rows that rate a unit by its solved size (``_unit_rating``, the SCR gate's capacity): the same
#: "edited since" check as the LOLE row, against the edit counter the solve stamped on the network.
SOLVED_SIZE_ROWS = ("scr", "reactive_range")
STALE_SOLVE_NOTE = "The network was edited after the solve these sizes come from: re-run the solve"


def _edited_since_solve(ctx) -> bool:
    """True when the context's network was edited after the solve that stamped it; False when it was
    not, or when no stamp is known (an unsolved or reloaded network says nothing)."""
    stamp = getattr(ctx.network, "_solved_network_revision", None)
    if not isinstance(stamp, int) or isinstance(stamp, bool):
        return False
    from services import dirty_state
    return dirty_state.revision(ctx) != stamp


def _flag_stale_solve(inp: _Inputs, rows: list[dict]) -> None:
    if inp.n is None or not getattr(inp.n, "_solve_edited", False):
        return
    for r in rows:
        if r["id"] in SOLVED_SIZE_ROWS or r["id"].startswith("motor_start"):
            r["note"] = f"{r['note']}; {STALE_SOLVE_NOTE}" if r.get("note") else STALE_SOLVE_NOTE


def _note_sentences(note: str, keep=()) -> str:
    """A row's note as separate sentences, each ending in a full stop (DC 05d): each "; " clause outside
    brackets becomes its own sentence, its first word capitalised unless it is a name (a label before a
    colon, or one with digits, underscores or capitals)."""
    if not note:
        return note
    held = sorted((k for k in dict.fromkeys(keep) if k and k in note), key=len, reverse=True)
    for i, k in enumerate(held):
        note = note.replace(k, f"\ue000{i}\ue001")
    clauses, depth, cur = [], 0, ""
    for i, ch in enumerate(note):
        depth = max(0, depth + (ch in "([“") - (ch in ")]”"))
        if ch == ";" and depth <= 0:
            clauses.append(cur)
            cur = ""
        else:
            cur += ch
    clauses.append(cur)
    out = []
    for c in clauses:
        c = c.strip()
        if not c:
            continue
        first = c.split(" ", 1)[0].rstrip(".,!?")
        if first.isalpha() and first.islower():
            c = c[0].upper() + c[1:]
        out.append(c if c[-1] in ".?!" else c.rstrip(":").rstrip() + ".")
    text = " ".join(out)
    for i, k in enumerate(held):
        text = text.replace(f"\ue000{i}\ue001", k)
    return text


def _after_note(text: str, units, unsized=()) -> str:
    """The after-mitigation note as sentences, with each unit id named as the app names it, in quotes,
    only where the screen wrote one: a ``'id'`` in the latency words, the ``UPS id: … kept to bridge`` lead, or the ids listed before "sized by
    the run, not counted". Any other word that happens to equal a unit's id is left alone."""
    ids = sorted(dict.fromkeys(map(str, units)), key=len, reverse=True)
    if ids:
        alt = "|".join(map(re.escape, ids))
        text = re.sub(rf"'({alt})'", lambda m: f"“{_display(m.group(1))}”", text)
        text = re.sub(rf"(?<=UPS )({alt})(?=: [\d.e+-]+ MWh kept to bridge)",
                      lambda m: f"“{_display(m.group(1))}”", text)
    every = sorted(dict.fromkeys([*map(str, units), *map(str, unsized)]), key=len, reverse=True)
    if every:
        alt = "|".join(map(re.escape, every))
        text = re.sub(rf"(?<![\w“])((?:{alt})(?:, (?:{alt}))*)(?= sized by the run, not counted)",
                      lambda m: ", ".join(f"“{_display(u)}”" for u in m.group(1).split(", ")), text)
    return _note_sentences(text)


_TRGC_TAG = re.compile(r" \(TRGC \d+\)$")


def _own_reference(rows: list[dict], profile: dict | None) -> None:
    """A requirement name cites TRGC clause numbers only under a grid code whose process is ``trgc``
    (the SAGC chain); under RfG/DCC or a generic code the name stands without them."""
    if (profile or {}).get("process") == "trgc":
        return
    for r in rows:
        r["requirement"] = _TRGC_TAG.sub("", r["requirement"])


def grid_readiness(project_dir, network, profile_id: str, *, profile_dirs=(),
                   eh_study: dict | None = None, study_edited: bool | None = None,
                   study_corrected: bool = False, campus_outdated: str | None = None) -> dict:
    """The scorecard of the project at ``project_dir`` (``network`` its saved
    network, or None) against grid-code profile ``profile_id``.

    ``eh_study`` is the project's reliability-study record when the caller
    has one for it (``report.sections.certification``), ``study_edited``
    whether the network was edited since (``study_state.edited_since``),
    ``study_corrected`` whether an app update corrected its calculation since and
    ``campus_outdated`` why its last campus study no longer answers."""
    profile, error = _load_profile(profile_id, profile_dirs)
    inp = _Inputs(project_dir, network, profile, error, eh_study, study_edited, study_corrected)
    inp.campus_outdated = campus_outdated
    rows, sk_built, conn_built = [], set(), set()
    for build in _BUILDERS:
        out = build(inp)
        out = out if isinstance(out, list) else [out]
        if build in SK_BUILDERS:
            sk_built.update(r["id"] for r in out)
        if build in CONN_BUILDERS:
            conn_built.update(r["id"] for r in out)
        rows += out
    _own_reference(rows, inp.profile)
    excluded = []
    if (case := grid_case(inp)) != "grid":
        why = {**dict.fromkeys(sk_built, SK_OFF_GRID), **dict.fromkeys(_VS, VS_OFF_GRID), **dict.fromkeys(_STRENGTH, VS_OFF_GRID),
               **dict.fromkeys(SUBSYNC_PCC_ROWS, SUBSYNC_OFF_GRID)}
        if case == "islanded":
            why.update(dict.fromkeys(conn_built, CONN_OFF_GRID))
        elif inp.links:
            for r in rows:
                if r["id"] in conn_built:
                    r["note"] = f"{r['note']}; {CONN_LABEL_ONLY}" if r.get("note") else CONN_LABEL_ONLY
        excluded = [{"id": r["id"], "requirement": r["requirement"], "reason": why[r["id"]]}
                    for r in rows if r["id"] in why]
        rows = [r for r in rows if r["id"] not in why]
    _flag_stale_solve(inp, rows)
    _after_battery(inp, rows)
    settings = {"ramp_rate": ("connection_ramp", _ramp_default(inp), "pq_profile"),
                "oscillation": ("oscillation", GENERIC_OSCILLATION_PCT),
                "scr": ("fault_level", None)}
    for r in rows:
        if r["id"] in settings:
            r["setting"] = _setting(inp, *settings[r["id"]])
    kept = [u.get("note") for u in inp.user_limits.values() if u.get("note")]
    for r in rows:
        r["note"] = _note_sentences(r.get("note") or "", kept)
    counts = {v: sum(r["verdict"] == v for r in rows) for v in VERDICTS}
    after = sum(r["verdict"] in ("fail", "warn") and (r.get("after_battery") or {}).get("verdict") == "pass"
                for r in rows)
    return {"schema": SCHEMA, "profile": {"id": profile_id, "title": (profile or {}).get("title"),
                                          "error": error},
            "template_id": inp.meta.get("id"), **_load_words_key(inp), **_layout_key(inp),
            "envelope": inp.envelope is not None,
            "rows": rows, "excluded": excluded, "summary": {**counts, "assumed": sum(r["assumed"] for r in rows),
                                      "red_flags": counts["fail"] + counts["warn"],
                                      "pass_after_mitigation": after},
            "basis": ("advisory screening of the saved network and its sidecars; never blocks Run. "
                      "A fail is a red flag to take to the network operator; unknown means an "
                      "input is missing, never a pass")}


def _no_limit_details() -> tuple[str, ...]:
    """The details a campus check row carries for "the grid code sets no limit" (never copied here)."""
    try:
        from gridspine.static import campus_compliance, unbalance
    except ImportError:  # a build without gridspine has no campus run to read
        return ()

    return (campus_compliance.NO_LIMIT, unbalance.NO_LIMIT)


_JUDGED = ("pass", "warn", "fail")


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def readiness_count(summary: dict, after_run_rows: list[dict] | None, *, stale: bool = False,
                    unreadable: bool = False) -> dict:
    """The one grid-readiness count (coherence 07, DC-COH-D3 (a)), built once for
    Guided section 3, the Expert Issues scorecard, the Results Summary and the
    Guided results line.

    ``before_run`` is the scorecard's own count (input checks, known before any
    solve); ``after_run`` counts the campus run's PCC grid checks with the
    proposed measures (``after_run_rows``: its compliance rows, None when no run
    exists). An unknown row is neither passed nor judged; "no limit" and "not
    checked" say why. ``text`` holds the sentences every reader shows."""
    s = summary
    total = s["pass"] + s["warn"] + s["fail"] + s["unknown"]
    before = {"red_flags": s["red_flags"], "unknown": s["unknown"], "assumed": s["assumed"],
              "pass": s["pass"], "pass_after_mitigation": s["pass_after_mitigation"], "total": total}
    rows = after_run_rows or []
    if unreadable or not rows:
        # Not judged is not zero: every figure is None, never 0 (GK B4); an unreadable run says so.
        after = {"state": "unreadable" if unreadable else "not_run", "pass": None, "judged": None,
                 "without_limit": None, "not_checked": None}
    else:
        # Only a pass, warn or fail is judged; unknown, blank or NaN is not, and says why it was left out.
        judged = [r for r in rows if r.get("status_with_measures") in _JUDGED]
        no_limit = sum(str(r.get("detail") or "").startswith(_no_limit_details())
                       for r in rows if r.get("status_with_measures") not in _JUDGED)
        after = {"state": "stale" if stale else "ready",
                 "pass": sum(r.get("status_with_measures") == "pass" for r in judged), "judged": len(judged),
                 "without_limit": no_limit, "not_checked": len(rows) - len(judged) - no_limit}
    said = f"{after['pass']} of {after['judged']} pass" if after["judged"] else "none could be judged"
    if after["judged"] and after["not_checked"]:
        said += f", {after['not_checked']} not judged"
    late = {"not_run": "grid study not run yet",
            "unreadable": "grid checks could not be read: run the study again",
            "stale": f"grid checks after the run (out of date): {said}",
            "ready": f"grid checks after the run: {said}"}[after["state"]]
    mitig = f" · {s['pass_after_mitigation']} pass with the battery or UPS" if s["pass_after_mitigation"] else ""
    flags = _plural(s["red_flags"], "red flag", "red flags")
    text = {
        "guided": (f"{_plural(s['red_flags'], 'thing', 'things')} to look at · {s['unknown']} not yet known"
                   f"{mitig} · {late}"),
        "expert": f"{flags} · {s['unknown']} unknown · {s['assumed']} assumed{mitig} · {late}",
        "headline": (f"{s['pass']} of {total} grid-readiness checks pass" + (f" · {flags}" if s["red_flags"] else "")
                     + f" · {late}"),
    }
    return {"before_run": before, "after_run": after, "text": text}


def _campus_after_run(project) -> tuple[list[dict] | None, bool, bool]:
    """The campus run's PCC grid-check rows (with the proposed measures when it
    invested), whether the run is stale and whether its table could not be read;
    ``(None, False, False)`` with no run. The invested table is preferred, as
    the results panel shows it. Read only: no campus directory is made for a
    project that never had one."""
    import pandas as pd
    from services import campus_electrical_service as ce, project_registry

    d = project_registry.project_dir(project) / ce.SUBDIR
    try:
        from gridspine.drivers import campus_study as cs
    except ImportError:
        # A build without gridspine cannot read a run: one that is there reads unreadable, never "not run yet".
        return None, False, (d / "run").is_dir()
    # with switches in the file, the table with an earlier run's purchases is not this campus's
    invested = () if ce.switches_now(d) else (cs.COMPLIANCE_INVESTED_CSV,)
    for name in (*invested, cs.COMPLIANCE_CSV):
        f = d / "run" / name
        if f.is_file():
            try:
                rows = pd.read_csv(f).fillna("").to_dict("records")
            except (OSError, ValueError, pd.errors.ParserError):
                return None, False, True
            if not rows:
                return rows, False, False
            # ``ce._stale`` reads "fresh" when a file it compares is missing and raises on a bad manifest:
            # either way the run's freshness is unknown, which is unreadable, never fresh.
            if not ce.run_files_present(project):
                return None, False, True
            try:
                ce.load_yaml((d / ce.CAMPUS_FILE).read_bytes())    # ``ce._stale`` calls an unreadable one stale
                older = name == cs.COMPLIANCE_INVESTED_CSV and not ce.invested_every_hour(d / "run")
                return rows, older or ce._stale(project, d), False
            except Exception:  # noqa: BLE001 - a corrupt manifest or campus file is a named unreadable state, not a crash
                return None, False, True
    return None, False, False


def grid_readiness_for(project, profile: str | None = None, *, source: str = "live") -> dict:
    """The scorecard of a registered project: its network, its published
    grid codes, and the active session's reliability study when this project
    is the active one. ``profile`` defaults to the project's grid code
    (``grid_code_setting.resolve``). ``source="live"`` (the screen) reads the loaded
    network when the project is loaded, unsaved edits included (DC
    grid-readiness walkthrough 04); ``"saved"`` (the report, whose other
    chapters read the saved project) reads the saved file only. The answer's
    ``network`` names which: ``live``, ``saved`` or ``out_of_date``."""
    from services import campus_electrical_service as ce

    d, n, profile, codes, unsaved = _project_inputs(project, profile, source)
    from services.study_state import corrected_since

    record, edited = _active_study(d)
    after_rows, after_stale, after_unreadable = _campus_after_run(project)
    outdated = ("The campus study's record could not be read. Run the campus study again" if after_unreadable
                else "The campus study is out of date. Run it again" if after_stale else None)
    out = grid_readiness(d, n, profile, profile_dirs=(codes,), eh_study=record, study_edited=edited,
                         study_corrected=corrected_since(record), campus_outdated=outdated)
    # "live": the rows read the loaded network, unsaved edits included;
    # "out_of_date": it was busy, so the saved file was read and may lag them.
    out["network"] = unsaved
    # SCORECARD-STALE-1: whether this profile is still the code the last campus run was held to.
    out["profile"]["since_run"] = ce.grid_code_since_run(project, profile)
    # Coherence 07: the one count; the campus run's PCC grid checks are its after-the-run rows.
    out["count"] = readiness_count(out["summary"], after_rows, stale=after_stale, unreadable=after_unreadable)
    return out


class RampUnreadable(Exception):
    """The project's connection ramp limit cannot be read; the message says why
    ("The ramp limit could not be read: …", DC 40c R3). Islanded is not this: it has no ramp (None)."""


def connection_ramp(project) -> float | None:
    """The project's connection ramp limit (MW/min): the scorecard's ``ramp_rate`` row, built alone with the same
    `_ramp_row` the full scorecard uses, so the sizing paths and the load views share one source, the study basis's
    poc_ramp (study-chain 09, DC40C-RAMP (a)). None only when the project is islanded: its connection rows are
    excluded (SH41-OFFGRID-1). A limit that cannot be read raises RampUnreadable saying why, never None. A read: no
    lock, nothing written."""
    from fastapi import HTTPException

    try:
        d, n, profile, codes, _ = _project_inputs(project, None, "live")
    except HTTPException as exc:  # a grid-code setting that cannot be read: its own words
        detail = exc.detail if isinstance(exc.detail, dict) else {}
        raise RampUnreadable(RAMP_UNREADABLE.format(
            str(detail.get("message") or "the project's grid code cannot be read").rstrip("."))) from exc
    except (OSError, ValueError, KeyError) as exc:
        logger.warning("connection_ramp: project inputs unreadable: %s", exc, exc_info=True)
        raise RampUnreadable(RAMP_UNREADABLE.format("the project's network cannot be read")) from exc
    return ramp_in(d, n, *_load_profile(profile, (codes,)))


def ramp_in(project_dir, n, profile=None, profile_error=None) -> float | None:
    """``connection_ramp`` for a caller that holds the project's folder and network. ``profile`` and ``profile_error``:
    the grid code's, for ``_Inputs``; the limit itself is the study basis's."""
    inp = _Inputs(project_dir, n, profile, profile_error, None, None)
    if grid_case(inp) == "islanded":
        return None
    row = _ramp_row(inp)
    if row["limit"] is None:
        raise RampUnreadable(row["source"])
    ramp = float(row["limit"])
    if not (math.isfinite(ramp) and ramp > 0):
        raise RampUnreadable(RAMP_UNREADABLE.format(f"a limit of {ramp:g} MW/min is not a finite number above 0"))
    return ramp


def ssti_screens_for(project) -> dict:
    """The SSTI screens of a registered project as its saved scorecard reads them, for the report pack
    (GC-08 slice B, GK A2 S1, S2): ``read`` (the run's files, ``_ssti_read``), ``rows`` (the scorecard's three
    SSTI rows, before the off-grid exclusions) and ``case`` (``grid_case``).

    A project whose inputs cannot be read (settings that are not a record, an unknown profile, a network file
    that does not load) reads ``pending`` while the run has no SSTI screens yet, else ``unreadable`` with a
    plain reason; ``rows`` is then empty and ``case`` None (GC-08c, GK A2 N1)."""
    from services import project_registry

    try:
        d, n, profile, codes, _ = _project_inputs(project, None, "saved")
    except Exception as exc:  # noqa: BLE001 — every failure reads pending or a plain reason, never a traceback
        logger.warning("GC-08: the project's inputs could not be read", exc_info=True)
        read = _ssti_read(project_registry.project_dir(project))
        why = _inputs_reason(exc)
        if read["state"] == "read":
            read = {"state": "unreadable", "reason": f"The SSTI screens cannot be judged: {why}"}
        elif read["state"] == "pending":
            # a broken settings file is never hidden behind "not run yet" (GK A2 C3)
            read = dict(read, reason=f"{read['reason']}. {why[0].upper()}{why[1:]}")
        return {"read": read, "rows": [], "case": None}
    loaded, error = _load_profile(profile, (codes,))
    inp = _Inputs(d, n, loaded, error, None, None)
    read = _ssti_read(d)
    return {"read": read, "rows": _ssti_judged(inp, read), "case": grid_case(inp)}


def _inputs_reason(exc: Exception) -> str:
    """The plain reason a project's unreadable inputs give in the pack, as a clause: an HTTP error's own
    message (an unknown grid-code profile), else what could not be read and the error's kind; never a path
    or a traceback."""
    from fastapi import HTTPException

    detail = exc.detail if isinstance(exc, HTTPException) else None
    message = detail.get("message") if isinstance(detail, dict) else detail
    if isinstance(message, str) and message.strip():
        return message.strip()
    return f"the saved project's settings or network could not be read ({type(exc).__name__})"


def _project_inputs(project, profile: str | None, source: str):
    """A registered project's directory, network, profile id, grid-code folder and network source, as
    ``grid_readiness_for`` documents them."""
    import pypsa
    from fastapi import HTTPException

    from services import campus_electrical_service as ce
    from services import project_registry

    d = project_registry.project_dir(project)
    codes = d / ce.SUBDIR / ce.GRID_CODES_SUBDIR
    if profile is None:
        # GRID-04: the project's grid code (its setting, else the last run's, else the default).
        from services import grid_code_setting

        code = grid_code_setting.resolve(project)
        if code["unreadable"]:
            raise HTTPException(status_code=422, detail={
                "error_kind": "grid_code_setting_unreadable", "message": code["unreadable"]})
        if code["missing"] and code["source"] == "set":
            # G4-2: the project's own setting no longer loads: named as the setting, never replaced.
            raise HTTPException(status_code=422, detail={
                "error_kind": "unknown_grid_code_profile",
                "message": f"The project's grid code {code['id']} is not found: it was deleted or renamed. "
                           "Set the grid code again in Connection."})
        if code["source"] == "set":
            profile = code["id"]
        else:
            # No code set: the last run's, read as before GRID-04 (G4-5), so a saved settings file that is not
            # a record is named as unreadable rather than taken as "no last run".
            saved = _read_json(d / ce.SUBDIR / ce.SETTINGS_FILE)
            profile = (saved or {}).get("profile") or ce.DEFAULTS["profile"]
    known = _known_profiles(codes)
    if known is not None and profile not in known:
        raise HTTPException(status_code=422, detail={
            "error_kind": "unknown_grid_code_profile",
            "message": f"unknown grid-code profile {profile!r}; known {sorted(known)}"})
    # DC grid-readiness walkthrough 04: unsaved edits are read, not the saved file.
    n, unsaved = _live_network(project) if source == "live" else (None, "saved")
    if n is None:
        nc = d / ce.NETWORK_FILE
        if nc.is_file():
            with ce._netcdf_lock():
                n = pypsa.Network(str(nc))
            from services.solver.earlier_results import drop_a_plan_with_gaps

            drop_a_plan_with_gaps(n)  # its sizes are none either (E1-62)
    return d, n, profile, codes, unsaved


#: How long the scorecard waits for a busy network before it reads the saved file.
LIVE_LOCK_TIMEOUT_S = 2.0


def _live_network(project) -> tuple[Any, str]:
    """A copy of the project's in-memory network when it is loaded, with
    ``"live"`` (it holds every edit, saved or not); ``(None, "saved")`` when
    it is not loaded; ``(None, "out_of_date")`` when its mutation lock stays
    held (a solve), so the saved file is read and may lag unsaved edits."""
    try:
        from services import project_registry
        from services.pypsa_service import PyPSAService

        # The registry key is the project's org and uuid: only the context of the
        # project the route authorised is read (GK A L2).
        ctx = PyPSAService.get_context(project_registry.registry_key(project))
    except Exception:  # noqa: BLE001 — not loaded reads the saved file
        return None, "saved"
    if ctx is None:
        return None, "saved"
    lock = ctx.mutation_lock
    if not lock.acquire(timeout=LIVE_LOCK_TIMEOUT_S):
        return None, "out_of_date"
    try:
        from services.study.findings import copy_network

        live = copy_network(ctx.network)  # a solved network holds its solver model, which PyPSA will not copy
        live._solve_edited = _edited_since_solve(ctx)
        return live, "live"
    finally:
        lock.release()


def _known_profiles(codes: pathlib.Path) -> set | None:
    """The shipped and published profile ids, or None when they cannot be
    listed (no gridspine, a broken project file): the scorecard then reports
    the load error on its rows instead of refusing."""
    try:
        from gridspine.drivers.campus_study import grid_code_profiles
        return set(grid_code_profiles(extra_dirs=(codes,)))
    except Exception:  # noqa: BLE001 — listing is best effort; the rows carry the error
        return None


def _active_study(project_dir: pathlib.Path) -> tuple[dict | None, bool | None]:
    """The active context's reliability-study record and its edited-since
    flag, when the active context is this project; else (None, None)."""
    try:
        from services.pypsa_service import PyPSAService
        from services.study_state import edited_since

        ctx = PyPSAService.get_active_context()
    except Exception:  # noqa: BLE001 — no active context is "no study", not an error
        return None, None
    storage = getattr(ctx, "storage_dir", None)
    if not storage or pathlib.Path(storage).resolve() != pathlib.Path(project_dir).resolve():
        return None, None
    record: Any = ctx.solver_state.get("eh_study") if hasattr(ctx, "solver_state") else None
    if not isinstance(record, dict) or record.get("status") == "running":
        return None, None
    return record, edited_since(record)
