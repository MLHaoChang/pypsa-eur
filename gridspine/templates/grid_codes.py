"""Grid-code profiles: the connection-point limits, each with its clause and a
provenance tag (increment 10; extracted profiles, plan C10).

A profile is a small table of limits (steady-state voltage bands by nominal
voltage, the reactive range a TSO may require, the rapid-voltage-change
limit). Every limit carries the clause it comes from and one of three tags:

``code``
    A number the regulation states.
``assumed``
    An engineering choice the code leaves open.
``extracted``
    A number the copilot read from an uploaded grid-code document, which no
    person has confirmed yet. It names the ``page`` it came from (1-based) and
    a verbatim ``quote``. ``confirm_limit`` turns it into ``code`` and keeps
    both, so a confirmed limit still shows where it was read.

The same rule as the unit templates applies: a report must be able to say
which rule it applied and how sure that rule is, so a limit without a clause
or tag is refused at load, not defaulted. A ``code`` limit may carry a page
and quote too; an ``assumed`` one may not, since it cites no text.

A profile that cites pages (any ``extracted`` limit, or a ``page`` on any
limit) names its source in ``document``: ``{sha256, filename, title}``. The
hash is of the uploaded file, which the project keeps under that hash.

A profile may carry these optional keys:

``campus_voltage``
    A design band (``v_min``, ``v_max``, clause, tag) for the buses inside
    the campus. Without it a study holds those buses to the ``voltage_bands``.
``q_range_ibr``
    A reactive CAPABILITY required of the on-site inverter-based resources,
    as a fraction of their rating at rated active power (IEEE 2800), with a
    ``reference`` saying what the fraction is of. Unlike ``q_range_demand``
    (a band on the site's exchange at the connection point) it is checked per
    unit, where the unit ratings are known.
``voltage_bands[].v_max_30min``
    A time-limited upper voltage above ``v_max`` (IEEE 2800 / PRC-029's 30
    minutes). Reported with the dynamic requirements, never enforced.
``rvc_limit_infrequent_pct``
    The infrequent tier of a two-tier rapid-voltage-change limit (e.g. 1 %
    frequent, 3 % infrequent); ``rvc_limit_pct`` is then the frequent tier.
    It may not be below ``rvc_limit_pct``.
``q_capability_pq``
    A reactive band at the connection point that depends on the active
    power: ``points`` ``[[p_pu, q_min_pu, q_max_pu], ...]``, interpolated
    linearly, with ``p_pu`` strictly ascending. Every value is per unit of
    the connection capacity (``p_ref``, the base of ``q_range_demand``).
    Signs are the study's at the connection point: ``p_pu`` is positive
    when the site imports active power, and a ``q`` is positive when the
    grid supplies reactive power into the site. A site that imports and
    exports states points on both sides of zero.
``pf_min_lagging``, ``pf_min_leading``
    Asymmetric power-factor limits at the connection point, each a value in
    (0, 1]. Lagging is reactive power drawn from the grid (``q`` > 0 above),
    leading is reactive power sent to it. ``q_range_demand`` stays as the
    symmetric band.
``thd_limit_pct``
    The total harmonic voltage distortion limit at the connection point, %
    of the fundamental (grid-to-process issue 17), a positive number.
``harmonic_limits_pct``
    Per-order harmonic voltage limits at the connection point:
    ``orders`` ``{h: % of the fundamental}``, h a whole number 2..50, each
    limit a positive number. The harmonic screen judges on whichever of
    the two is set.
``harmonic_resonance_clearance_h``
    The least distance, in harmonic orders, between a network resonance
    seen from the connection point and an order that counts (6k +- 1 and
    the units' spectra) (datacenter grid readiness issue 12, the harmonic
    impedance scan), a positive number.
``ssti_uif_threshold``
    The unit interaction factor above which a synchronous machine near a
    converter plant needs an EMT SSTI study (grid-compliance GC-08, TRGC 19),
    a positive number.
``subsync_torsional_clearance_hz``
    The least distance, in Hz, between the complement f0 - f_er of a series
    resonance seen from the connection point and a machine's torsional mode
    (grid-compliance GC-08, TRGC 20), a positive number.
``pst_limit``, ``plt_limit``
    The short-term and long-term flicker severity limits at the connection
    point (grid-to-process issue 17), positive numbers. The flicker screen
    judges on whichever of the two is set.
``q_capability_unit``
    A reactive capability required of EACH generating or storage unit
    against its active power (datacenter grid readiness issue 15): the
    same ``points`` shape and checks as ``q_capability_pq``, but per unit
    of the unit's own rated active power (``p_mw``), and in the generator
    convention: a ``q`` is positive when the unit delivers reactive power
    (over-excited) and negative when it absorbs. ``q_capability_pq`` is
    the site's band at the connection point, in the site's convention (a
    ``q`` positive when the grid supplies the site, per unit of ``p_ref``).
    ``campus_reactive.ibr_q_curve`` checks it.
``voltage_deadband_pct``
    The voltage-control deadband, % of nominal voltage either side, inside
    which a unit in voltage control does not change its reactive output; a
    positive number. Reported (``reported_requirements``), never checked
    here. When the profile also states ``q_v_slope_pct``, the
    voltage-control step uses it as the deadband of the plant's Q(V) droop
    at the PoC (``static/voltage_control.py``, plan GC-02).
``unbalance_limit_pct``
    The negative-sequence voltage unbalance limit at the connection point,
    % of the positive sequence (datacenter grid readiness issue 12), a
    positive number.
``current_tdd_standard``
    The standard whose current-distortion limits the TDD screen applies at
    the connection point (datacenter readiness 12), one of
    ``CURRENT_TDD_STANDARDS``. Without it the TDD screen reads unknown.
``angle_limit_deg``
    The voltage-angle limit across a branch, in degrees (datacenter grid
    readiness issue 18), a positive number below 90. The planning-criteria screen
    judges its angle check on it when no ``AngleLimit`` is passed; without
    either, the angle verdict reads unknown.
``pv_margin_min_pct``
    The least P–V real-power margin at the connection point, % of the planned
    import (study harness issue 18), a positive number. The grid-readiness
    P–V row judges the screened margin on it; without it the row shows a
    planning-practice placeholder.
``qv_margin_min_mvar``
    The least Q–V reactive margin at the connection point, Mvar (study harness
    issue 18), a number >= 0. The grid-readiness Q–V row judges on it as the
    P–V row does.
``scr_min``, ``escr_min``, ``wscr_min``
    The least short-circuit ratio, effective SCR and weighted SCR the code
    states at a point of connection (plan GC-03), each a positive number.
    Each grid-readiness strength row judges its own ratio on its own key
    only; without it the row reads unknown. No shipped profile carries one.
``load_ramp_mw_per_min``, ``load_variation_limit``, ``lcl_ride_through_band``, ``stage1_ds_over_ssc_pct``, ``ride_through_transfer_counts``
    The limits on a large load's variation (asset-sizing loop AS-08).
    ``load_ramp_mw_per_min`` is the ramp limit, a positive number.
    ``load_variation_limit`` is the change in active power allowed within a
    window: ``value`` MW per ``window_s`` seconds, both positive.
    ``lcl_ride_through_band`` is the voltage band a large controllable load
    must ride through: ``v_min`` < 1 < ``v_max`` (per unit) for ``duration_s``
    seconds. ``stage1_ds_over_ssc_pct`` is the IEC TR 61000-3-7 Stage 1 limit on
    the load step over the short-circuit power, (dS/S_sc)max in %, for
    fewer than ``r_max_per_min`` changes per minute (both positive). ``ride_through_transfer_counts``
    is true when the profile accepts transfer to BESS or a genset as
    ride-through; false or absent, intent D (no UPS) is warned
    (``ride_through_transfer_warning``). ``load_variation_limits`` returns all
    five, a missing one as a marked ``assumed`` default (``LOAD_VARIATION_DEFAULTS``).
``dynamic_requirements``
    What a steady-state study cannot show (ride-through, RoCoF, frequency
    response, pending rules): ``{id, requirement, value, clause, source,
    applies_to}`` each, ``applies_to`` one of ``ibr``, ``load``, ``facility``,
    and optionally a ``kind`` (``DYNAMIC_KINDS``) and a ``unit``.
    ``reported_requirements`` lists them with status ``reported``, as
    "needs an RMS study"; they are never passed and never counted in a verdict.
Dynamic envelopes (GC-07; ``readback/judge.py`` judges read-back results
against them; each a limit with ``clause`` and ``source`` like every other)
    ``lvrt_curve`` / ``hvrt_curve``: ``points`` ``[[t_s, v_pu], ...]``, the
    time from fault inception and the voltage the plant must ride through
    (on or above the LVRT curve, on or below the HVRT curve). Times start at 0
    and never decrease; linear between distinct times, a repeated time is a
    vertical step (the later point holds from that time on), the last value
    holds after the last point.
    ``reactive_current_injection``: ``k_gain`` (additional reactive current
    per voltage deviation beyond the deadband, pu/pu), ``deadband_pu``,
    ``target_pct`` of that current to reach within ``rise_time_s``.
    ``active_power_recovery``: back to ``recovery_pct`` of the pre-fault
    active power within ``time_s`` of fault clearing, optionally at an average
    rate of at least ``ramp_min_pu_per_s``.
    ``setpoint_step_response``: ``rise_level_pct`` of the change reached
    within ``rise_time_s``, inside ``settling_band_pct`` of the change within
    ``settling_time_s``, overshoot at most ``overshoot_max_pct`` of the change.
    ``frequency_droop``: ``droop_pct`` on ``nominal_hz`` beyond
    ``deadband_hz``, measured droop within ``tolerance_pct`` percentage points.
    Every number is finite; percentages in (0, 100] (``overshoot_max_pct``
    from 0); times from 0. An absent key leaves the check ``unknown``.
``notes``
    Text the report carries with the profile (scope, what is unverified).

Each of these is optional and has no default: a profile without one sets
no such limit, and a check against it says the grid code sets no limit,
with status ``unknown`` (``campus_compliance.NO_LIMIT``), never pass or fail.

Any other key is loaded and logged as a warning: a project or extracted
profile may carry extras, but a misspelt key would otherwise switch a check
off without a word (``PROFILE_KEYS``).

The shipped profiles live in one file, ``data/grid_codes.yaml``. A project
keeps its own as one YAML file per profile, named ``<profile id>.yaml``, in
a directory passed as ``extra_dirs``. A project profile is listed and loaded
next to the shipped ones, and may not take a shipped profile's name. A
profile id is lower-case letters, digits and ``_``, at most 64 characters
(``PROFILE_ID``); a name that is not one never reaches the disk, and a file
whose stem is not one is not a profile.

yaml/pandas only, like the rest of ``templates/``; never the unsafe full
``yaml.load``.
"""
import copy
import logging
import re
from pathlib import Path

