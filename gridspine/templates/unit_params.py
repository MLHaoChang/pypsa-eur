"""Dynamic parameter templates — the assumptions ledger's mechanism.

Every value carries a provenance tag, ``measured | datasheet | assumed``, and
in the v2 form the tag is PER FIELD. The classic IEEE 39-bus dynamic set
(Athay et al. 1979 / Pai 1989) is a two-axis dataset: it gives H, Xd, Xq,
X'd, X'q, Xl, T'do and T'qo. It gives NO subtransient reactances or time
constants and NO saturation coefficients — yet a GENROU record needs them.
Those are assumed. A single unit-level tag would launder ``assumed`` into
``datasheet`` across a record, which is exactly what the report appendix
exists to make impossible, so a v2 unit with a unit-level ``source`` is
rejected outright.

Two views of one file:

``load_unit_templates(path)`` -> ``UnitTemplates``
    ``units``: index ``unit_id``; columns ``model``, ``mbase_mva``,
    ``include_in_inertia``. ``params``: long form, one row per
    ``(unit_id, param)`` with ``value`` and ``source``. Every unit, every
    field, every tag. This is what the .dyr writer and the ledger README read.

``load_unit_params(path)`` -> DataFrame
    The increment-2 H-parameter frame, unchanged in shape: index ``unit_id``
    over the SYNCHRONOUS units only; ``h_s``, ``mbase_mva``,
    ``include_in_inertia`` and ``source`` — where ``source`` is the
    provenance of ``h_s`` — plus the model class and the wide numeric
    columns. Inverters are absent on purpose: an inverter has no H, and
    ``ranking.metrics`` fills an absent unit with zero inertia, which is the
    correct physics rather than a fallback. This is what ``ranking/`` and the
    driver's "unit H params" ledger line read.

Model classes and their required parameters are in ``MODEL_PARAMS``. A unit
missing a field its class requires RAISES — a reactance defaulted to zero
would import into PSS/E cleanly and produce a plausible, wrong swing curve.
A field the class does not know is also rejected: a typo'd name would
otherwise be silently dropped while the required one was reported missing.

The v1 flat form ``{h_s, mbase_mva, source, include_in_inertia}`` stays legal
and loads as model ``legacy``. A flat unit carries exactly one parameter, so
its one tag is already per field.

yaml/pandas only — no engine import, and never the unsafe full ``yaml.load``.
"""
import dataclasses
import math
from pathlib import Path

import pandas as pd
import json

from gridspine.schema.contracts import ContractError
from gridspine.templates.yaml_read import read_yaml

_DEFAULT = Path(__file__).parent / "data" / "case39_units.yaml"
SOURCES = frozenset({"measured", "datasheet", "assumed"})

# PSS/E record field sets. GENSAL is the salient-pole machine: no q-axis
# transient (no X'q, no T'qo). Inverters carry the two short-circuit
# parameters IEC 60909 needs for a converter-interfaced source — the
# max-current ratio Ik''/In and the R/X ratio — named to map onto pandapower's
# sgen ``k`` and ``rx`` columns (task 6 consumes them).
MODEL_PARAMS = {
    "GENROU": (
        "h_s", "d", "xd", "xq", "xd_p", "xq_p", "xd_pp", "xl",
        "t_do_p", "t_qo_p", "t_do_pp", "t_qo_pp", "s1", "s12",
    ),
    "GENSAL": (
        "h_s", "d", "xd", "xq", "xd_p", "xd_pp", "xl",
        "t_do_p", "t_do_pp", "t_qo_pp", "s1", "s12",
    ),
    "inverter": ("k_sc", "rx_sc"),
    "legacy": ("h_s",),
}
SYNCHRONOUS_MODELS = frozenset({"GENROU", "GENSAL", "legacy"})

