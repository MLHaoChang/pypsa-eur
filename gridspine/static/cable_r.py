"""
A cable's operating AC resistance from its 20 °C DC resistance (LG-05 PR2).

The asset library stores a cable's ``r_ohm_per_km`` as the IEC 60228 maximum
DC resistance at 20 °C, and says so in ``r_basis`` (``dc20_al``: an aluminium
conductor). That value is the IEC 60909 basis for the maximum short-circuit
current, so the fault paths keep it (``static/cable_r.fault_basis``).
Load flow and losses need the resistance the conductor has in service:

    R_op = R20 · kθ · (1 + ys)

* ``kθ = 1 + α20·(θ − 20)``, the constant-mass temperature correction.
  α20 = 0.00403 per °C for EC-H19 aluminium (61 % IACS), NBS Handbook 109,
  "Aluminum Wire Tables" (Feb. 1972), Table 1, p. 5; the formula is on p. 4.
  The same column's resistivity, 0.028264 ohm·mm²/m, is the IEC 60228
  aluminium basis the library's values match.
* θ = 90 °C, the continuous rating of an XLPE-insulated conductor. It is an
  assumption, not a measured temperature: it is right at full load and an
  upper bound on losses at light load.
* ``ys``, the skin effect, from the exact solution for a round conductor
  (Kelvin functions), with q² = 8πf·10⁻⁷ / R'θ (R'θ in ohm/m). No data source
  is needed: it is Maxwell's equations with μ0 = 4π·10⁻⁷ H/m.
* The proximity effect is not modelled: the library holds no core spacing or
  insulation thickness (GK A G05-2). For touching cores it is about 1 to
  1.5 % at 400 mm², so ``R_op`` is low by at most that.

A basis this module does not know is refused, so a copper or unknown
conductor is never converted with the aluminium coefficient.
"""

import math
import re

from scipy.special import bei, beip, ber, berp

from gridspine.schema.contracts import ContractError
from gridspine.schema.refusal import short

#: Constant-mass temperature coefficient of resistance at 20 °C, per °C, by
#: conductor: EC-H19 aluminium, NBS Handbook 109 (1972), Table 1.
ALPHA20 = {"dc20_al": 0.00403}
#: The bases ``operating_r`` accepts.
BASES = frozenset(ALPHA20)
#: The assumed conductor temperature in service (°C): XLPE's continuous rating.
THETA_OPERATING_C = 90.0
#: What a result says its cable resistance is (GK A R3).
BASIS_NOTE = (
    "conductor R at 90 °C (assumed, XLPE continuous), AC {f_hz} Hz with skin effect; "
    "upper bound at light load"
)
#: How a report shows ``BASIS_NOTE`` to a reader (house style; ``display_note``).
DISPLAY_NOTE = (
    "Cable resistance in this load flow: conductor resistance at 90 °C, AC {f_hz} Hz, "
    "with skin effect. The 90 °C is assumed, the continuous rating of XLPE cable. "
    "At light load the losses and voltage drop are an upper bound."
)
_NOTE_RE = re.compile(
    re.escape(BASIS_NOTE).replace(re.escape("{f_hz}"), r"([1-9][0-9]*)")
)


def display_note(text):
    """
    ``DISPLAY_NOTE`` for a ``BASIS_NOTE`` text at its frequency, or None
    when ``text`` is no ``BASIS_NOTE`` at any integer frequency.
    """
    m = _NOTE_RE.fullmatch(text) if isinstance(text, str) else None
    return DISPLAY_NOTE.format(f_hz=int(m.group(1))) if m else None


def check_basis(where, basis):
    """Refuse a basis ``operating_r`` cannot convert, naming ``where``."""
    if not isinstance(basis, str) or basis not in BASES:
        raise ContractError(
            f"{where}: unknown basis {short(basis)}; allowed {sorted(BASES)}"
        )
    return basis


def k_theta(basis, theta=THETA_OPERATING_C):
    """The temperature factor R_θ / R_20."""
    return 1.0 + ALPHA20[check_basis("r_basis", basis)] * (theta - 20.0)


def skin_ys(r_ohm_per_km, f_hz):
    """
    The skin-effect increment ys = R_ac/R_dc − 1 of a round conductor whose
    DC resistance at its temperature is ``r_ohm_per_km``.
    """
    if not (r_ohm_per_km > 0 and f_hz > 0):
        raise ContractError(
            f"skin effect needs a positive resistance and frequency, got {r_ohm_per_km}, {f_hz}"
        )
    q = math.sqrt(8.0 * math.pi * f_hz * 1e-7 / (r_ohm_per_km * 1e-3))
    num = ber(q) * beip(q) - bei(q) * berp(q)
    den = berp(q) ** 2 + beip(q) ** 2
    return float(q / 2.0 * num / den - 1.0)