import yaml

from gridspine.schema.contracts import ContractError
from gridspine.schema.refusal import clip, is_finite_number, short
from gridspine.templates.yaml_read import read_yaml

_DEFAULT = Path(__file__).parent / "data" / "grid_codes.yaml"
SOURCES = frozenset({"code", "assumed", "extracted"})
_REQUIRED = ("title", "voltage_bands", "q_range_demand", "rvc_limit_pct")
#: A profile id: also a file stem in a project directory, hence so narrow.
PROFILE_ID = re.compile(r"[a-z0-9_]{1,64}")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_DOCUMENT_KEYS = ("sha256", "filename", "title")
_SINGLE_LIMITS = ("q_range_demand", "rvc_limit_pct", "campus_voltage", "q_range_ibr", "rvc_limit_infrequent_pct",
                  "q_capability_pq", "pf_min_lagging", "pf_min_leading", "thd_limit_pct", "harmonic_limits_pct",
                  "harmonic_resonance_clearance_h", "pst_limit", "plt_limit",
                  "unbalance_limit_pct",
                  "ssti_uif_threshold", "subsync_torsional_clearance_hz",
                  "current_tdd_standard",
                  "q_capability_unit",
                  "voltage_deadband_pct",
                  "angle_limit_deg",
                  "pv_margin_min_pct", "qv_margin_min_mvar",
                  "load_ramp_mw_per_min", "load_variation_limit", "lcl_ride_through_band", "stage1_ds_over_ssc_pct",
                  "ride_through_transfer_counts",)