#: An inverter's dynamic record pair: the WECC second-generation generic
#: models as PSS/E names them, ``REGCA1`` (converter/grid interface) and
#: ``REECA1`` (electrical controls). ICONs then CONs, each in the PSS/E model
#: library's order — the .dyr writer emits these tuples as they stand, so the
#: ORDER here is the record layout. The prefix keeps REECA1's ``Tp`` apart from
#: a later plant controller's. REECA1's first ICON, BUSR (the regulated bus),
#: is absent on purpose: it is a RAW bus number, which only the RAW writer
#: authors, and the .dyr writer writes it as 0 (the unit's own terminal).
REGCA1_ICONS = ("regc_lvplsw",)
REGCA1_CONS = (
    "regc_tg", "regc_rrpwr", "regc_brkpt", "regc_zerox", "regc_lvpl1",
    "regc_volim", "regc_lvpnt1", "regc_lvpnt0", "regc_iolim", "regc_tfltr",
    "regc_khv", "regc_iqrmax", "regc_iqrmin", "regc_accel",
)
REECA1_ICONS = ("reec_pfflag", "reec_vflag", "reec_qflag", "reec_pflag", "reec_pqflag")
REECA1_CONS = (
    "reec_vdip", "reec_vup", "reec_trv", "reec_dbd1", "reec_dbd2", "reec_kqv",
    "reec_iqh1", "reec_iql1", "reec_vref0", "reec_iqfrz", "reec_thld",
    "reec_thld2", "reec_tp", "reec_qmax", "reec_qmin", "reec_vmax", "reec_vmin",
    "reec_kqp", "reec_kqi", "reec_kvp", "reec_kvi", "reec_vbias", "reec_tiq",
    "reec_dpmax", "reec_dpmin", "reec_pmax", "reec_pmin", "reec_imax",
    "reec_tpord",
    "reec_vq1", "reec_iq1", "reec_vq2", "reec_iq2",
    "reec_vq3", "reec_iq3", "reec_vq4", "reec_iq4",
    "reec_vp1", "reec_ip1", "reec_vp2", "reec_ip2",
    "reec_vp3", "reec_ip3", "reec_vp4", "reec_ip4",
)
IBR_PARAMS = REGCA1_ICONS + REGCA1_CONS + REECA1_ICONS + REECA1_CONS
IBR_FLAGS = frozenset(REGCA1_ICONS + REECA1_ICONS)

#: REECC1, the battery electrical control (PSS/E 35 library; REECCU1 is a
#: user model before it): REECA1's fields without PFLAG, Iqfrz, Thld, Thld2 and
#: Vref1 (``reec_vbias``), then the state-of-charge block. Shared fields keep
#: REECA1's names, so ``_check_ibr``'s ranges apply to both. A unit carries
#: REGCA1 + REECA1 or REGCA1 + REECC1; any ``REECC1_ONLY`` field selects REECC1.
REECC1_ICONS = ("reec_pfflag", "reec_vflag", "reec_qflag", "reec_pqflag")
REECC1_ONLY = ("reec_t", "reec_socini", "reec_socmax", "reec_socmin")
REECC1_CONS = tuple(
    c for c in REECA1_CONS if c not in ("reec_iqfrz", "reec_thld", "reec_thld2", "reec_vbias")
) + REECC1_ONLY
REECC1_PARAMS = REGCA1_ICONS + REGCA1_CONS + REECC1_ICONS + REECC1_CONS

#: The rest of the WECC second-generation set (GC-04 PR3), as optional groups
#: on an inverter on top of REGCA1 + REECA1. ICONs then CONs, each in the PSS/E
#: library order (the counts and their sources are ``dyr_writer.MODEL_PIN``).
#: REPCA1, the plant controller: its first four ICONs (BUSR, BUS1, BUS2, CKT)
#: are RAW identities, so the .dyr writer authors them from the PoC branch.
REPCA1_ICONS = ("repc_vcflag", "repc_refflag", "repc_fflag")
REPCA1_CONS = (
    "repc_tfltr", "repc_kp", "repc_ki", "repc_tft", "repc_tfv", "repc_vfrz",
    "repc_rc", "repc_xc", "repc_kc", "repc_emax", "repc_emin", "repc_dbd1",
    "repc_dbd2", "repc_qmax", "repc_qmin", "repc_kpg", "repc_kig", "repc_tp",
    "repc_fdbd1", "repc_fdbd2", "repc_femax", "repc_femin", "repc_pmax",
    "repc_pmin", "repc_tg", "repc_ddn", "repc_dup",
)
#: The type 3 wind set: drive train, aero, pitch, torque control.
WTDTA1_CONS = ("wtdt_h", "wtdt_damp", "wtdt_htfrac", "wtdt_freq1", "wtdt_dshaft")
WTARA1_CONS = ("wtar_ka", "wtar_theta0")
WTPTA1_CONS = (
    "wtpt_kiw", "wtpt_kpw", "wtpt_kic", "wtpt_kpc", "wtpt_kcc", "wtpt_tp",
    "wtpt_thetamax", "wtpt_thetamin", "wtpt_rthetamax", "wtpt_rthetamin",
)
WTTQA1_ICONS = ("wttq_tflag",)
WTTQA1_CONS = (
    "wttq_kpp", "wttq_kip", "wttq_tp", "wttq_twref", "wttq_temax", "wttq_temin",
    "wttq_p1", "wttq_spd1", "wttq_p2", "wttq_spd2", "wttq_p3", "wttq_spd3",
    "wttq_p4", "wttq_spd4", "wttq_trate",
)
#: Optional groups, each all-or-nothing, each needing the REGCA1/REECA1 group:
#: name -> fields. ``wt3`` is the whole type 3 set (a torque controller without
#: its drive train or pitch is no machine).
WECC_GROUPS = {
    "repca1": REPCA1_ICONS + REPCA1_CONS,
    "wt3": WTDTA1_CONS + WTARA1_CONS + WTPTA1_CONS + WTTQA1_ICONS + WTTQA1_CONS,
}
WECC_GROUP_PARAMS = tuple(p for fields in WECC_GROUPS.values() for p in fields)
WECC_FLAGS = frozenset(REPCA1_ICONS + WTTQA1_ICONS)