def operating_r(r20, basis, f_hz, theta=THETA_OPERATING_C):
    """
    The operating AC resistance (ohm/km) of a cable whose DC resistance at
    20 °C is ``r20`` on ``basis``, at ``f_hz`` and conductor temperature ``theta``.
    """
    r_theta = r20 * k_theta(basis, theta)
    return r_theta * (1.0 + skin_ys(r_theta, f_hz))


#: The net.line column that keeps each line's 20 °C resistance (``ingest/campus.build_campus``).
R20_COLUMN = "r20_ohm_per_km"


def fault_basis(net):
    """
    Put each line's 20 °C resistance back in ``r_ohm_per_km``, in place, for
    an IEC 60909 calculation on a copy of a campus net: the maximum current is
    computed at 20 °C, and the minimum case raises R to its end-of-fault
    temperature from there (pandapower's ``endtemp_degree``,
    ``island_sc_seq.sequence_net``). A line without a 20 °C value (a net not
    built by ``build_campus``, or a line added after it) keeps its R. Returns
    ``net``.
    """
    if R20_COLUMN in net.line.columns:
        r20 = net.line[R20_COLUMN]
        net.line["r_ohm_per_km"] = r20.where(
            r20.notna(), net.line["r_ohm_per_km"]
        ).astype(float)
    return net


def line_r20(line_row):
    """
    One net.line row's 20 °C resistance (ohm/km): ``r20_ohm_per_km`` when the
    row has one, else its ``r_ohm_per_km``.
    """
    r20 = line_row.get(R20_COLUMN) if hasattr(line_row, "get") else None
    return float(line_row["r_ohm_per_km"] if r20 is None or r20 != r20 else r20)


def converted_lines(net) -> list:
    """
    The names of ``net``'s lines whose ``r_ohm_per_km`` is an operating R
    converted from a different 20 °C value: empty for a net without one, so
    an export without a library cable keeps its bytes.
    """
    if R20_COLUMN not in net.line.columns or net.line.empty:
        return []
    r20 = net.line[R20_COLUMN]
    hit = r20.notna() & (net.line["r_ohm_per_km"] != r20)
    return sorted(net.line.loc[hit, "name"].astype(str))


BASIS_COLUMN = "cable_r_basis"


def with_basis(frame, net):
    """
    ``frame`` with a ``cable_r_basis`` column holding ``BASIS_NOTE`` when
    ``net`` has a converted line (GK A R3), else ``frame`` itself, so a
    load-flow table without a library cable keeps its bytes.
    """
    if not converted_lines(net):
        return frame
    return frame.assign(
        **{BASIS_COLUMN: BASIS_NOTE.format(f_hz=int(round(float(net.f_hz))))}
    )


def export_note(net, written):
    """
    ``"cable R (<names>): <written>"`` naming the R basis an export wrote
    for the converted lines (GK A R5), or None when there is none.
    """
    names = converted_lines(net)
    return f"cable R ({', '.join(names)}): {written}" if names else None


#: What each export writes as a converted cable's R.
OPERATING_WRITTEN = (
    "the operating AC resistance at 90 °C (assumed, XLPE continuous) with skin effect, "
    "the R the grid study engine's load flow uses; the 20 °C DC value times 1 + 0.00403 x 70 "
    "(NBS Handbook 109) times 1 + ys"
)
R20_WRITTEN = "R at 20 °C DC (IEC 60228), no temperature or skin correction applied"
#: The PSS/E pack's split (GK A R5 ruling): RAW for load flow, .seq and EMT for faults.
PSSE_SPLIT = (
    "RAW R is the load-flow basis (90 °C operating, assumed), not the IEC 60909 "
    "max-Ik basis; .seq R0 and the EMT cable data are at 20 °C"
)
#: The DGS note: PowerFactory uses TypLne rline as written (no material or
#: temperature field is exported), so its load flow runs on the 20 °C value.
DGS_WRITTEN = (
    f"{R20_WRITTEN}; PowerFactory uses rline as written, while the grid study engine's load "
    "flow uses about 1.28-1.30 times it (90 °C AC)"
)