#: The grid-strength minima (plan GC-03, ``static/strength.py``): the least SCR, ESCR and WSCR the code
#: states at a PoC. Optional, and no shipped profile carries one unless the public code states it by
#: clause; absent, the strength row reads "unknown", never pass.
STRENGTH_KEYS = ("scr_min", "escr_min", "wscr_min")
_SINGLE_LIMITS += STRENGTH_KEYS
#: Every key a profile may carry; any other is loaded with a warning.
PROFILE_KEYS = frozenset({"title", "voltage_bands", "q_range_demand", "rvc_limit_pct", "campus_voltage",
                          "q_range_ibr", "rvc_limit_infrequent_pct", "q_capability_pq", "pf_min_lagging",
                          "pf_min_leading", "thd_limit_pct", "harmonic_limits_pct", "harmonic_resonance_clearance_h",
                          "ssti_uif_threshold", "subsync_torsional_clearance_hz",
                          "dynamic_requirements", "notes",
                          "document", "name", "pst_limit", "plt_limit",
                          "unbalance_limit_pct",
                          "current_tdd_standard",
                          "q_capability_unit",
                          "voltage_deadband_pct",
                          "angle_limit_deg",
                          "pv_margin_min_pct", "qv_margin_min_mvar",
                          "load_ramp_mw_per_min", "load_variation_limit", "lcl_ride_through_band", "stage1_ds_over_ssc_pct",
                  "ride_through_transfer_counts",})
PROFILE_KEYS = PROFILE_KEYS | frozenset(STRENGTH_KEYS)
#: The submission process a profile puts in force (owner decision GRID-04): ``trgc`` is the SAGC Technical
#: Requirements for Grid Connection chain, the 25 deliverables the app's grid-compliance tracker follows. A
#: profile without the key puts no submission chain in force. It says which process applies, not a limit.
PROCESSES = ("trgc",)
PROFILE_KEYS = PROFILE_KEYS | {"process"}
#: The voltage-control keys (plan GC-02, ``static/voltage_control.py``): ``q_v_slope_pct`` (the Q(V)
#: droop's slope, % voltage for the full Q_max), ``voltage_control_modes`` (the modes the code asks the
#: plant to offer) and ``q_band_v_range_pu`` (``min``/``max``: the PoC voltages over which the code states
#: ``q_capability_pq``; the P-Q chart judges only those). Absent, the step reads "unknown", never pass.
VOLTAGE_CONTROL_KEYS = ("q_v_slope_pct", "voltage_control_modes", "q_band_v_range_pu")
#: The control modes ``voltage_control_modes`` may name (``voltage_control.MODES``).
VOLTAGE_CONTROL_MODES = ("q_fixed", "pf", "v_control", "q_of_v")
_SINGLE_LIMITS += VOLTAGE_CONTROL_KEYS
PROFILE_KEYS = PROFILE_KEYS | set(VOLTAGE_CONTROL_KEYS)
#: ``angle_limit_deg`` stays below this: past 90 degrees a branch is beyond its steady-state transfer limit
#: (P = V1 V2 / X sin delta peaks at 90).
ANGLE_LIMIT_MAX_DEG = 90.0
#: The standards ``current_tdd_standard`` may name (``static/current_tdd.py``).
CURRENT_TDD_STANDARDS = ("ieee519-2014",)
#: Every key a voltage band may carry.
BAND_KEYS = frozenset({"kv_min", "kv_max", "kv_max_inclusive", "v_min", "v_max", "v_max_30min",
                       "clause", "source", "page", "quote"})
_APPLIES_TO = ("ibr", "load", "facility")
_DYNAMIC_KEYS = ("id", "requirement", "value", "clause", "source", "applies_to")
#: What a dynamic requirement's optional ``kind`` may be.
DYNAMIC_KINDS = ("vrt", "post_fault_recovery", "dynamic_voltage_support", "rocof_withstand", "droop",
                 "fast_frequency_response", "pod")
_log = logging.getLogger(__name__)
_BAND_PATH = re.compile(r"voltage_bands\[(0|[1-9][0-9]*)\]")
#: The dynamic envelopes (GC-07): the field each must carry, with its range.
#: A range is (low, high, low_inclusive); high is inclusive, None is unbounded.
_PCT = (0.0, 100.0, False)
_FROM_ZERO = (0.0, None, True)
_POSITIVE = (0.0, None, False)
DYNAMIC_ENVELOPES = {
    "lvrt_curve": {},
    "hvrt_curve": {},
    "reactive_current_injection": {"k_gain": _POSITIVE, "deadband_pu": _FROM_ZERO, "target_pct": _PCT,
                                   "rise_time_s": _FROM_ZERO},
    "active_power_recovery": {"recovery_pct": _PCT, "time_s": _FROM_ZERO},
    "setpoint_step_response": {"rise_level_pct": _PCT, "rise_time_s": _FROM_ZERO, "settling_time_s": _FROM_ZERO,
                               "settling_band_pct": _PCT, "overshoot_max_pct": (0.0, 100.0, True)},
    "frequency_droop": {"droop_pct": _PCT, "deadband_hz": _FROM_ZERO, "nominal_hz": _POSITIVE,
                        "tolerance_pct": _PCT},
}
#: Optional fields of a dynamic envelope.
_DYNAMIC_ENVELOPE_OPTIONAL = {"active_power_recovery": {"ramp_min_pu_per_s": _POSITIVE}}
DYNAMIC_ENVELOPE_KEYS = tuple(DYNAMIC_ENVELOPES)
_SINGLE_LIMITS += DYNAMIC_ENVELOPE_KEYS
PROFILE_KEYS = PROFILE_KEYS | frozenset(DYNAMIC_ENVELOPE_KEYS)