#: Parameters a model MAY carry beyond its dynamic record: the IEC 60909 data
#: for synchronous machines (R/X ratio, rated power factor). Optional here so
#: the .dyr layout and its fixtures are untouched; ``static/shortcircuit`` asserts
#: their presence itself, element by element, before it solves. An inverter's
#: IBR group is optional too, but ALL-OR-NOTHING (``_check_ibr``).
MODEL_OPTIONAL_PARAMS = {
    "GENROU": ("rx_sc", "cos_phi"),
    "GENSAL": ("rx_sc", "cos_phi"),
    "inverter": IBR_PARAMS + REECC1_ONLY + WECC_GROUP_PARAMS,
    "legacy": (),
}
_V2_MODELS = frozenset(MODEL_PARAMS) - {"legacy"}

_STRICTLY_POSITIVE = frozenset({
    "xd", "xq", "xd_p", "xq_p", "xd_pp", "xl",
    "t_do_p", "t_qo_p", "t_do_pp", "t_qo_pp", "k_sc",
})
_NON_NEGATIVE = frozenset({"d", "s1", "s12", "rx_sc"})
_UNIT_INTERVAL = frozenset({"cos_phi"})  # 0 < value <= 1

_V1_REQUIRED = ("h_s", "mbase_mva", "source", "include_in_inertia")
_V2_KEYS = frozenset({"model", "mbase_mva", "include_in_inertia", "params"})


@dataclasses.dataclass
class UnitTemplates:
    units: pd.DataFrame    # index unit_id; model, mbase_mva, include_in_inertia
    params: pd.DataFrame   # unit_id, param, value, source


def _is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _parse_v1(uid, raw):
    missing = [k for k in _V1_REQUIRED if k not in raw or raw[k] is None]
    if missing:
        raise ContractError(f"unit params missing/null columns: {missing} (unit {uid})")
    if raw["source"] not in SOURCES:
        raise ContractError(
            f"unknown source tags {[raw['source']]}; allowed {sorted(SOURCES)} (unit {uid})"
        )
    if not _is_number(raw["h_s"]):
        raise ContractError(f"unit {uid}: h_s must be a finite number, got {raw['h_s']!r}")
    return "legacy", {"h_s": (float(raw["h_s"]), raw["source"])}


def _parse_v2(uid, raw):
    model = raw.get("model")
    if model not in _V2_MODELS:
        raise ContractError(
            f"unit {uid}: unknown model {model!r}; allowed {sorted(_V2_MODELS)}"
        )
    if "source" in raw:
        raise ContractError(
            f"unit {uid}: 'source' at unit level is not allowed; provenance is "
            "tagged per field in 'params'"
        )
    stray = sorted(set(raw) - _V2_KEYS)
    if stray:
        raise ContractError(
            f"unit {uid}: fields outside 'params' carry no provenance tag: {stray}"
        )
    params = raw.get("params")
    if not isinstance(params, dict) or not params:
        raise ContractError(f"unit {uid}: 'params' must be a non-empty mapping")
    required = MODEL_PARAMS[model]
    missing = [p for p in required if p not in params]
    if missing:
        raise ContractError(f"unit {uid} ({model}) missing required params: {missing}")
    allowed = set(required) | set(MODEL_OPTIONAL_PARAMS[model])
    unknown = sorted(set(params) - allowed)
    if unknown:
        raise ContractError(f"unit {uid} ({model}) has params not in the model: {unknown}")
    parsed = {}
    for name, spec in params.items():
        if not isinstance(spec, dict) or set(spec) != {"value", "source"}:
            raise ContractError(
                f"unit {uid}: param {name} must be {{value, source}}, got {spec!r}"
            )
        if spec["source"] not in SOURCES:
            raise ContractError(
                f"unit {uid}: param {name} has unknown source {spec['source']!r}; "
                f"allowed {sorted(SOURCES)}"
            )
        if not _is_number(spec["value"]):
            raise ContractError(
                f"unit {uid}: param {name} must be a finite number, got {spec['value']!r}"
            )
        parsed[name] = (float(spec["value"]), spec["source"])
    return model, parsed


def _check_physics(uid, model, values, include_in_inertia, mbase):
    for name, v in values.items():
        if name in _STRICTLY_POSITIVE and v <= 0:
            raise ContractError(f"unit {uid}: {name} must be > 0, got {v}")
        if name in _NON_NEGATIVE and v < 0:
            raise ContractError(f"unit {uid}: {name} must be >= 0, got {v}")
        if name in _UNIT_INTERVAL and not (0 < v <= 1):
            raise ContractError(f"unit {uid}: {name} must lie in (0, 1], got {v}")
    if not _is_number(mbase):
        raise ContractError(f"unit {uid}: mbase_mva must be a finite number, got {mbase!r}")
    if model == "inverter":
        if include_in_inertia:
            raise ContractError(
                f"unit {uid}: an inverter cannot have include_in_inertia=True"
            )
        if mbase <= 0:
            raise ContractError(f"unit {uid}: mbase_mva must be > 0, got {mbase}")
        _check_ibr(uid, values)
        _check_wecc(uid, values)
        return
    needs_h = include_in_inertia or model in ("GENROU", "GENSAL")
    if needs_h and (values["h_s"] <= 0 or mbase <= 0):
        raise ContractError(
            f"h_s and mbase_mva must be positive for inertia-counted units (unit {uid})"
        )
    if model in ("GENROU", "GENSAL"):
        xd, xd_p, xd_pp, xl = values["xd"], values["xd_p"], values["xd_pp"], values["xl"]
        if not (xd > xd_p > xd_pp > xl > 0):
            raise ContractError(
                f"unit {uid}: reactance ordering xd > xd_p > xd_pp > xl > 0 violated: "
                f"xd={xd}, xd_p={xd_p}, xd_pp={xd_pp}, xl={xl}"
            )
        xq = values["xq"]
        if model == "GENROU":
            if not (xq > values["xq_p"] > xd_pp):
                raise ContractError(
                    f"unit {uid}: q-axis ordering xq > xq_p > xd_pp violated: "
                    f"xq={xq}, xq_p={values['xq_p']}, xd_pp={xd_pp}"
                )
        elif not (xq > xd_pp):
            raise ContractError(
                f"unit {uid}: xq must exceed xd_pp: xq={xq}, xd_pp={xd_pp}"
            )


#: (lower, upper) pairs that must be ordered, strictly unless noted. Each is a
#: typo that imports into a dynamics engine without complaint.
_IBR_ORDERED = (
    ("regc_lvpnt0", "regc_lvpnt1", True),
    ("regc_zerox", "regc_brkpt", True),
    ("reec_vdip", "reec_vup", True),
    ("reec_dbd1", "reec_dbd2", False),
    ("reec_iql1", "reec_iqh1", True),
    ("reec_qmin", "reec_qmax", True),
    ("reec_vmin", "reec_vmax", True),
    ("reec_pmin", "reec_pmax", False),
    ("reec_dpmin", "reec_dpmax", False),
)
#: Filter time constants PSS/E allows at 0 (bypass) but never below.
_IBR_NON_NEGATIVE = ("regc_tfltr", "reec_trv", "reec_tp", "reec_tiq", "reec_tpord")


def _check_ibr(uid, values):
    """An inverter's REGCA1 + REECA1 group: absent, or complete and possible.

    Absent is legal — the unit is then a static injection in the .dyr, and the
    bundle ledgers the omission. Partial is refused: the missing CONs would
    import as zero, and a converter with a zero current limit is a plausible,
    wrong machine.
    """
    group, name = IBR_PARAMS, "REGCA1/REECA1"
    if any(p in values for p in REECC1_ONLY):
        group, name = REECC1_PARAMS, "REGCA1/REECC1"
    present = [p for p in group if p in values]
    if not present:
        return
    missing = [p for p in group if p not in values]
    if missing:
        raise ContractError(
            f"unit {uid}: the {name} group is all-or-nothing; missing {missing}"
        )
    extra = sorted(p for p in IBR_PARAMS if p in values and p not in group)
    if extra:
        raise ContractError(f"unit {uid}: REECC1 has no {extra}; a unit carries REECA1 or REECC1, not both")
    if group is REECC1_PARAMS:
        _check_soc(uid, values)
    for flag in sorted(IBR_FLAGS & set(values)):
        if values[flag] not in (0.0, 1.0):
            raise ContractError(f"unit {uid}: {flag} is a switch and must be 0 or 1, got {values[flag]}")
    for name in ("regc_tg", "reec_imax"):
        if values[name] <= 0:
            raise ContractError(f"unit {uid}: {name} must be > 0, got {values[name]}")
    for name in _IBR_NON_NEGATIVE:
        if values[name] < 0:
            raise ContractError(f"unit {uid}: {name} must be >= 0, got {values[name]}")
    if not values["regc_iqrmax"] > 0:
        raise ContractError(f"unit {uid}: regc_iqrmax must be > 0, got {values['regc_iqrmax']}")
    if not values["regc_iqrmin"] < 0:
        raise ContractError(f"unit {uid}: regc_iqrmin must be < 0, got {values['regc_iqrmin']}")
    if not values["regc_iolim"] < 0:
        raise ContractError(f"unit {uid}: regc_iolim must be < 0, got {values['regc_iolim']}")
    for lo, hi, strict in _IBR_ORDERED:
        ok = values[lo] < values[hi] if strict else values[lo] <= values[hi]
        if not ok:
            raise ContractError(
                f"unit {uid}: {lo} must be {'<' if strict else '<='} {hi}: "
                f"{lo}={values[lo]}, {hi}={values[hi]}"
            )
    for axis in ("reec_vq", "reec_vp"):
        points = [values[f"{axis}{k}"] for k in range(1, 5)]
        if any(b <= a for a, b in zip(points, points[1:])):
            raise ContractError(
                f"unit {uid}: VDL voltages {axis}1..4 must strictly increase, got {points}"
            )