def _check_limit(name, lim, where):
    if not isinstance(lim, dict):
        raise ContractError(f"{where}: {name} must be a mapping, got {type(lim).__name__}")
    for key in ("clause", "source"):
        if not lim.get(key):
            raise ContractError(f"{where}: {name} has no {key}; every limit states its clause and tag")
    if not isinstance(lim["source"], str) or lim["source"] not in SOURCES:
        raise ContractError(
            f"{where}: {name} has unknown source {short(lim['source'])}; allowed {sorted(SOURCES)}"
        )
    _check_citation(name, lim, where)


def _check_citation(name, lim, where):
    """``page`` and ``quote``: required on an extracted limit, allowed on a
    code one, refused on an assumed one; well-formed wherever they appear."""
    source = lim["source"]
    if source == "extracted":
        for key in ("page", "quote"):
            if key not in lim:
                raise ContractError(
                    f"{where}: {name} is extracted but has no {key}; an extracted limit names the page "
                    "it was read from and quotes it verbatim"
                )
    if source == "assumed" and ("page" in lim or "quote" in lim):
        raise ContractError(
            f"{where}: {name} is assumed but carries a page or quote; an assumed limit cites no text "
            "(tag it code or extracted, or drop the page and quote)"
        )
    if "page" in lim:
        page = lim["page"]
        if not isinstance(page, int) or isinstance(page, bool) or page < 1:
            raise ContractError(f"{where}: {name}.page must be a whole page number from 1, got {short(page)}")
    if "quote" in lim:
        quote = lim["quote"]
        if not isinstance(quote, str) or not quote.strip():
            raise ContractError(f"{where}: {name}.quote must be non-empty text, got {short(quote)}")


def _limits(p):
    """``(path, limit)`` for every limit of a profile, in report order."""
    bands = p.get("voltage_bands")
    for i, b in enumerate(bands if isinstance(bands, list) else []):
        yield f"voltage_bands[{i}]", b
    for key in _SINGLE_LIMITS:
        if key in p:
            yield key, p[key]


def _check_document(p, where):
    cites = [path for path, lim in _limits(p)
             if isinstance(lim, dict) and (lim.get("source") == "extracted" or "page" in lim)]
    if "document" not in p:
        if cites:
            raise ContractError(
                f"{where}: {cites[0]} cites a page, so the profile needs a document "
                "{sha256, filename, title} naming the text it was read from"
            )
        return
    doc = p["document"]
    if not isinstance(doc, dict):
        raise ContractError(f"{where}: document must be a mapping, got {type(doc).__name__}")
    unknown = sorted(set(doc) - set(_DOCUMENT_KEYS), key=str)
    if unknown:
        raise ContractError(f"{where}: document has unknown field(s) {short(unknown)}; allowed {list(_DOCUMENT_KEYS)}")
    if not isinstance(doc.get("sha256"), str) or not _SHA256.fullmatch(doc["sha256"]):
        raise ContractError(f"{where}: document.sha256 must be 64 lower-case hex digits, got {short(doc.get('sha256'))}")
    if not isinstance(doc.get("filename"), str) or not doc["filename"].strip():
        raise ContractError(f"{where}: document.filename must be non-empty text")
    if not isinstance(doc.get("title"), str):
        raise ContractError(f"{where}: document.title must be text")