def _check_soc(uid, values):
    """REECC1's state-of-charge block: 0 <= SOCmin < SOCmax <= 1, the initial
    charge between them, and a positive discharge time T (PSS/E divides by it)."""
    t, ini, hi, lo = (values[p] for p in REECC1_ONLY)  # T, SOCini, SOCmax, SOCmin
    if not t > 0:
        raise ContractError(f"unit {uid}: reec_t must be > 0, got {t}")
    if not 0 <= lo < hi <= 1:
        raise ContractError(
            f"unit {uid}: need 0 <= reec_socmin < reec_socmax <= 1, got {lo}, {hi}"
        )
    if not lo <= ini <= hi:
        raise ContractError(
            f"unit {uid}: reec_socini {ini} must lie in [reec_socmin, reec_socmax] = [{lo}, {hi}]"
        )


#: (lower, upper, strict) pairs in the optional WECC groups.
_WECC_ORDERED = (
    ("repc_emin", "repc_emax", True),
    ("repc_dbd1", "repc_dbd2", False),
    ("repc_qmin", "repc_qmax", True),
    ("repc_fdbd1", "repc_fdbd2", False),
    ("repc_femin", "repc_femax", True),
    ("repc_pmin", "repc_pmax", True),
    ("wtpt_thetamin", "wtpt_thetamax", True),
    ("wtpt_rthetamin", "wtpt_rthetamax", True),
    ("wttq_temin", "wttq_temax", True),
)
#: Divided by in the model (an integrator rate, an inertia, a rating): > 0.
_WECC_POSITIVE = ("wtdt_h", "wtdt_freq1", "wttq_twref", "wttq_trate")
#: Lags PSS/E bypasses at 0, never below; droop and damping gains >= 0.
_WECC_NON_NEGATIVE = (
    "repc_tfltr", "repc_tft", "repc_tfv", "repc_tp", "repc_tg", "repc_kc",
    "repc_ddn", "repc_dup", "wtdt_damp", "wtdt_dshaft", "wtpt_tp", "wttq_tp",
)


def _check_wecc(uid, values):
    """The optional REPCA1 and type 3 wind groups: each absent, or complete,
    on top of a REGCA1/REECA1 group, in range, and consistent as a flag set.

    Flag rules (GK P4): REPCA1 drives REECA1's Qext, so a plant-controlled
    unit has REECA1 PFFLAG = 0 (a power-factor reference would ignore the
    plant controller); a type 3 torque controller (WTTQA1) feeds REECA1 a
    speed-dependent power order, which REECA1 uses only with PFLAG = 1.
    """
    for group, fields in WECC_GROUPS.items():
        present = [p for p in fields if p in values]
        if not present:
            continue
        missing = [p for p in fields if p not in values]
        if missing:
            raise ContractError(f"unit {uid}: the {group} group is all-or-nothing; missing {missing}")
        if "regc_tg" not in values:
            raise ContractError(f"unit {uid}: the {group} group needs the REGCA1/REECA1 group")
    for flag in sorted(WECC_FLAGS & set(values)):
        if values[flag] not in (0.0, 1.0):
            raise ContractError(f"unit {uid}: {flag} is a switch and must be 0 or 1, got {values[flag]}")
    for name in _WECC_POSITIVE:
        if name in values and values[name] <= 0:
            raise ContractError(f"unit {uid}: {name} must be > 0, got {values[name]}")
    for name in _WECC_NON_NEGATIVE:
        if name in values and values[name] < 0:
            raise ContractError(f"unit {uid}: {name} must be >= 0, got {values[name]}")
    if "wtdt_htfrac" in values and not 0 < values["wtdt_htfrac"] < 1:
        raise ContractError(
            f"unit {uid}: wtdt_htfrac splits H between turbine and generator and "
            f"must lie in (0, 1), got {values['wtdt_htfrac']}"
        )
    for lo, hi, strict in _WECC_ORDERED:
        if lo not in values:
            continue
        ok = values[lo] < values[hi] if strict else values[lo] <= values[hi]
        if not ok:
            raise ContractError(
                f"unit {uid}: {lo} must be {'<' if strict else '<='} {hi}: "
                f"{lo}={values[lo]}, {hi}={values[hi]}"
            )
    if "wttq_p1" in values:
        for axis in ("wttq_p", "wttq_spd"):
            points = [values[f"{axis}{k}"] for k in range(1, 5)]
            if any(b <= a for a, b in zip(points, points[1:])):
                raise ContractError(
                    f"unit {uid}: WTTQA1 breakpoints {axis}1..4 must strictly increase, got {points}"
                )
    if "repc_kp" in values and values["reec_pfflag"] != 0.0:
        raise ContractError(
            f"unit {uid}: REPCA1 drives REECA1's Qext, so reec_pfflag must be 0 "
            "under plant control (a power-factor reference ignores the plant controller)"
        )
    if "wttq_kpp" in values and values.get("reec_pflag") != 1.0:
        raise ContractError(
            f"unit {uid}: a type 3 set (WTTQA1) needs reec_pflag = 1 (power order "
            "follows rotor speed)"
        )