def _check_profile(name, p):
    where = f"grid-code profile {name!r}"
    if not isinstance(p, dict):
        raise ContractError(f"{where} must be a mapping, got {type(p).__name__}")
    missing = [k for k in _REQUIRED if k not in p]
    if missing:
        raise ContractError(f"{where} is missing {missing}")
    if "process" in p and (not isinstance(p["process"], str) or p["process"] not in PROCESSES):
        raise ContractError(f"{where}: process must be one of {list(PROCESSES)}, got {short(p['process'])}")
    for key in ("q_range_demand", "rvc_limit_pct", "q_range_ibr", "rvc_limit_infrequent_pct", "thd_limit_pct",
                "harmonic_resonance_clearance_h", "pst_limit", "plt_limit",
                "unbalance_limit_pct",
                "ssti_uif_threshold", "subsync_torsional_clearance_hz",
                "voltage_deadband_pct",
                "angle_limit_deg",
                "pv_margin_min_pct", *STRENGTH_KEYS):
        if key not in p:
            continue                                   # q_range_demand and rvc_limit_pct are required
        _check_limit(key, p[key], where)
        if not is_finite_number(p[key].get("value")) or p[key]["value"] <= 0:
            raise ContractError(f"{where}: {key} value must be a positive number, got {short(p[key].get('value'))}")
    if "qv_margin_min_mvar" in p:
        _check_limit("qv_margin_min_mvar", p["qv_margin_min_mvar"], where)
        if not is_finite_number(p["qv_margin_min_mvar"].get("value")) or p["qv_margin_min_mvar"]["value"] < 0:
            raise ContractError(f"{where}: qv_margin_min_mvar value must be a number >= 0, "
                                f"got {short(p['qv_margin_min_mvar'].get('value'))}")
    if "angle_limit_deg" in p and p["angle_limit_deg"]["value"] >= ANGLE_LIMIT_MAX_DEG:
        raise ContractError(f"{where}: angle_limit_deg value must be an angle below {ANGLE_LIMIT_MAX_DEG:g} degrees, "
                            f"got {short(p['angle_limit_deg']['value'])}")
    if "rvc_limit_infrequent_pct" in p and p["rvc_limit_infrequent_pct"]["value"] < p["rvc_limit_pct"]["value"]:
        raise ContractError(
            f"{where}: rvc_limit_infrequent_pct ({p['rvc_limit_infrequent_pct']['value']:g} %) is below "
            f"rvc_limit_pct ({p['rvc_limit_pct']['value']:g} %), the frequent tier"
        )
    for key in ("pf_min_lagging", "pf_min_leading"):
        if key in p:
            _check_limit(key, p[key], where)
            v = p[key].get("value")
            if not is_finite_number(v) or not 0 < v <= 1:
                raise ContractError(f"{where}: {key} value must be a power factor in (0, 1], got {short(v)}")
    for key in ("q_capability_pq", "q_capability_unit"):
        if key in p:
            _check_q_capability(p[key], where, key)
    if "harmonic_limits_pct" in p:
        _check_harmonic_orders(p["harmonic_limits_pct"], where)
    _check_voltage_control(p, where)
    if "current_tdd_standard" in p:
        _check_limit("current_tdd_standard", p["current_tdd_standard"], where)
        if p["current_tdd_standard"].get("value") not in CURRENT_TDD_STANDARDS:
            raise ContractError(f"{where}: current_tdd_standard value must be one of {list(CURRENT_TDD_STANDARDS)}, "
                                f"got {short(p['current_tdd_standard'].get('value'))}")
    bands = p["voltage_bands"]
    if not isinstance(bands, list) or not bands:
        raise ContractError(f"{where}: voltage_bands must be a non-empty list")
    for i, b in enumerate(bands):
        _check_limit(f"voltage_bands[{i}]", b, where)
        for key in ("kv_min", "kv_max", "v_min", "v_max"):
            if not is_finite_number(b.get(key)):
                raise ContractError(f"{where}: voltage_bands[{i}].{key} must be a number")
        if not (0 < b["v_min"] < 1 < b["v_max"]):
            raise ContractError(
                f"{where}: voltage_bands[{i}] needs v_min < 1 < v_max, got v_min={b['v_min']} v_max={b['v_max']}"
            )
        if not b["kv_min"] < b["kv_max"]:
            raise ContractError(f"{where}: voltage_bands[{i}] kv_min must be below kv_max")
        if "v_max_30min" in b and not (is_finite_number(b["v_max_30min"]) and b["v_max_30min"] > b["v_max"]):
            raise ContractError(
                f"{where}: voltage_bands[{i}].v_max_30min must be a number above v_max, got {short(b['v_max_30min'])}"
            )
    if "campus_voltage" in p:
        _check_campus_voltage(p["campus_voltage"], where)
    _check_load_variation(p, where)
    if "dynamic_requirements" in p:
        _check_dynamic(p["dynamic_requirements"], where)
    _check_dynamic_envelopes(p, where)
    if "notes" in p and not isinstance(p["notes"], str):
        raise ContractError(f"{where}: notes must be text, got {type(p['notes']).__name__}")
    unknown = sorted(set(p) - PROFILE_KEYS, key=str)
    unknown += sorted(f"voltage_bands[{i}].{k}" for i, b in enumerate(bands) for k in set(b) - BAND_KEYS)
    if unknown:
        _log.warning("%s carries unknown key(s) %s; they are loaded but no check reads them", where, unknown)
    ordered = sorted(bands, key=lambda b: b["kv_min"])
    for a, b in zip(ordered, ordered[1:]):
        if b["kv_min"] < a["kv_max"]:
            raise ContractError(
                f"{where}: voltage bands overlap ({a['kv_min']}-{a['kv_max']} kV and "
                f"{b['kv_min']}-{b['kv_max']} kV)"
            )
    _check_document(p, where)


def _check_campus_voltage(cv, where):
    _check_limit("campus_voltage", cv, where)
    for key in ("v_min", "v_max"):
        if not is_finite_number(cv.get(key)):
            raise ContractError(f"{where}: campus_voltage.{key} must be a number")
    if not 0 < cv["v_min"] < cv["v_max"]:
        raise ContractError(
            f"{where}: campus_voltage needs 0 < v_min < v_max, got v_min={cv['v_min']} v_max={cv['v_max']}"
        )


def _check_q_capability(lim, where, key="q_capability_pq"):
    _check_limit(key, lim, where)
    points = lim.get("points")
    if not isinstance(points, list) or len(points) < 2:
        raise ContractError(f"{where}: {key}.points must be a list of at least two "
                            "[p_pu, q_min_pu, q_max_pu] points")
    for i, pt in enumerate(points):
        if not isinstance(pt, (list, tuple)) or len(pt) != 3 or not all(is_finite_number(x) for x in pt):
            raise ContractError(f"{where}: {key}.points[{i}] must be three finite numbers "
                                f"[p_pu, q_min_pu, q_max_pu], got {short(pt)}")
        if pt[1] > pt[2]:
            raise ContractError(f"{where}: {key}.points[{i}] has q_min_pu {pt[1]:g} above q_max_pu {pt[2]:g}")
        if i and not pt[0] > points[i - 1][0]:
            raise ContractError(f"{where}: {key}.points[{i}] p_pu {pt[0]:g} does not follow "
                                f"{points[i - 1][0]:g}; p_pu must rise strictly, each value once")


def _check_harmonic_orders(lim, where):
    _check_limit("harmonic_limits_pct", lim, where)
    orders = lim.get("orders")
    if not isinstance(orders, dict) or not orders:
        raise ContractError(f"{where}: harmonic_limits_pct.orders must be a non-empty mapping of order to %")
    for h, v in orders.items():
        # A profile read from JSON has string keys: "5" is order 5.
        order = h if isinstance(h, int) and not isinstance(h, bool) else \
            int(h) if isinstance(h, str) and h.isdecimal() and len(h) < 100 else None
        if order is None or not 2 <= order <= 50:
            raise ContractError(f"{where}: harmonic_limits_pct.orders has order {short(h)}; an order is a whole number 2..50")
        if not is_finite_number(v) or v <= 0:
            raise ContractError(f"{where}: harmonic_limits_pct.orders[{h}] must be a positive number, got {short(v)}")


def _check_voltage_control(p, where):
    """The voltage-control keys (``VOLTAGE_CONTROL_KEYS``)."""
    if "q_v_slope_pct" in p:
        _check_limit("q_v_slope_pct", p["q_v_slope_pct"], where)
        v = p["q_v_slope_pct"].get("value")
        if not (is_finite_number(v) and v > 0):
            raise ContractError(f"{where}: q_v_slope_pct value must be a finite number > 0, got {short(v)}")
    if "voltage_control_modes" in p:
        _check_limit("voltage_control_modes", p["voltage_control_modes"], where)
        modes = p["voltage_control_modes"].get("value")
        if not isinstance(modes, list) or not modes:
            raise ContractError(f"{where}: voltage_control_modes value must be a non-empty list, got {short(modes)}")
        unknown = [m for m in modes if m not in VOLTAGE_CONTROL_MODES]
        if unknown:
            raise ContractError(f"{where}: voltage_control_modes names unknown mode(s) {short(unknown)}; "
                                f"allowed {list(VOLTAGE_CONTROL_MODES)}")
        if len(set(modes)) != len(modes):
            raise ContractError(f"{where}: voltage_control_modes repeats a mode: {short(modes)}")
    if "q_band_v_range_pu" in p:
        r = p["q_band_v_range_pu"]
        _check_limit("q_band_v_range_pu", r, where)
        lo, hi = r.get("min"), r.get("max")
        if not (is_finite_number(lo) and is_finite_number(hi) and 0 < lo < hi):
            raise ContractError(f"{where}: q_band_v_range_pu needs finite 0 < min < max, got min={short(lo)} max={short(hi)}")


def q_band_at(lim: dict, p_pu: float):
    """``(q_min_pu, q_max_pu)`` of a ``q_capability_pq`` limit at ``p_pu``,
    interpolated linearly between its points; None outside their p range."""
    points = lim["points"]
    if not points[0][0] <= p_pu <= points[-1][0]:
        return None
    for (p0, lo0, hi0), (p1, lo1, hi1) in zip(points, points[1:]):
        if p0 <= p_pu <= p1:
            t = (p_pu - p0) / (p1 - p0)
            return lo0 + t * (lo1 - lo0), hi0 + t * (hi1 - hi0)
    return None                                        # pragma: no cover - the range check above covers it


def _check_dynamic(rows, where):
    if not isinstance(rows, list):
        raise ContractError(f"{where}: dynamic_requirements must be a list, got {type(rows).__name__}")
    seen = set()
    for i, r in enumerate(rows):
        at = f"dynamic_requirements[{i}]"
        if not isinstance(r, dict):
            raise ContractError(f"{where}: {at} must be a mapping")
        for key in _DYNAMIC_KEYS:
            if not isinstance(r.get(key), str) or not r[key].strip():
                raise ContractError(f"{where}: {at} has no {key}; every dynamic requirement states "
                                    f"{', '.join(_DYNAMIC_KEYS)}")
        if r["source"] not in ("code", "assumed"):
            raise ContractError(f"{where}: {at} has source {short(r['source'])}; a dynamic requirement is code or assumed")
        if r["applies_to"] not in _APPLIES_TO:
            raise ContractError(f"{where}: {at} applies_to {short(r['applies_to'])}; allowed {list(_APPLIES_TO)}")
        if "kind" in r and r["kind"] not in DYNAMIC_KINDS:
            raise ContractError(f"{where}: {at} has kind {short(r['kind'])}; allowed {list(DYNAMIC_KINDS)}")
        if "unit" in r and (not isinstance(r["unit"], str) or not r["unit"].strip()):
            raise ContractError(f"{where}: {at}.unit must be non-empty text, got {short(r['unit'])}")
        if r["id"] in seen:
            raise ContractError(f"{where}: {at} has duplicate id {short(r['id'])}")
        seen.add(r["id"])


def _in_range(v, rng) -> bool:
    low, high, low_inclusive = rng
    return (v >= low if low_inclusive else v > low) and (high is None or v <= high)


def _range_text(rng) -> str:
    low, high, low_inclusive = rng
    return f"{'[' if low_inclusive else '('}{low:g}, {'inf)' if high is None else f'{high:g}]'}"


def _check_curve(key, lim, where):
    points = lim.get("points")
    if not isinstance(points, list) or not points:
        raise ContractError(f"{where}: {key}.points must be a non-empty list of [t_s, v_pu]")
    for i, pt in enumerate(points):
        if (not isinstance(pt, (list, tuple)) or len(pt) != 2 or not all(is_finite_number(x) for x in pt)
                or pt[0] < 0 or pt[1] < 0):
            raise ContractError(f"{where}: {key}.points[{i}] must be [t_s, v_pu], both finite numbers from 0, "
                                f"got {short(pt)}")
        if i == 0 and pt[0] != 0:
            raise ContractError(f"{where}: {key}.points must start at t = 0 s (fault inception), got {short(pt[0])}")
        if i and pt[0] < points[i - 1][0]:
            raise ContractError(f"{where}: {key}.points[{i}] is at {short(pt[0])} s, before the point ahead of it "
                                f"({short(points[i - 1][0])} s); times never decrease")


def _check_dynamic_envelopes(p, where):
    for key, fields in DYNAMIC_ENVELOPES.items():
        if key not in p:
            continue
        lim = p[key]
        _check_limit(key, lim, where)
        if key.endswith("_curve"):
            _check_curve(key, lim, where)
        optional = _DYNAMIC_ENVELOPE_OPTIONAL.get(key, {})
        for field, rng in {**fields, **optional}.items():
            if field not in lim:
                if field in optional:
                    continue
                raise ContractError(f"{where}: {key} has no {field}; it states {sorted(fields)}")
            v = lim[field]
            if not is_finite_number(v) or not _in_range(v, rng):
                raise ContractError(f"{where}: {key}.{field} must be a finite number in {_range_text(rng)}, "
                                    f"got {short(v)}")