def _overlay_for(overlay) -> dict:
    """Normalise an overlay to `{unit_id: {param: {"value", "source"}}}`.

    An overlay is how a STUDY carries an edit without rewriting the shipped
    template library: `templates/data/*.yaml` is the reference set and stays
    read-only, so two projects can disagree about a machine's inertia and both
    keep their provenance. `None` means no overlay; a path that does not exist
    is an ERROR, not an empty one.
    """
    if overlay is None:
        return {}
    if isinstance(overlay, (str, Path)):
        path = Path(overlay)
        if not path.is_file():
            # NOT an empty overlay. A mistyped or moved path would otherwise
            # drop every edit silently and the ledger would report the shipped
            # provenance as if nobody had changed anything — the one failure
            # mode an assumptions ledger must not have. Callers that mean "no
            # overlay" pass None.
            raise ContractError(f"overlay file not found: {path}")
        overlay = json.loads(path.read_text())
    if not isinstance(overlay, dict):
        raise ContractError(f"overlay must be a mapping, got {type(overlay).__name__}")
    return overlay


def _apply_overlay(uid, parsed, entries):
    """Overwrite parsed (value, source) pairs for one unit. Edits only.

    A parameter the template does not already declare is refused rather than
    added: the model's parameter set is a physics contract (`MODEL_PARAMS`),
    and an overlay is for correcting a number, not for inventing a field the
    `.dyr` writer would not know where to put.
    """
    for name, spec in entries.items():
        if name not in parsed:
            raise ContractError(
                f"overlay for unit {uid} names parameter {name!r}, which the template "
                f"does not declare; allowed {sorted(parsed)}"
            )
        if not isinstance(spec, dict) or "value" not in spec or "source" not in spec:
            raise ContractError(
                f"overlay entry {uid}.{name} must be a mapping with 'value' and 'source'"
            )
        if spec["source"] not in SOURCES:
            raise ContractError(
                f"overlay entry {uid}.{name} has unknown source {spec['source']!r}; "
                f"allowed {sorted(SOURCES)}"
            )
        try:
            value = float(spec["value"])
        except (TypeError, ValueError) as exc:
            raise ContractError(
                f"overlay entry {uid}.{name} value must be a number, got {spec['value']!r}"
            ) from exc
        if not math.isfinite(value):
            raise ContractError(
                f"overlay entry {uid}.{name} value must be a finite number, got {spec['value']!r}"
            )
        parsed[name] = (value, spec["source"])
    return parsed


def load_unit_templates(path=None, overlay=None) -> UnitTemplates:
    """The template library, optionally with a study's own edits applied.

    `overlay` is a mapping or the path to one (see `_overlay_for`). Overlaid
    values go through the SAME physics checks as the file's own, so an edit
    that makes a machine impossible fails at load, not in the `.dyr`.
    """
    overlay = _overlay_for(overlay)
    raw = read_yaml(path or _DEFAULT)
    units = raw.get("units") if isinstance(raw, dict) else None
    if not isinstance(units, dict) or not units:
        raise ContractError("unit params YAML has no 'units' mapping")

    unit_rows, param_rows = [], []
    for uid, spec in units.items():
        if not isinstance(spec, dict):
            raise ContractError(f"unit {uid}: expected a mapping, got {type(spec).__name__}")
        if "model" in spec or "params" in spec:
            model, parsed = _parse_v2(uid, spec)
        else:
            model, parsed = _parse_v1(uid, spec)
        if uid in overlay:
            parsed = _apply_overlay(uid, parsed, overlay[uid])
        if "include_in_inertia" not in spec or not isinstance(spec["include_in_inertia"], bool):
            raise ContractError(f"unit {uid}: include_in_inertia must be a bool")
        include = spec["include_in_inertia"]
        mbase = spec.get("mbase_mva")
        _check_physics(uid, model, {k: v for k, (v, _s) in parsed.items()}, include, mbase)
        unit_rows.append({
            "unit_id": uid, "model": model,
            "mbase_mva": float(mbase), "include_in_inertia": include,
        })
        for name, (value, source) in parsed.items():
            param_rows.append({"unit_id": uid, "param": name, "value": value, "source": source})

    units_df = pd.DataFrame(unit_rows).set_index("unit_id")
    if units_df.index.duplicated().any():
        raise ContractError(
            f"duplicate unit ids: {sorted(units_df.index[units_df.index.duplicated()])}"
        )
    params_df = pd.DataFrame(param_rows, columns=["unit_id", "param", "value", "source"])
    return UnitTemplates(units=units_df, params=params_df)


def load_unit_params(path=None) -> pd.DataFrame:
    """The synchronous-fleet H view — see the module docstring for why inverters are absent."""
    t = load_unit_templates(path)
    sync = t.units[t.units["model"].isin(SYNCHRONOUS_MODELS)]
    wide = (
        t.params[t.params["unit_id"].isin(sync.index)]
        .pivot(index="unit_id", columns="param", values="value")
    )
    h_source = (
        t.params[t.params["param"] == "h_s"].set_index("unit_id")["source"]
    )
    df = sync.join(wide, how="left")
    df["source"] = df.index.map(h_source)
    df.index.name = "unit_id"
    front = ["h_s", "mbase_mva", "source", "include_in_inertia", "model"]
    rest = [c for c in df.columns if c not in front]
    return df[front + rest]


def ibr_params(templates: UnitTemplates) -> pd.DataFrame:
    """The inverters that carry a REGCA1 + REECA1 group, wide: index
    ``unit_id``, columns ``mbase_mva`` then ``IBR_PARAMS``. The loader has
    already made every group complete, so a unit is here with all of it or
    not at all. This is what the .dyr writer reads for converter records."""
    inv = templates.units.index[templates.units["model"] == "inverter"]
    reecc1 = templates.params.loc[templates.params["param"].isin(REECC1_ONLY), "unit_id"]
    rows = templates.params[
        templates.params["unit_id"].isin(inv)
        & ~templates.params["unit_id"].isin(reecc1)
        & templates.params["param"].isin(IBR_PARAMS)
    ]
    wide = rows.pivot(index="unit_id", columns="param", values="value")
    wide = wide.reindex(columns=list(IBR_PARAMS))
    wide.insert(0, "mbase_mva", templates.units.loc[wide.index, "mbase_mva"])
    wide.index.name = "unit_id"
    return wide


def wecc_params(templates: UnitTemplates) -> pd.DataFrame:
    """Every inverter with a converter group (REGCA1 + REECA1 or REGCA1 +
    REECC1), wide: index ``unit_id``, columns ``mbase_mva``, ``IBR_PARAMS``,
    ``REECC1_ONLY`` and ``WECC_GROUP_PARAMS``, NaN where a unit does not carry
    a field. ``ibr_params`` is unchanged, so a caller that passes it to the
    .dyr writer gets the REGCA1 + REECA1 output it always had."""
    inv = templates.units.index[templates.units["model"] == "inverter"]
    cols = list(IBR_PARAMS + REECC1_ONLY + WECC_GROUP_PARAMS)
    rows = templates.params[
        templates.params["unit_id"].isin(inv) & templates.params["param"].isin(cols)
    ]
    units = rows.loc[rows["param"] == "regc_tg", "unit_id"]
    rows = rows[rows["unit_id"].isin(units)]
    wide = rows.pivot(index="unit_id", columns="param", values="value").reindex(columns=cols)
    wide.insert(0, "mbase_mva", templates.units.loc[wide.index, "mbase_mva"])
    wide.index.name = "unit_id"
    return wide


def provenance_counts(templates: UnitTemplates) -> pd.Series:
    """How many (unit, param) values carry each tag — the ledger's headline."""
    counts = templates.params["source"].value_counts()
    return counts.reindex(sorted(SOURCES), fill_value=0).astype("int64")


# ── control parameter sets for the gas-fired campus (DC 48) ──────────────────
#
# The governor, exciter and stabiliser a gas-turbine or combined-cycle genset
# gets in the campus bundle. Each field carries its value AND its source: a
# public citation, or ``PLACEHOLDER`` when no public, unit-independent value
# exists. A unit drawn from a placeholder field is a ``placeholder`` unit in
# the bundle's model assignment, never ``modelled``. The fields a campus
# states (droop, rating) are overwritten from the campus with its own tag.
# Field names and order are the .dyr layouts' (``handoff.dyr_writer``).

#: The source tag of a value with no public, unit-independent citation.
PLACEHOLDER = "placeholder (typical value, generic engineering)"