def reported_requirements(profile: dict) -> list:
    """What the profile requires that a steady-state study cannot show, one
    row each with status ``reported`` (never ``pass``): its
    ``dynamic_requirements`` ("needs an RMS study"), then every band's
    time-limited ``v_max_30min`` ("dynamic study needed"), then the
    ``voltage_deadband_pct`` (applies to each unit). No verdict counts
    them, and nothing here reads the value, so no value can pass or fail."""
    out = [{**r, "status": "reported",
            "detail": f"{r['requirement']}: {r['value']}{' ' + r['unit'] if r.get('unit') else ''} (needs an RMS study)"}
           for r in profile.get("dynamic_requirements") or []]
    for b in profile.get("voltage_bands") or []:
        if "v_max_30min" in b:
            value = f"up to {b['v_max_30min']:.2f} pu for 30 min at {b['kv_min']:g}-{b['kv_max']:g} kV"
            out.append({"id": "v_max_30min", "requirement": "Operate above the continuous band for a limited time",
                        "value": value, "clause": b["clause"], "source": b["source"], "applies_to": "facility",
                        "status": "reported",
                        "detail": f"time-limited voltage {value}: reported, not enforced (dynamic study needed)"})
    db = profile.get("voltage_deadband_pct")
    if db:
        value = f"±{db['value']:g} % of nominal voltage"
        out.append({"id": "voltage_deadband_pct", "requirement": "Voltage-control deadband",
                    "value": value, "clause": db["clause"], "source": db["source"], "applies_to": "unit",
                    "status": "reported",
                    "detail": f"voltage-control deadband {value}: reported, not enforced "
                              "(with q_v_slope_pct, the voltage-control step applies it at the PoC)"})
    return out


#: What a profile without a load-variation key gets: generic engineering, tagged ``assumed``, so a report can
#: say the number is a placeholder (SAGC-1: no sourced client or network figure).
LOAD_VARIATION_DEFAULTS = {
    "load_ramp_mw_per_min": {"value": 30.0},
    "load_variation_limit": {"value": 10.0, "window_s": 5.0},
    "lcl_ride_through_band": {"v_min": 0.8, "v_max": 1.1, "duration_s": 1.0},
    "stage1_ds_over_ssc_pct": {"value": 0.4, "r_max_per_min": 10.0},
    "ride_through_transfer_counts": {"value": False},
}
_DEFAULT_CLAUSE = "default: generic engineering placeholder, no grid code supplied"


def _positive(lim, field, name, where):
    v = lim.get(field)
    if not is_finite_number(v) or v <= 0:
        raise ContractError(f"{where}: {name}.{field} must be a positive number, got {short(v)}")


def _check_load_variation(p, where):
    for key in ("load_ramp_mw_per_min", "stage1_ds_over_ssc_pct"):
        if key in p:
            _check_limit(key, p[key], where)
            _positive(p[key], "value", key, where)
    if "stage1_ds_over_ssc_pct" in p:
        _positive(p["stage1_ds_over_ssc_pct"], "r_max_per_min", "stage1_ds_over_ssc_pct", where)
    if "load_variation_limit" in p:
        lim = p["load_variation_limit"]
        _check_limit("load_variation_limit", lim, where)
        _positive(lim, "value", "load_variation_limit", where)
        _positive(lim, "window_s", "load_variation_limit", where)
    if "lcl_ride_through_band" in p:
        lim = p["lcl_ride_through_band"]
        _check_limit("lcl_ride_through_band", lim, where)
        for f in ("v_min", "v_max"):
            _positive(lim, f, "lcl_ride_through_band", where)
        if not lim["v_min"] < 1 < lim["v_max"]:
            raise ContractError(f"{where}: lcl_ride_through_band needs v_min < 1 < v_max, "
                                f"got v_min={lim['v_min']} v_max={lim['v_max']}")
        _positive(lim, "duration_s", "lcl_ride_through_band", where)
    if "ride_through_transfer_counts" in p:
        lim = p["ride_through_transfer_counts"]
        _check_limit("ride_through_transfer_counts", lim, where)
        if not isinstance(lim.get("value"), bool):
            raise ContractError(f"{where}: ride_through_transfer_counts value must be true or false, "
                                f"got {short(lim.get('value'))}")


def load_variation_limits(profile: dict) -> dict:
    """The five load-variation limits of a profile; a missing one is the
    ``LOAD_VARIATION_DEFAULTS`` entry, tagged ``assumed`` and ``defaulted``."""
    out = {}
    for key, default in LOAD_VARIATION_DEFAULTS.items():
        if key in profile:
            out[key] = {**profile[key], "defaulted": False}
        else:
            out[key] = {**default, "clause": _DEFAULT_CLAUSE, "source": "assumed", "defaulted": True}
    return out


def ride_through_transfer_warning(profile: dict):
    """The intent D (no UPS) warning, or ``None`` when the profile accepts
    transfer to BESS as ride-through (owner decision AS-NOUPS-1)."""
    lim = load_variation_limits(profile)["ride_through_transfer_counts"]
    if lim["value"]:
        return None
    basis = "the profile does not set it (default: no)" if lim["defaulted"] else lim["clause"]
    return ("This grid code may not count transfer to BESS or a genset as ride-through, so a design without a "
            f"UPS may not comply: {basis}.")


def validate_profile(name: str, profile: dict) -> dict:
    """The checks a profile passes at load, on a mapping from anywhere (a
    draft, an edit). Returns a validated copy with ``name`` set; the argument
    is left as it was. Raises ``ContractError`` naming the field."""
    p = copy.deepcopy(profile)
    if isinstance(p, dict):
        p.pop("name", None)
    _check_profile(name, p)
    p["name"] = name
    return p


def _shipped(path=None) -> dict:
    data = read_yaml(path or _DEFAULT)
    profiles = data.get("profiles") if isinstance(data, dict) else None
    if not isinstance(profiles, dict):
        raise ContractError("the grid-code file has no 'profiles' mapping")
    return profiles


def _project_files(extra_dirs, shipped) -> dict:
    """``{profile id: file}`` across the project directories, refusing a name
    that shadows a shipped profile or that two directories both define."""
    found = {}
    for d in extra_dirs:
        d = Path(d)
        if not d.is_dir():
            continue
        for f in sorted(d.glob("*.yaml")):
            name = f.stem
            if not f.is_file() or not PROFILE_ID.fullmatch(name):
                continue
            if name in shipped:
                raise ContractError(
                    f"project grid-code profile {name!r} ({f}) takes the name of a shipped profile; "
                    "rename it, since a shipped profile cannot be replaced"
                )
            if name in found:
                raise ContractError(f"grid-code profile {name!r} is defined more than once ({found[name]} and {f})")
            found[name] = f
    return found


def _read_project(name, f) -> dict:
    try:
        p = read_yaml(f)
    except yaml.YAMLError as exc:
        raise ContractError(f"project grid-code profile {name!r} ({f}) is not valid YAML: {clip(exc)}") from exc
    if not isinstance(p, dict):
        raise ContractError(f"project grid-code profile {name!r} ({f}) must be a mapping of the profile's fields")
    return p


def load_grid_code(name: str, path=None, raw: bool = False, extra_dirs=()) -> dict:
    """One profile, validated: a shipped one from ``path`` (the shipped file
    by default), or a project one from ``extra_dirs``. ``raw`` returns an
    independent copy of the mapping exactly as written, which tests use to
    build broken variants."""
    profiles = _shipped(path)
    project = _project_files(extra_dirs, profiles)
    if name in profiles:
        profile = copy.deepcopy(profiles[name])
    elif isinstance(name, str) and PROFILE_ID.fullmatch(name) and name in project:
        profile = _read_project(name, project[name])
    else:
        raise ContractError(
            f"unknown grid-code profile {name!r}; known {sorted({*profiles, *project})}"
        )
    if raw:
        return profile
    return validate_profile(name, profile)


def band_for(profile: dict, kv: float) -> dict:
    """The steady-state voltage band for a bus of nominal voltage ``kv``."""
    for b in profile["voltage_bands"]:
        upper_ok = kv <= b["kv_max"] if b.get("kv_max_inclusive") else kv < b["kv_max"]
        if b["kv_min"] <= kv and upper_ok:
            return b
    raise ContractError(
        f"grid-code profile {profile.get('name', '?')!r} sets no voltage band for {kv:g} kV"
    )


def uncovered_kv_ranges(profile: dict) -> list:
    """The nominal voltages from 0 kV up to the profile's highest band that no
    band covers, as ``[(kv_from, kv_to, from_inclusive), ...]`` in ascending
    order. A range is ``[kv_from, kv_to)`` when ``from_inclusive`` and
    ``(kv_from, kv_to)`` when not. It never extends past the highest
    ``kv_max``, so a profile is not asked for bands above its top one.

    This follows ``band_for``'s rules: ``kv_min`` is inclusive and ``kv_max``
    exclusive unless ``kv_max_inclusive``. A gap always ends where a band
    starts, and that band covers its own ``kv_min``, so the end is exclusive.
    It reads the bands as they are and does not validate them; a profile with
    no bands has no top and so no ranges. The campus study looks a band up for
    every bus inside the campus, so a gap there fails the run; the backend
    checks this where a profile is published, since a partial profile is
    legitimate for the engine's own tests.
    """
    bands = profile.get("voltage_bands") or []
    reach, reach_covered = 0.0, False      # voltages below `reach` are covered; `reach` itself iff reach_covered
    gaps = []
    for b in sorted(bands, key=lambda b: b["kv_min"]):
        if b["kv_min"] > reach:
            gaps.append((float(reach), float(b["kv_min"]), not reach_covered))
        top, top_covered = b["kv_max"], bool(b.get("kv_max_inclusive"))
        if top > reach or (top == reach and top_covered):
            reach, reach_covered = top, top_covered
    return gaps


def list_grid_codes(path=None, extra_dirs=()) -> dict:
    """``{profile name: title}`` of every shipped profile, then every project
    profile in ``extra_dirs``. This is what a study chooses from."""
    profiles = _shipped(path)
    out = {name: str(p.get("title", name)) for name, p in profiles.items()}
    for name, f in _project_files(extra_dirs, profiles).items():
        out[name] = str(_read_project(name, f).get("title", name))
    return out


def unconfirmed(profile: dict) -> list:
    """The paths (``voltage_bands[0]``, ``q_range_demand``, ...) of every limit
    still tagged ``extracted``: read from a document, not yet confirmed."""
    return [path for path, lim in _limits(profile) if isinstance(lim, dict) and lim.get("source") == "extracted"]


def confirm_limit(profile: dict, limit_path: str) -> dict:
    """A copy of ``profile`` with the extracted limit at ``limit_path`` tagged
    ``code``: a person has checked it against the quoted page. The page and
    the quote stay. Only an extracted limit can be confirmed."""
    p = copy.deepcopy(profile)
    where = f"grid-code profile {p.get('name', '?')!r}"
    m = _BAND_PATH.fullmatch(limit_path) if isinstance(limit_path, str) else None
    if m:
        bands = p.get("voltage_bands") or []
        i = int(m.group(1))
        if i >= len(bands):
            raise ContractError(f"{where} has no limit {limit_path!r}; it has {len(bands)} voltage band(s)")
        lim = bands[i]
    elif limit_path in _SINGLE_LIMITS:
        if limit_path not in p:
            raise ContractError(f"{where} has no limit {limit_path!r}")
        lim = p[limit_path]
    else:
        raise ContractError(
            f"{where}: {limit_path!r} is not a limit; a limit is voltage_bands[i], "
            f"{', '.join(_SINGLE_LIMITS)}"
        )
    if lim.get("source") != "extracted":
        raise ContractError(
            f"{where}: {limit_path} is {lim.get('source')!r}, not extracted; only an extracted limit is confirmed"
        )
    lim["source"] = "code"
    return p