#: A zero here switches a block off (no derivative term, no MW controller, no
#: damping, no deadband, no lead-lag, no engine delay): a structural choice
#: of the typical set, not a missing value.
_GGOV1_TYPICAL = {
    "rselect": 1, "fswitch": 0, "r": 0.04, "tpelec": 1.0, "maxerr": 0.05, "minerr": -0.05, "kpgov": 10.0,
    "kigov": 2.0, "kdgov": 0.0, "tdgov": 1.0, "vmax": 1.0, "vmin": 0.15, "tact": 0.5, "kturb": 1.5,
    "wfnl": 0.2, "tb": 0.1, "tc": 0.0, "teng": 0.0, "tfload": 3.0, "kpload": 2.0, "kiload": 0.67,
    "ldref": 1.0, "dm": 0.0, "ropen": 0.1, "rclose": -0.1, "kimw": 0.0, "aset": 0.01, "ka": 10.0,
    "ta": 0.1, "trate": 0.0, "db": 0.0, "tsa": 4.0, "tsb": 5.0, "rup": 99.0, "rdown": -99.0,
}
_ESST4B_TYPICAL = {
    "tr": 0.0, "kpr": 3.15, "kir": 3.15, "vrmax": 1.0, "vrmin": -0.87, "ta": 0.02, "kpm": 1.0, "kim": 0.0,
    "vmmax": 1.0, "vmmin": -0.87, "kg": 0.0, "kp": 6.73, "ki": 0.0, "vbmax": 11.63, "kc": 0.1, "xl": 0.0,
    "thetap": 0.0,
}
#: IEEEST on rotor speed deviation (MODE 1), BUSR 0 (the unit's own bus).
_IEEEST_TYPICAL = {
    "mode": 1, "busr": 0, "a1": 0.0, "a2": 0.0, "a3": 0.0, "a4": 0.0, "a5": 0.0, "a6": 0.0,
    "t1": 0.2, "t2": 0.02, "t3": 0.2, "t4": 0.02, "t5": 10.0, "t6": 10.0, "ks": 10.0,
    "lsmax": 0.1, "lsmin": -0.1, "vcu": 0.0, "vcl": 0.0,
}
#: TGOV1 for a combined-cycle unit's steam turbine (GK A D4): the steam
#: cycle's output follows the gas turbine's exhaust through the heat-recovery
#: steam generator, a first-order lag T1 (form: IEEE Working Group on Prime
#: Mover and Energy Supply Models, "Dynamic models for combined cycle plants
#: in power system studies", IEEE Trans. Power Systems 9(3), 1994). T1 is a
#: typical value until plant data; T2 = T3 cancels the lead-lag; Dt = 0 (no
#: turbine damping). R, VMAX and VMIN are set by the bundle from the gas
#: turbine (no free droop), so the values here are never written as they are.
_TGOV1_TYPICAL = {"r": 0.04, "t1": 30.0, "vmax": 1.0, "vmin": 0.15, "t2": 1.0, "t3": 1.0, "dt": 0.0}

#: model -> {field: (value, source)}.
CONTROL_SETS = {
    model: {k: (v, PLACEHOLDER) for k, v in values.items()}
    for model, values in (("GGOV1", _GGOV1_TYPICAL), ("ESST4B", _ESST4B_TYPICAL), ("IEEEST", _IEEEST_TYPICAL),
                          ("TGOV1", _TGOV1_TYPICAL))
}

#: A combined-cycle unit's steam-turbine share of its rating and dispatch
#: (GK A D4); the gas turbine has the rest.
CC_ST_SHARE = 1.0 / 3.0
CC_ST_SHARE_SOURCE = ("generic engineering: the steam turbine gives about one third of a combined cycle's output "
                      "(Kehlhofer et al., Combined-Cycle Gas & Steam Turbine Power Plants, 3rd ed., 2009) (assumed)")


def control_set(model: str) -> dict:
    """A copy of ``model``'s set, ``{field: (value, source)}``. An unknown
    model, a value that is not a finite number, or a field without a source
    is refused: nothing reaches a .dyr unsourced."""
    if model not in CONTROL_SETS:
        raise ContractError(f"no control parameter set for {model!r}; sets: {sorted(CONTROL_SETS)}")
    out = {}
    for k, (v, src) in CONTROL_SETS[model].items():
        if not (isinstance(src, str) and src.strip()):
            raise ContractError(f"{model}.{k}: no source; cite one or mark it {PLACEHOLDER!r}")
        if not _is_number(v):  # a finite int or float, not a bool
            raise ContractError(f"{model}.{k}: {v!r} is not a finite number")
        out[k] = (v, src)
    return out


def is_placeholder(source: str) -> bool:
    """True for a value tagged ``PLACEHOLDER``."""
    return source == PLACEHOLDER
