"""A campus electrical network from one description file (plan C1).

The capacity-expansion model sizes a campus's assets: data-centre load,
BESS, PV, gensets. It does not model the electrical plant between them and
the grid. This module turns a campus description into a pandapower net, so
the AC load flow, transformer loading and IEC 60909 stages can run on it.

The description is one YAML mapping under ``campus``:

``pcc``
    The point of common coupling. It names the bus and its nominal kV and
    carries the grid operator's figures: ``sk_max_mva`` and ``sk_min_mva``
    (Sk''), ``rx_max`` and ``rx_min`` (R/X), and the set-point ``vm_pu``;
    optionally the zero sequence ``x0x_max`` / ``x0x_min`` (X0/X1) and
    ``r0x0_max`` / ``r0x0_min`` (R0/X0) for the unbalanced faults (I5b),
    and the normal case ``sk_normal_mva`` with ``rx_normal`` (both or
    neither, Sk'' between min and max) for the harmonic impedance scan.
    It becomes an ``ext_grid`` named ``GRID``. Optionally it carries
    ``p_connection_mw``, the contracted connection capacity, which is the
    reactive requirement's P_ref. ``tie_normally_open: true`` (an untagged
    flag, and only with ``p_connection_mw``) says the connection is a
    normally open tie: the study then checks it at ``p_connection_mw`` as
    grid-connected operation and does not size the transformers at the PCC
    from the hours it carries no power (``Campus.tie_normally_open``).
    ``plant: {unit, transformer}`` (untagged, optional; GC-04e) declares the
    plant the PSS/E pack models: ``unit`` is its grid-following converter
    (one aggregated unit) and ``transformer`` its PoC branch, which must
    have the PCC bus at one end. It is resolved to a ``psse_pack.Plant``
    (``Campus.plant``); the branch is declared, never inferred.

``buses``
    The other buses, ``{name: {vn_kv}}``. Nominal voltage is a definition,
    not a measurement, so it is not tagged. A bus (and the PCC) may carry
    ``ik_rated_ka``, its switchgear's rated short-time current, which the
    short-circuit check compares against.

``transformers``
    ``{name: {hv_bus, lv_bus, sn_mva, vn_hv_kv, vn_lv_kv, vk_percent,
    vkr_percent, pfe_kw, i0_percent}}``. Optionally (island plan I1, I5b)
    the ``vector_group`` (``Dyn11``, ``YNd5``, ``YNyn0``...) and each star
    winding's neutral earthing ``earthing_hv`` / ``earthing_lv``, with
    ``r_n_hv_ohm`` / ``r_n_lv_ohm`` when it is ``resistance``. Without a
    vector group a transformer is taken as Dyn11 (YNyn11 when its HV
    earthing is given), and a star neutral brought out without its earthing
    as solidly earthed; each such assumption is listed in
    ``Campus.assumptions``. Optionally (plan C13) the tap changer ``tap``,
    ``{changer, side, neutral, min, max, step_percent, pos}``
    (``schema/transformer.py``; ``pos`` defaults to ``neutral``), which goes
    into pandapower's tap columns (``tap_changer_type = "Ratio"``) and
    ``Campus.taps``. Without it the unit is at its nominal ratio, as before.

``cables``
    ``{name: {from_bus, to_bus, length_km, r_ohm_per_km, x_ohm_per_km,
    c_nf_per_km, max_i_ka}}``. Optionally ``parallel``, a whole number of
    identical runs (default 1); ``max_i_ka`` is per run. Optionally the zero
    sequence ``r0_ohm_per_km``, ``x0_ohm_per_km`` and ``c0_nf_per_km``
    (island plan I5b, which drafts what is missing).

``earthing_transformers`` (optional)
    ``{name: {bus, x0_ohm, r_n_ohm?}}``: a zig-zag or star-delta earthing
    transformer, an earth reference in the zero sequence only (I5b).

``vendor_models`` (optional, GC-01)
    ``{unit_kind: {file, tool, model, version, sha256}}``: per unit kind, a
    reference to an external vendor (black-box) model for TRGC 01/02 (any
    kind but ``load``). It is
    stored on ``Campus.vendor_models`` and never parsed
    (``schema/campus.check_vendor_models``). Untagged: it names a file, it
    is not a value.

A transformer or cable may carry ``existing: true``: it is owned already, so
an investment study (``static/campus_invest.py``) prices it at zero. It may
also carry ``library_id``, the asset-library entry it was taken from. Both
are plain flags, not values, so they are untagged. A cable may also carry
``r_basis`` (LG-05), untagged like ``library_id`` since it names a basis, not
a value: ``dc20_al`` says ``r_ohm_per_km`` is an aluminium conductor's DC
resistance at 20 degC (``static/cable_r.py``). The net's ``r_ohm_per_km`` is
then the operating AC resistance, which load flow and losses use, and
``r20_ohm_per_km`` keeps the 20 degC value for the fault paths
(``static/cable_r.fault_basis``). Without ``r_basis`` both columns hold
the value as written. An aggregated collector (``ingest/aggregate``) may
instead state ``r_operating_ohm_per_km``, tagged: its members' operating R
summed beside their 20 degC R in ``r_ohm_per_km``. A transformer, cable or
compensation entry may carry ``commissioning_year`` (plan C14), tagged, a
whole year: when it was put in service, so that the investment study can
replace it at the end of its life. It changes nothing in the net.

A transformer or cable may state the years it is in service, both tagged:
``build_year`` (a whole year, 0 for "from the start") and ``lifetime`` (years,
none for no end). It is in service in a period from ``build_year`` until
``build_year + lifetime``, PyPSA's own rule, and out of service in every other
(``static/branch_years``). One without a ``build_year`` is in service always.

``compensation`` (optional)
    A list of reactive compensation, each ``{name, bus, kind, q_mvar}`` with
    ``kind`` one of ``COMP_KINDS``, an optional ``library_id`` and
    ``pypsa_name``, and for a capacitor bank its ``steps`` (a whole number,
    at least 1). ``q_mvar`` is the rating, tagged and positive.

``units``
    ``{name: {kind, bus, ...}}``, with ``kind`` one of ``UNIT_KINDS``:

    * ``load``: ``p_mw`` (the rating) and ``pf`` (lagging); optionally its
      largest motor for the fault levels (E2-06): ``motor_kw`` with the
      untagged ``start_method`` (``dol``, ``soft`` or ``vfd``), the start
      current ``i_start_pu`` (times rated) and, for a drive, the untagged
      flag ``drive_feeds_back``. Stored on ``Campus.motors``. ``motors_total_kw`` states all the
      motors of the load, 0 for none (``Campus.motor_totals``).
    * ``bess``, ``pv``, ``wind``, ``fuel_cell``: ``p_mw``, the inverter
      ``s_mva``, and ``k_sc`` and ``rx_sc`` for IEC 60909. A ``bess`` also
      needs ``e_mwh``, the stored energy before discharge losses. A
      datasheet often gives the energy delivered: divide it by the
      discharge efficiency.
    * ``genset``: ``p_mw``, ``s_mva``, ``xd_pp`` and ``rx_sc``; optionally
      ``torsional_modes_hz`` (GC-01c), a non-empty list of ``{value,
      source}`` shaft torsional modes in (0, f0) Hz, stored on
      ``Campus.torsional_modes`` for GC-08's sub-synchronous scan
      (``schema/campus.check_torsional_modes``).

**Every number is ``{value, source}``**, with ``source`` one of
``measured``, ``datasheet`` or ``assumed``. This follows the unit templates:
a sizing report must be able to say how sure each input is, so an untagged
number is refused rather than defaulted.

What becomes what:

* Loads become pandapower ``load`` rows at their rating and power factor.
* Every generating unit becomes an ``sgen``, a PQ injection, at its rating.
  A ``bess`` starts idle (``p_mw = 0``). The hour's dispatch sets the real
  values later (plan C2).
* A ``genset`` is also an ``sgen``. On a campus it runs in power-factor
  control, not voltage control, which is why it is not a pandapower
  ``gen``. For IEC 60909 it is screened as a current source of ``1/x''d``
  times its rated current. That is a screening approximation of a
  synchronous machine, and it is ledgered in ``CAMPUS_LEDGER``.
* Compensation is not a unit and has no row in the hourly table; the
  reactive correction (``static/campus_reactive.py``) dispatches it, and
  the ``compensation`` table lists it.
  * A **capacitor bank** is a pandapower ``shunt``. pandapower writes a
    shunt in the load convention, so a capacitor has a **negative**
    ``q_mvar`` (checked by solving, in the tests). The rating is split into
    ``steps`` equal steps (``q_mvar`` is per step, ``max_step = steps``) and
    the bank starts switched off (``step = 0``).
  * A **shunt reactor** is a one-step shunt with a positive ``q_mvar``, also
    starting off.
  * A **STATCOM** is an ``sgen`` at ``p_mw = 0`` with ``sn_mva = q_mvar``,
    marked controllable within ``+-q_mvar``. For IEC 60909 it is screened
    as a converter, a current source of ``STATCOM_K`` times its rated
    current (ledgered). A shunt does not feed a fault (pandapower's IEC
    60909 leaves shunts out, as the standard does).
* The net's base is 1 MVA. Results are in physical units, so the base only
  sets the solver's numerical scale, and 1 MVA suits a campus.

Refused at load, each with a message naming the field:

* an unknown key or field;
* an unknown kind;
* a missing or untagged value;
* a bus that does not exist, or that cannot be reached from the PCC;
* a transformer winding more than 10 % off its bus voltage;
* a cable between two nominal voltages, or a ``parallel`` that is not a
  whole number of at least 1;
* an ``existing`` that is not true or false;
* a ``commissioning_year`` that is untagged, not positive or not a whole year;
* a ``build_year`` that is untagged, negative or not a whole year, or a
  ``lifetime`` without one, untagged or not positive;
* a compensation entry of unknown kind, at an unknown bus, with an unknown
  field, a non-positive ``q_mvar`` or (a capacitor bank) ``steps`` that is
  not a whole number of at least 1;
* an inverter whose MVA is below its MW;
* a malformed ``tap`` block, or a position outside its range;
* a malformed ``vector_group``, earthing on a delta winding, or solid or
  resistance earthing on a star whose neutral is not brought out;
* a relay with neither pickup;
* a series capacitor between unknown buses, the same bus or buses of
  different nominal voltages; with both or neither of ``xc_ohm`` and ``k``;
  with ``k`` outside (0, 1), or ``k`` without a ``line`` that is a cable in
  series with it (sharing exactly one of its buses); with an unknown
  ``protection``;
* an earthing transformer at an unknown bus or with an unknown field;
* ``sk_min`` above ``sk_max``;
* duplicate names;
* a name outside the canonical charset or 12-character cap
  (``schema/network.py``).

A **series capacitor** (GC-01b, read by GC-08's sub-synchronous scan) is
``series_capacitors: {name: {from_bus, to_bus, xc_ohm}}``: ``xc_ohm`` is
the tagged, positive capacitive reactance magnitude at f0. Alternatively it
can be ``k`` (tagged, the compensation degree, 0 < k < 1) with ``line``, the
cable it compensates; then Xc = k * X_line, tagged with k's source. The
cable must be in series with the capacitor: it shares exactly one bus with
it. A cable between the same two buses would sit in parallel with it. Both
buses are at the same nominal voltage. The capacitor enters the net as a
pandapower ``impedance`` of -Xc (``rft = rtf = 0``) and the
``series_capacitors`` table lists it. ``protection`` (untagged) is
``bypassed`` (the default: a voltage-limiting device in parallel, as real
installations have) or ``none``. IEC 60909-0 lets a bypassed capacitor be
neglected in short-circuit calculations, so the fault-level paths short it
(``static/series_caps.bypass_for_faults``); load flow and the harmonic and sub-synchronous scans keep Xc.

**Switches** between buses (``switches``) and their ``interlocks`` are read by
``schema/switches.py``, which holds their fields and rules. Each contact is a
pandapower bus-bus switch of the same name (a transfer switch has two,
``name~1`` and ``name~2``), in the normal position. A bus must have a path to
the PCC in some position, not in the normal one. ``build_campus`` refuses a
campus with switches unless its caller names itself as a reader that knows
them (``schema/switches.refuse_switches``).

A load may say how it takes an interruption: ``ride_through_s``, the longest
one it survives, and ``restart_time_h``, both tagged. A battery may say
``takes_over_without_gap`` (untagged, true or false; true needs grid-forming
control in its island block). None has a default. They are kept on
``Campus.load_interruption``; no calculation reads them yet.

Any element may carry ``pypsa_name``, the name it has in the capacity-
expansion project. It is a plain string and not a value, so it is untagged.
It is how the project's hourly results find the element (plan C2).
A cable or transformer that is one connection of several project links (an
import and an export link) carries ``pypsa_names``, their list, instead.
A unit may also carry ``pypsa_share`` (untagged, 0 < s <= 1): the unit is
that fraction of its project element, as a campus drafted with deployment
units (DC 14) splits one lumped load or storage over many units. When any
unit of a ``pypsa_name`` carries a share, every unit of that name must, and
the shares must sum to 1 within ``SHARE_TOL``, so a share set never loses
or doubles load. Units sharing a name with no share at all are read as
before.

A load may carry ``load_kind``: ``{value, source}``, what the load is and
who said so. ``value`` is one of ``LOAD_KINDS`` or ``not_stated``; ``source``
is ``template`` (drafted from what the project's template states) or ``user``.
Plain text is read as the user's. It decides which load model a hand-off gives
the load; without the key nobody was asked, and nothing guesses it. A user's
``not_stated`` is an answer: a caller's own knowledge does not replace it.

yaml/pandas/pandapower only, like the rest of ``ingest/``; never the unsafe
full ``yaml.load``.
"""
import dataclasses
import math
from collections import deque
from pathlib import Path
from typing import NamedTuple

import pandapower as pp
import pandas as pd

from gridspine.schema.campus import TORSIONAL_MODES_KEY, check_torsional_modes, check_vendor_models, clipped
from gridspine.schema.contracts import ContractError
from gridspine.schema.island import (
    EARTHINGS,
    check_cross,
    check_island,
    validate_requirements,
    validate_unit_island,
)
from gridspine.schema.network import validate_canonical
from gridspine.schema.refusal import is_finite_number, load_yaml, short, text_name
from gridspine.schema.sources import SOURCES
from gridspine.schema.switches import (
    BLOCKS,
    INTERRUPTION_FIELDS,
    check_load_interruption,
    check_switching,
    contacts,
    refuse_switches,
    unfed_buses,
)
from gridspine.schema.transformer import VECTOR_GROUP, check_tap
from gridspine.static import fault_heat as FH
from gridspine.static import series_caps as SC
from gridspine.static.cable_r import check_basis, operating_r

UNIT_KINDS = ("load", "bess", "pv", "wind", "fuel_cell", "genset", "ups")
#: What a load can be (``load_kind``). The app's site facts use the same list.
LOAD_KIND = "load_kind"
LOAD_KINDS = ("it", "cooling", "offices", "process", "electrolysis", "residential", "hospital", "other")
#: The kind that is IT alone; a load that also holds the cooling is not.
IT_LOAD = "it"
NOT_STATED = "not_stated"
LOAD_KIND_SOURCES = ("template", "user")
COMP_KINDS = ("capacitor_bank", "shunt_reactor", "statcom")
#: The unit kinds a vendor model may be given for (GC-01): every kind that
#: is plant, not a load.
VENDOR_MODEL_KINDS = tuple(k for k in UNIT_KINDS if k != "load")
#: A STATCOM's IEC 60909 screening: a current source of k times its rated
#: current, the drafted inverter's figures (producers/campus.py), assumed.
STATCOM_K, STATCOM_RX = 1.2, 0.1
#: A UPS feeds no fault upstream: its rectifier blocks it (plan I1, I5).
UPS_K, UPS_RX = 0.0, 0.1
GRID_NAME = "GRID"
NET_BASE_MVA = 1.0

#: How each unit kind appears in the registry. ``load`` is absent: loads
#: travel in loads.csv, by bus.
REGISTRY_KIND = {"bess": "storage", "ups": "storage", "pv": "res", "wind": "res", "fuel_cell": "res",
                 "genset": "genset"}

#: A transformer winding may differ from its bus's nominal voltage, because
#: tap and design voltages are routinely a few percent off (110/21 kV on a
#: 20 kV busbar). More than this is a wiring mistake.
WINDING_TOLERANCE = 0.10

_TOP = frozenset({"name", "f_hz", "pcc", "buses", "transformers", "cables", "units", "compensation", "island",
                  "relays", "earthing_transformers", "vendor_models", "series_capacitors", *BLOCKS})
#: A relay (island plan I5): the branch it protects, the bus whose fault it
#: must see, its pickups (tagged: the phase ``i_pickup_ka`` and the
#: earth-fault ``i_pickup_e_ka``, at least one) and its timing. An instantaneous relay is
#: judged on the breaking current at ``t_min_s`` (IEC 60909 mu), a
#: time-delayed one on the steady-state current (lambda).
_RELAY_TIMINGS = ("instantaneous", "time_delayed")
_RELAY_T_MIN = (0.02, 0.05, 0.10, 0.25)
_PCC_FIELDS = ("vm_pu", "sk_max_mva", "sk_min_mva", "rx_max", "rx_min")
#: Optional at the PCC: the contracted connection capacity, the P_ref of the
#: reactive requirement. Without it the study uses the year's peak import.
#: ``sk_normal_mva`` with ``rx_normal`` is the normal short-circuit case the
#: harmonic impedance scan adds to max and min.
_PCC_OPTIONAL = ("p_connection_mw", "ik_rated_ka", "x0x_max", "r0x0_max", "x0x_min", "r0x0_min",
                 "sk_normal_mva", "rx_normal")
#: Optional on any bus: the switchgear's rated short-time current (kA).
_BUS_OPTIONAL = ("ik_rated_ka",)
_TRAFO_FIELDS = ("sn_mva", "vn_hv_kv", "vn_lv_kv", "vk_percent", "vkr_percent", "pfe_kw", "i0_percent")
_CABLE_FIELDS = ("length_km", "r_ohm_per_km", "x_ohm_per_km", "c_nf_per_km", "max_i_ka")
#: A cable's zero sequence (island plan I5b), tagged and optional.
_CABLE_ZERO = ("r0_ohm_per_km", "x0_ohm_per_km", "c0_nf_per_km")
#: A cable's operating R stated outright (LG-05): an aggregated collector's
#: sum of its members' operating R, beside ``r_ohm_per_km``'s sum of their
#: 20 degC R (``ingest/aggregate``). Never with ``r_basis``.
R_OPERATING = "r_operating_ohm_per_km"
#: ``Dyn11``: the HV winding (``D``, ``Y``, ``YN``), the LV winding (``d``,
#: ``y``, ``yn``) and the clock number 0-11 (``schema/transformer.py``).
_VECTOR_GROUP = VECTOR_GROUP
_UNIT_FIELDS = {
    "load": ("p_mw", "pf"),
    "bess": ("p_mw", "e_mwh", "s_mva", "k_sc", "rx_sc"),
    "pv": ("p_mw", "s_mva", "k_sc", "rx_sc"),
    "wind": ("p_mw", "s_mva", "k_sc", "rx_sc"),
    "fuel_cell": ("p_mw", "s_mva", "k_sc", "rx_sc"),
    "genset": ("p_mw", "s_mva", "xd_pp", "rx_sc"),
    "ups": ("p_mw", "e_mwh", "s_mva"),
}
#: A transformer winding's neutral earthing (plan I1, read by I5b): untagged
#: ``earthing_hv`` / ``earthing_lv`` from ``EARTHINGS``, with the tagged
#: resistance ``r_n_hv_ohm`` / ``r_n_lv_ohm`` when, and only when, it is
#: ``resistance``.
_TRAFO_EARTHING = {"hv": ("earthing_hv", "r_n_hv_ohm"), "lv": ("earthing_lv", "r_n_lv_ohm")}
#: Untagged flags a transformer or cable may carry (see the docstring).
_ASSET_FLAGS = ("existing", "library_id")
#: A load's largest motor (E2-06): two tagged values, two untagged fields.
_MOTOR_VALUES = ("motor_kw", "i_start_pu")
_MOTOR_FIELDS = (*_MOTOR_VALUES, "start_method", "drive_feeds_back")
#: A unit's fraction of its project element (DC 14), and the tolerance on their sum.
PYPSA_SHARE = "pypsa_share"
SHARE_TOL = 1e-9
#: When an asset was put in service (plan C14): tagged, optional, a whole year.
_COMMISSIONED = "commissioning_year"
#: The years a transformer or cable is in service (``static/branch_years``).
BUILD_YEAR, LIFETIME = "build_year", "lifetime"
_COMP_STRUCTURAL = ("name", "bus", "kind", "library_id", "pypsa_name")
#: A series capacitor (GC-01b): exactly one of ``xc_ohm`` and ``k`` + ``line``.
_SERIES_CAP_VALUES = ("xc_ohm", "k")
_SERIES_CAP_STRUCTURAL = ("from_bus", "to_bus", "line", "protection", "pypsa_name")
#: ``bypassed``: a voltage-limiting device in parallel, so IEC 60909-0 lets the
#: fault-level paths neglect the capacitor; ``none`` keeps it in them.
SERIES_CAP_PROTECTIONS = ("bypassed", "none")
_SERIES_CAP_COLUMNS = ["name", "from_bus", "to_bus", "xc_ohm", "source", "protection", "pypsa_name"]
#: Fields that may be zero. Every other tagged field must be strictly positive.
_MAY_BE_ZERO = frozenset({"build_year", "pfe_kw", "i0_percent", "c_nf_per_km", "rx_sc", "rx_max", "rx_min", "rx_normal", "c0_nf_per_km",
                          "r0x0_max", "r0x0_min", "motors_total_kw"})

CAMPUS_LEDGER = (
    "campus: every generating unit is a PQ injection (sgen) at its dispatched "
    "P; a genset runs in power-factor control on a campus, not voltage control",
    "campus: the campus net carries a genset as a PQ sgen with k = 1/xd_pp; "
    "IEC 60909 does not use that: since island plan I5 the fault levels "
    "(static/island_sc.machine_net) make it a synchronous machine behind x''d "
    "with K_G, or K_S / K_SO behind its own unit transformer",
    "campus: the grid at the PCC is the grid operator's Sk''max/min and R/X "
    "(ext_grid); nothing is derived from the machines on the campus",
    "campus: the IEC 60909 minimum case takes each cable at its operating limit "
    "of 90 degC, and for protection at the temperature the fault leaves it at "
    "(static/fault_heat.py) (assumed)",
    "campus: a STATCOM is screened for IEC 60909 as a current source of "
    "STATCOM_K = 1.2 times its rated current, the drafted inverter figure "
    "(assumed); capacitor banks and reactors feed no fault current",
    "campus: a UPS is a storage unit that feeds no fault current upstream "
    "(UPS_K = 0): its rectifier blocks it",
    "campus: the investment re-check sets on-load taps per hour and per case, "
    "an N-1 case after the tap changers have acted, the Q dispatch held "
    "(plan C15, static/campus_taps); off-circuit taps stay at the file's position",
)


@dataclasses.dataclass
class Campus:
    """The built campus: the pandapower ``net``, the ``units`` table (index
    ``unit_id``: ``kind``, ``bus``, and the ratings), every tagged value in
    long form (``params``: ``element``, ``param``, ``value``, ``source``), and
    the unit ``registry`` (index ``unit_id``: ``bus``, ``kind``), and the
    ``compensation`` (index ``name``: ``kind``, ``bus``, ``q_mvar``,
    ``steps``, ``library_id``; empty when there is none)."""
    name: str
    net: object
    units: pd.DataFrame
    params: pd.DataFrame
    registry: pd.DataFrame
    compensation: pd.DataFrame = dataclasses.field(default_factory=lambda: _empty_compensation())
    #: The island data (plan I1): ``units`` maps a unit id to its validated
    #: block (``schema/island.py``); ``requirements`` is the validated
    #: campus-level block, or None.
    island: dict = dataclasses.field(default_factory=lambda: {"units": {}, "requirements": None})
    #: ``{transformer: {"hv": earthing, "lv": earthing}}`` for the windings
    #: whose earthing is given.
    earthing: dict = dataclasses.field(default_factory=dict)
    #: The relays (plan I5): ``relay``, ``branch``, ``kind`` (line or
    #: trafo), ``fault_bus``, ``i_pickup_ka``, ``timing``, ``t_min_s``.
    relays: pd.DataFrame = dataclasses.field(default_factory=lambda: _empty_relays())
    #: Each transformer's windings (plan I5b): ``{transformer: {"hv": "D" or
    #: "Y", "hv_earth": None (delta), "solid", "resistance" or "isolated",
    #: "lv", "lv_earth", "clock"}}``.
    windings: dict = dataclasses.field(default_factory=dict)
    #: Earthing transformers (plan I5b), index ``name``: ``bus``, ``x0_ohm``,
    #: ``r_n_ohm`` (NaN when solidly earthed).
    earthing_transformers: pd.DataFrame = dataclasses.field(default_factory=lambda: _empty_earthing_transformers())
    #: What the campus took without being told (plan I5b), one line each.
    assumptions: list = dataclasses.field(default_factory=list)
    #: The tap changers given (plan C13): ``{transformer: {changer, side,
    #: neutral, min, max, step_percent, pos}}``; empty when none is.
    taps: dict = dataclasses.field(default_factory=dict)
    #: The PCC is a normally open tie (the ``pcc.tie_normally_open`` flag).
    tie_normally_open: bool = False
    #: The vendor (black-box) model references (GC-01), ``{unit_kind: {file,
    #: tool, model, version, sha256}}`` (``schema/campus.py``); stored, never
    #: parsed. Empty when none is given.
    vendor_models: dict = dataclasses.field(default_factory=dict)
    #: The series capacitors (GC-01b), index ``name``: ``from_bus``,
    #: ``to_bus`` (campus bus names), ``xc_ohm`` (at f0, positive),
    #: ``source`` and ``protection``; empty when none is given. Each is also a
    #: pandapower ``impedance`` of the same name in ``net``.
    series_capacitors: pd.DataFrame = dataclasses.field(default_factory=lambda: _empty_series_capacitors())
    #: The motors the loads state (E2-06), ``{load: {motor_kw, start_method,
    #: i_start_pu, drive_feeds_back}}``, the last two None where not stated;
    #: read by the fault levels (``static/motor_fault.py``).
    motors: dict = dataclasses.field(default_factory=dict)
    #: ``{load: kW}``: all the motors of a load, where it states them; 0 is none.
    motor_totals: dict = dataclasses.field(default_factory=dict)
    #: The gensets' torsional modes (GC-01c), ``{genset: [Hz, ...]}`` as
    #: GC-08's sub-synchronous scan takes them; only gensets that give
    #: ``torsional_modes_hz`` appear. Empty when none does.
    torsional_modes: dict = dataclasses.field(default_factory=dict)
    #: Each mode's source, ``{genset: [source, ...]}`` in the same order.
    torsional_mode_sources: dict = dataclasses.field(default_factory=dict)
    #: The declared plant (``pcc.plant``, GC-04e): a ``psse_pack.Plant`` on
    #: its PoC transformer, or None when the campus does not declare one.
    plant: object = None
    #: What each load is, ``{load unit: LoadKind}``; only loads that state ``load_kind`` appear.
    load_kinds: dict = dataclasses.field(default_factory=dict)
    #: The switches, ``{name: row}``, and their interlocks, as
    #: ``schema/switches.check_switching`` gives them; empty when there are none.
    switches: dict = dataclasses.field(default_factory=dict)
    interlocks: dict = dataclasses.field(default_factory=dict)
    #: ``{transformer or cable: (build year, years of life)}`` for those that
    #: state them, and the period this copy stands in, None before
    #: ``static/branch_years.at_period`` chose one.
    branch_years: dict = dataclasses.field(default_factory=dict)
    period: int | None = None
    #: The names of the transformers and cables, which an interlock or an
    #: outage may name.
    branches: frozenset = frozenset()
    #: ``{unit: fields}`` for each load and battery
    #: (``schema/switches.check_load_interruption``).
    load_interruption: dict = dataclasses.field(default_factory=dict)

    @property
    def series_caps(self) -> list:
        """The series capacitors as GC-08's sub-synchronous scan takes them:
        ``[(from pandapower bus, to pandapower bus, Xc ohm at f0)]``."""
        bus = pd.Series(self.net.bus.index, index=self.net.bus["name"])
        return [(int(bus[r.from_bus]), int(bus[r.to_bus]), float(r.xc_ohm))
                for r in self.series_capacitors.itertuples()]


_COMP_COLUMNS = ["name", "kind", "bus", "q_mvar", "steps", "library_id", "pypsa_name"]


_RELAY_COLUMNS = ["relay", "branch", "kind", "fault_bus", "i_pickup_ka", "i_pickup_e_ka", "timing", "t_min_s"]
_ET_COLUMNS = ["bus", "x0_ohm", "r_n_ohm"]


def _empty_earthing_transformers():
    return pd.DataFrame(columns=["name", *_ET_COLUMNS]).set_index("name")


def _empty_series_capacitors():
    return pd.DataFrame(columns=_SERIES_CAP_COLUMNS).set_index("name")


def _series_capacitors(caps, buses, idx, net, rows, edges):
    """Validate the ``series_capacitors`` block, add each as a pandapower
    ``impedance`` of -Xc and an edge, and return their table. Runs after
    the cables, whose reactance a ``k`` entry reads from ``net.line``."""
    out = []
    for cname, cs in caps.items():
        where = f"series_capacitors.{cname}"
        _fields(where, cs, _SERIES_CAP_VALUES, _SERIES_CAP_STRUCTURAL)
        a, b = (text_name(where, f, cs.get(f)) for f in ("from_bus", "to_bus"))
        if a == b:
            raise ContractError(f"{where}: from_bus and to_bus are the same bus {a!r}")
        if _bus_kv(f"{where}.from_bus", buses, a) != _bus_kv(f"{where}.to_bus", buses, b):
            raise ContractError(f"{where}: connects buses of different nominal voltages ({buses[a]} and {buses[b]} kV)")
        if ("xc_ohm" in cs) == ("k" in cs):
            raise ContractError(f"{where}: give exactly one of xc_ohm and k (with line)")
        if "xc_ohm" in cs:
            if "line" in cs:
                raise ContractError(f"{where}.line: only a k entry names a line")
            xc = _tagged(where, "xc_ohm", cs, rows)
            source = cs["xc_ohm"]["source"]
        else:
            k = _tagged(where, "k", cs, rows)
            if not k < 1:
                raise ContractError(f"{where}.k must be in (0, 1), got {k}")
            xc = k * _line_x(where, cs.get("line"), (a, b), net)
            source = cs["k"]["source"]
        protection = cs.get("protection", "bypassed")
        if protection not in SERIES_CAP_PROTECTIONS:
            raise ContractError(f"{where}.protection must be one of {list(SERIES_CAP_PROTECTIONS)}, got {short(protection)}")
        x_pu = -xc / (buses[a] ** 2 / NET_BASE_MVA)
        i = pp.create_impedance(net, idx[a], idx[b], rft_pu=0.0, xft_pu=x_pu, rtf_pu=0.0, xtf_pu=x_pu,
                                sn_mva=NET_BASE_MVA, name=str(cname))
        # the marker static/series_caps.py reads (fault paths bypass, walkers refuse)
        net.impedance.loc[i, SC.MARK] = True
        net.impedance.loc[i, SC.PROTECTION] = protection
        edges.append((a, b, str(cname)))
        out.append({"name": str(cname), "from_bus": a, "to_bus": b, "xc_ohm": xc, "source": source,
                    "protection": protection, "pypsa_name": cs.get("pypsa_name")})
    return pd.DataFrame(out, columns=_SERIES_CAP_COLUMNS).set_index("name") if out else _empty_series_capacitors()


def _line_x(where, line, cap_buses, net):
    """X (ohm at f0) of the cable a ``k`` entry compensates. The cable must be in
    series with the capacitor: it shares exactly one of its buses."""
    if not isinstance(line, str) or not line:
        raise ContractError(f"{where}.line: a k entry needs the name of the cable it compensates")
    hit = net.line[net.line["name"] == line]
    if hit.empty:
        raise ContractError(f"{where}.line: {short(line)} is not a cable of the campus")
    ln = hit.iloc[0]
    ends = {net.bus.at[ln.from_bus, "name"], net.bus.at[ln.to_bus, "name"]}
    if len(ends & set(cap_buses)) != 1:
        raise ContractError(f"{where}.line: cable {short(line)} ({sorted(ends)}) is not in series with the capacitor "
                            f"({sorted(cap_buses)}); it must share exactly one of its buses")
    x = float(ln.x_ohm_per_km) * float(ln.length_km) / float(ln.parallel)
    if not math.isfinite(x) or x <= 0:
        raise ContractError(f"{where}.line: cable {short(line)} has no positive reactance to compensate, got {x}")
    return x


def _empty_relays():
    return pd.DataFrame(columns=_RELAY_COLUMNS)


def _relays(c, buses, trafos, cables, rows):
    out = []
    specs = c.get("relays") or []
    if not isinstance(specs, list):
        raise ContractError(f"campus.relays must be a list of entries, got {type(specs).__name__}")
    for n, r in enumerate(specs):
        where = f"relays[{n}]"
        if not isinstance(r, dict) or not isinstance(r.get("name"), str) or not r["name"]:
            raise ContractError(f"{where}: needs a mapping with a string 'name'")
        where = f"relays.{r['name']}"
        _fields(where, r, ("i_pickup_ka", "i_pickup_e_ka", "t_min_s"), ("name", "branch", "fault_bus", "timing"))
        branch = text_name(where, "branch", r.get("branch"))
        kind = "line" if branch in cables else "trafo" if branch in trafos else None
        if kind is None:
            raise ContractError(f"{where}: branch {short(branch)} is not a cable or transformer of the campus")
        if text_name(where, "fault_bus", r.get("fault_bus")) not in buses:
            raise ContractError(f"{where}: fault_bus {short(r.get('fault_bus'))} is not a campus bus")
        timing = r.get("timing")
        if timing not in _RELAY_TIMINGS:
            raise ContractError(f"{where}.timing is {short(timing)}; allowed {list(_RELAY_TIMINGS)}")
        if "i_pickup_ka" not in r and "i_pickup_e_ka" not in r:
            raise ContractError(f"{where}: needs a pickup, i_pickup_ka (phase) or i_pickup_e_ka (earth fault)")
        pickup = _tagged(where, "i_pickup_ka", r, rows) if "i_pickup_ka" in r else math.nan
        pickup_e = _tagged(where, "i_pickup_e_ka", r, rows) if "i_pickup_e_ka" in r else math.nan
        t_min = 0.02
        if "t_min_s" in r:
            if timing != "instantaneous":
                raise ContractError(f"{where}: t_min_s is for an instantaneous relay only")
            t_min = _tagged(where, "t_min_s", r, rows)
            if t_min not in _RELAY_T_MIN:
                raise ContractError(f"{where}.t_min_s must be one of {list(_RELAY_T_MIN)} s, got {t_min:g}")
        out.append({"relay": str(r["name"]), "branch": branch, "kind": kind, "fault_bus": str(r["fault_bus"]),
                    "i_pickup_ka": pickup, "i_pickup_e_ka": pickup_e, "timing": timing, "t_min_s": t_min})
    if len({x["relay"] for x in out}) != len(out):
        raise ContractError("campus.relays: duplicate relay names")
    return pd.DataFrame(out, columns=_RELAY_COLUMNS) if out else _empty_relays()


def _windings(where, tname, ts, earth, assumptions):
    """A transformer's two windings from its ``vector_group`` and earthing
    (see the module docstring)."""
    group = ts.get("vector_group")
    if group is None:
        group = "YNyn11" if "hv" in earth else "Dyn11"
        assumptions.append(f"{tname}: no vector_group; taken as {group} (assumed)")
    m = _VECTOR_GROUP.fullmatch(group) if isinstance(group, str) else None
    if m is None:
        raise ContractError(f"{where}.vector_group {short(group)} is not a vector group such as 'Dyn11' or 'YNd5' "
                            "(HV D/Y/YN, LV d/y/yn, clock 0-11)")
    out = {}
    for side, code in (("hv", m.group(1)), ("lv", m.group(2))):
        given = earth.get(side)
        if code.upper() == "D":
            if given is not None:
                raise ContractError(f"{where}: earthing_{side} is given, but its winding is a delta ({group})")
            out[side], out[f"{side}_earth"] = "D", None
        elif code.upper() == "Y":
            if given not in (None, "isolated"):
                raise ContractError(f"{where}: earthing_{side} is {given!r}, but the {side.upper()} star's neutral "
                                    f"is not brought out ({group}); write it as {code}n or the earthing as isolated")
            out[side], out[f"{side}_earth"] = "Y", "isolated"
        else:
            out[side], out[f"{side}_earth"] = "Y", given or "solid"
            if given is None:
                assumptions.append(f"{tname}: {side.upper()} neutral earthing not given; taken as solid (assumed)")
    out["clock"] = int(m.group(3))
    return {k: out[k] for k in ("hv", "hv_earth", "lv", "lv_earth", "clock")}


def _empty_compensation():
    return pd.DataFrame(columns=_COMP_COLUMNS).set_index("name")


def _tagged(where, field, spec, rows):
    """``spec[field]`` as a float, after checking its ``{value, source}`` form.
    The value and tag are appended to ``rows``."""
    if field not in spec:
        raise ContractError(f"{where}: missing {field}")
    entry = spec[field]
    if not isinstance(entry, dict) or "value" not in entry or "source" not in entry:
        raise ContractError(f"{where}.{field} must be a mapping with 'value' and 'source', got {short(entry)}")
    if not isinstance(entry["source"], str) or entry["source"] not in SOURCES:
        raise ContractError(f"{where}.{field} has unknown source {short(entry['source'])}; allowed {sorted(SOURCES)}")
    v = entry["value"]
    if not is_finite_number(v):
        raise ContractError(f"{where}.{field} value must be a finite number, got {short(v)}")
    if v < 0 or (v == 0 and field not in _MAY_BE_ZERO):
        raise ContractError(f"{where}.{field} must be {'non-negative' if field in _MAY_BE_ZERO else 'positive'}, got {v}")
    rows.append({"element": where.split(".")[-1], "param": field, "value": float(v), "source": entry["source"]})
    return float(v)


def _fields(where, spec, required, structural=()):
    if not isinstance(spec, dict):
        raise ContractError(f"{where}: expected a mapping, got {type(spec).__name__}")
    unknown = sorted(set(spec) - set(required) - set(structural), key=str)
    if unknown:
        raise ContractError(f"{where}: unknown field(s) {short(unknown)}; allowed {sorted(set(required) | set(structural))}")
    # a number is refused, too: it never equals a link's name
    if not isinstance(spec.get("pypsa_name"), (str, type(None))):
        raise ContractError(f"{clipped(where)}.pypsa_name must be text, the element's name in the project, got a "
                            f"{type(spec['pypsa_name']).__name__}")


def _stands_for(where, spec):
    """``pypsa_names``, when a cable or transformer has it: the two or more
    project links that are this one connection, in place of ``pypsa_name``."""
    if "pypsa_names" not in spec:
        return
    names = spec["pypsa_names"]
    if (not isinstance(names, list) or len(names) < 2 or not all(isinstance(x, str) and x.strip() for x in names)
            or len(set(names)) != len(names)):
        raise ContractError(f"{clipped(where)}.pypsa_names must list the names of two or more different project links")
    if "pypsa_name" in spec:
        raise ContractError(f"{clipped(where)}: give pypsa_name or pypsa_names, not both")


def _share(where, us):
    """A unit's ``pypsa_share``, when it has one: a number in (0, 1]."""
    if PYPSA_SHARE not in us:
        return
    s = us[PYPSA_SHARE]
    if not is_finite_number(s) or not 0 < s <= 1:
        raise ContractError(f"{where}.{PYPSA_SHARE} must be a number in (0, 1], got {short(s)}")


def _motor(where, us, rows):
    """A load's stated motor, or None. The rating and the start method only
    mean something together, and only a drive can be said to feed back."""
    if not any(f in us for f in _MOTOR_FIELDS):
        return None
    from gridspine.static.motor_start import START_METHODS

    method = us.get("start_method")
    if "motor_kw" not in us or method not in START_METHODS:
        raise ContractError(f"{where}: a motor needs both motor_kw and start_method (one of {list(START_METHODS)}), "
                            f"got start_method {method!r}")
    feeds_back = us.get("drive_feeds_back")
    if feeds_back is not None and (method != "vfd" or not isinstance(feeds_back, bool)):
        raise ContractError(f"{where}.drive_feeds_back is true or false, and only for start_method 'vfd', "
                            f"got {feeds_back!r}")
    values = {f: _tagged(where, f, us, rows) if f in us else None for f in _MOTOR_VALUES}
    return {**values, "start_method": method, "drive_feeds_back": feeds_back}


def _shares_sum(units):
    """Where a ``pypsa_name``'s units carry ``pypsa_share``, all do and sum to 1.
    A name shared without any share (a hand-written file master read) is left as it was."""
    groups = {}
    for uname, us in units.items():
        if us.get("pypsa_name"):
            groups.setdefault(us["pypsa_name"], []).append((str(uname), us))
    for pname, members in groups.items():
        if not any(PYPSA_SHARE in us for _, us in members):
            continue
        missing = [u for u, us in members if PYPSA_SHARE not in us]
        if missing:
            raise ContractError(f"units sharing pypsa_name {pname!r}: {missing} carry no {PYPSA_SHARE}; "
                                "each must state its fraction")
        total = math.fsum(float(us[PYPSA_SHARE]) for _, us in members)
        if abs(total - 1.0) > SHARE_TOL:
            raise ContractError(f"units sharing pypsa_name {pname!r}: their {PYPSA_SHARE} sum to {total!r}, not 1")


class LoadKind(NamedTuple):
    """What a load is (one of ``LOAD_KINDS``, None: not stated) and who said so (None: nobody was asked).
    ``contradicts``, only set by a hand-off: the template's kind in the file and the site's kind that differs from it;
    ``kind`` is then None."""

    kind: str | None
    source: str | None
    contradicts: tuple | None = None


def check_load_kind(where, kind, allowed=LOAD_KINDS) -> str:
    """``kind``, refused unless it is one of ``allowed``."""
    if kind not in allowed:
        raise ContractError(f"{where}: unknown load kind {short(kind)}; allowed {list(allowed)}")
    return kind


def _load_kind(where, stated) -> LoadKind:
    """A load's ``load_kind``: ``{value, source}``, or plain text, which is the user's."""
    if not isinstance(stated, dict):
        stated = {"value": stated, "source": "user"}
    if set(stated) != {"value", "source"}:
        got = [short(k) for k in list(stated)[:4]] + ([f"{len(stated) - 4} more"] if len(stated) > 4 else [])
        raise ContractError(f"{where}: needs a value and a source and nothing else, got {', '.join(got) or 'neither'}")
    kind, source = check_load_kind(where, stated["value"], (*LOAD_KINDS, NOT_STATED)), stated["source"]
    if source not in LOAD_KIND_SOURCES:
        raise ContractError(f"{where}: unknown source {short(source)}; allowed {list(LOAD_KIND_SOURCES)}")
    if kind == NOT_STATED and source != "user":
        raise ContractError(f"{where}: only the user can state {NOT_STATED!r}; a template leaves the key out")
    return LoadKind(None if kind == NOT_STATED else kind, source)


def _flags(where, spec):
    """Check the untagged asset flags (``existing``, ``library_id``)."""
    if "existing" in spec and not isinstance(spec["existing"], bool):
        raise ContractError(f"{where}.existing must be true or false, got {short(spec['existing'])}")
    if "library_id" in spec and not (isinstance(spec["library_id"], str) and spec["library_id"]):
        raise ContractError(f"{where}.library_id must be a non-empty string, got {short(spec['library_id'])}")


def _commissioned(where, spec, rows):
    """Check the optional tagged ``commissioning_year`` (plan C14)."""
    if _COMMISSIONED in spec:
        year = _tagged(where, _COMMISSIONED, spec, rows)
        if not float(year).is_integer():
            raise ContractError(f"{where}.{_COMMISSIONED} must be a whole year, got {year}")


def _service_years(where, spec, rows):
    """``(build year, years of life or inf)`` of a branch, or None when the file states none."""
    if BUILD_YEAR not in spec:
        if LIFETIME in spec:
            raise ContractError(f"{where}: {LIFETIME} needs a {BUILD_YEAR}")
        return None
    year = _tagged(where, BUILD_YEAR, spec, rows)
    if not float(year).is_integer():
        raise ContractError(f"{where}.{BUILD_YEAR} must be a whole year, got {year}")
    return int(year), _tagged(where, LIFETIME, spec, rows) if LIFETIME in spec else math.inf


def _whole(where, field, v):
    if not is_finite_number(v) or not isinstance(v, int) or v < 1:
        raise ContractError(f"{where}.{field} must be a whole number of at least 1, got {short(v)}")
    return v


def _bus_kv(where, buses, name):
    if name not in buses:
        raise ContractError(f"{where}: unknown bus {short(name)}; the campus buses are {sorted(buses)}")
    return buses[name]


def _connected_from(start, edges, buses):
    adj = {b: set() for b in buses}
    for a, b, *_ in edges:
        adj[a].add(b)
        adj[b].add(a)
    seen, todo = {start}, deque([start])
    while todo:
        for nxt in adj[todo.popleft()] - seen:
            seen.add(nxt)
            todo.append(nxt)
    return seen


def campus_f_hz(c) -> int:
    """The campus's nominal frequency: ``campus.f_hz``, 50 or 60, 50 when unstated."""
    f_hz = c.get("f_hz", 50)
    if f_hz not in (50, 60):
        raise ContractError(f"campus.f_hz must be 50 or 60, got {short(f_hz)}")
    return f_hz


def build_campus(spec, reader=None) -> Campus:
    """Validate a campus description (the mapping, see the module docstring)
    and build its pandapower net. ``reader`` is the name of a caller
    that knows switches; for any other a campus with switches is refused."""
    refuse_switches(spec, reader)
    if not isinstance(spec, dict) or not isinstance(spec.get("campus"), dict):
        raise ContractError("a campus description needs a top-level 'campus' mapping")
    c = spec["campus"]
    unknown = sorted(set(c) - _TOP, key=str)
    if unknown:
        raise ContractError(f"campus: unknown key(s) {short(unknown)}; allowed {sorted(_TOP)}")
    for key in ("pcc", "units"):
        if key not in c:
            raise ContractError(f"campus: missing {key!r}")
    name = text_name("campus", "name", c.get("name") or "CAMPUS")
    vendor_models = check_vendor_models(c.get("vendor_models"), VENDOR_MODEL_KINDS)
    f_hz = campus_f_hz(c)
    rows = []

    # buses: the PCC first, then the rest in file order
    pcc = c["pcc"]
    _fields("pcc", pcc, _PCC_FIELDS + _PCC_OPTIONAL, ("bus", "vn_kv", "pypsa_name", "tie_normally_open", "plant"))
    tie_open = pcc.get("tie_normally_open", False)
    if not isinstance(tie_open, bool):
        raise ContractError(f"pcc.tie_normally_open must be true or false, got {short(tie_open)}")
    if tie_open and "p_connection_mw" not in pcc:
        raise ContractError("pcc.tie_normally_open needs pcc.p_connection_mw, the tie's rating the "
                            "grid-connected checks are made at")
    if "bus" not in pcc or "vn_kv" not in pcc:
        raise ContractError("pcc: needs 'bus' and 'vn_kv'")
    try:
        pcc_kv = float(pcc["vn_kv"])
    except (TypeError, ValueError, OverflowError) as exc:
        raise ContractError(f"pcc.vn_kv must be a number, got {short(pcc['vn_kv'])}") from exc
    if not is_finite_number(pcc_kv) or pcc_kv <= 0:
        raise ContractError(f"pcc.vn_kv must be positive and finite, got {pcc_kv}")
    buses = {text_name("pcc", "bus", pcc["bus"]): pcc_kv}
    for key in ("buses", "transformers", "cables", "units"):
        if not isinstance(c.get(key) or {}, dict):
            raise ContractError(f"campus.{key} must be a mapping, got {type(c[key]).__name__}")
    for b, bspec in (c.get("buses") or {}).items():
        _fields(f"buses.{b}", bspec, _BUS_OPTIONAL, ("vn_kv", "pypsa_name"))
        if str(b) in buses:
            raise ContractError(f"buses: duplicate bus {b!r}")
        try:
            vn = float(bspec["vn_kv"])
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise ContractError(f"buses.{b}: needs a numeric vn_kv") from exc
        if not is_finite_number(vn) or vn <= 0:
            raise ContractError(f"buses.{b}: vn_kv must be positive and finite, got {vn}")
        buses[str(b)] = vn
        for f in _BUS_OPTIONAL:
            if f in bspec:
                _tagged(f"buses.{b}", f, bspec, rows)

    trafos, cables, units = c.get("transformers") or {}, c.get("cables") or {}, c["units"] or {}
    if not units:
        raise ContractError("campus.units: needs at least one unit")
    comps = c.get("compensation") or []
    if not isinstance(comps, list):
        raise ContractError(f"campus.compensation must be a list of entries, got {type(comps).__name__}")
    for i, cs in enumerate(comps):
        if not isinstance(cs, dict) or not isinstance(cs.get("name"), str) or not cs["name"]:
            raise ContractError(f"compensation[{i}]: needs a mapping with a string 'name'")
    ets = c.get("earthing_transformers") or {}
    if not isinstance(ets, dict):
        raise ContractError(f"campus.earthing_transformers must be a mapping, got {type(ets).__name__}")
    scaps = c.get("series_capacitors") or {}
    if not isinstance(scaps, dict):
        raise ContractError(f"campus.series_capacitors must be a mapping, got {type(scaps).__name__}")
    element_names = [GRID_NAME, *map(str, trafos), *map(str, cables), *map(str, units),
                     *(str(cs["name"]) for cs in comps), *map(str, ets), *map(str, scaps)]
    dup = sorted({n for n in element_names if element_names.count(n) > 1})
    if dup:
        raise ContractError(f"campus: duplicate element name(s) {dup}; transformer, cable and unit names share one namespace")
    validate_canonical(pd.Series(list(buses)), pd.Series(element_names))
    branches = {*map(str, trafos), *map(str, cables)}
    switching = check_switching(c.get("switches"), c.get("interlocks"), buses=buses, branches=branches,
                                others=set(element_names) - branches, campus_name=name)

    pcc_bus = str(pcc["bus"])
    pv = {f: _tagged(f"pcc.{pcc_bus}", f, pcc, rows) for f in _PCC_FIELDS}
    for f in _PCC_OPTIONAL:
        if f in pcc:
            _tagged(f"pcc.{pcc_bus}", f, pcc, rows)
    if pv["sk_min_mva"] > pv["sk_max_mva"]:
        raise ContractError(f"pcc: sk_min_mva ({pv['sk_min_mva']}) is above sk_max_mva ({pv['sk_max_mva']})")
    if ("sk_normal_mva" in pcc) != ("rx_normal" in pcc):
        raise ContractError("pcc: sk_normal_mva and rx_normal (the normal short-circuit case) come together")
    if "sk_normal_mva" in pcc and not (pv["sk_min_mva"] <= pcc["sk_normal_mva"]["value"] <= pv["sk_max_mva"]):
        raise ContractError(f"pcc: sk_normal_mva ({pcc['sk_normal_mva']['value']}) is outside "
                            f"sk_min_mva..sk_max_mva ({pv['sk_min_mva']}..{pv['sk_max_mva']})")

    net = pp.create_empty_network(sn_mva=NET_BASE_MVA, f_hz=float(f_hz), name=name)
    idx = {b: pp.create_bus(net, vn_kv=kv, name=b) for b, kv in buses.items()}
    pp.create_ext_grid(net, idx[pcc_bus], vm_pu=pv["vm_pu"], s_sc_max_mva=pv["sk_max_mva"],
                       s_sc_min_mva=pv["sk_min_mva"], rx_max=pv["rx_max"], rx_min=pv["rx_min"],
                       name=GRID_NAME)

    edges, earthing, windings, assumptions, taps, branch_years = [], {}, {}, [], {}, {}
    for tname, ts in trafos.items():
        where = f"transformers.{tname}"
        _fields(where, ts, _TRAFO_FIELDS,
                ("hv_bus", "lv_bus", "pypsa_name", "pypsa_names", "vector_group", "tap", *_ASSET_FLAGS, _COMMISSIONED,
                 BUILD_YEAR, LIFETIME,
                 *(f for pair in _TRAFO_EARTHING.values() for f in pair)))
        _stands_for(where, ts)
        _flags(where, ts)
        _commissioned(where, ts, rows)
        branch_years[str(tname)] = _service_years(where, ts, rows)
        hv, lv = (text_name(where, f, ts.get(f)) for f in ("hv_bus", "lv_bus"))
        if hv == lv:
            raise ContractError(f"{where}: hv_bus and lv_bus are the same bus {hv!r}")
        hv_kv, lv_kv = _bus_kv(where, buses, hv), _bus_kv(where, buses, lv)
        v = {f: _tagged(where, f, ts, rows) for f in _TRAFO_FIELDS}
        for field, bus_kv in (("vn_hv_kv", hv_kv), ("vn_lv_kv", lv_kv)):
            if abs(v[field] - bus_kv) > WINDING_TOLERANCE * bus_kv:
                raise ContractError(
                    f"{where}.{field} = {v[field]} kV is more than {WINDING_TOLERANCE:.0%} off its bus's {bus_kv} kV"
                )
        if not v["vn_hv_kv"] > v["vn_lv_kv"]:
            raise ContractError(f"{where}: vn_hv_kv must be above vn_lv_kv")
        if not v["vkr_percent"] < v["vk_percent"]:
            raise ContractError(f"{where}: vkr_percent ({v['vkr_percent']}) must be below vk_percent ({v['vk_percent']})")
        tap_kw = {}
        if "tap" in ts:
            def tagged(w, f, spec, tname=str(tname)):
                x = _tagged(w, f, spec, [])
                rows.append({"element": tname, "param": f"tap.{f}", "value": x, "source": spec[f]["source"]})
                return x
            tp = taps[str(tname)] = check_tap(f"{where}.tap", ts["tap"], tagged, with_pos=True)
            tap_kw = {"tap_side": tp["side"], "tap_neutral": tp["neutral"], "tap_min": tp["min"], "tap_max": tp["max"],
                      "tap_step_percent": tp["step_percent"], "tap_pos": tp["pos"], "tap_changer_type": "Ratio"}
        pp.create_transformer_from_parameters(
            net, idx[hv], idx[lv], sn_mva=v["sn_mva"], vn_hv_kv=v["vn_hv_kv"], vn_lv_kv=v["vn_lv_kv"],
            vkr_percent=v["vkr_percent"], vk_percent=v["vk_percent"], pfe_kw=v["pfe_kw"],
            i0_percent=v["i0_percent"], name=str(tname), **tap_kw)
        edges.append((hv, lv, str(tname)))
        for side, (field, r_field) in _TRAFO_EARTHING.items():
            if field not in ts:
                if r_field in ts:
                    raise ContractError(f"{where}.{r_field} is given without {field}")
                continue
            kind = ts[field]
            if kind not in EARTHINGS:
                raise ContractError(f"{where}.{field} is {short(kind)}; allowed {list(EARTHINGS)}")
            if (kind == "resistance") != (r_field in ts):
                raise ContractError(f"{where}: {r_field} is needed with resistance earthing, and only then")
            if r_field in ts:
                _tagged(where, r_field, ts, rows)
            earthing.setdefault(str(tname), {})[side] = kind
        windings[str(tname)] = _windings(where, str(tname), ts, earthing.get(str(tname), {}), assumptions)

    for cname, cs in cables.items():
        where = f"cables.{cname}"
        _fields(where, cs, _CABLE_FIELDS, ("from_bus", "to_bus", "pypsa_name", "pypsa_names", "parallel", *_CABLE_ZERO,
                                           *_ASSET_FLAGS, _COMMISSIONED, BUILD_YEAR, LIFETIME, "r_basis",
                                           R_OPERATING))
        _stands_for(where, cs)
        _flags(where, cs)
        _commissioned(where, cs, rows)
        branch_years[str(cname)] = _service_years(where, cs, rows)
        parallel = _whole(where, "parallel", cs["parallel"]) if "parallel" in cs else 1
        a, b = (text_name(where, f, cs.get(f)) for f in ("from_bus", "to_bus"))
        if a == b:
            raise ContractError(f"{where}: from_bus and to_bus are the same bus {a!r}")
        if _bus_kv(where, buses, a) != _bus_kv(where, buses, b):
            raise ContractError(f"{where}: connects buses of different nominal voltages ({buses[a]} and {buses[b]} kV)")
        v = {f: _tagged(where, f, cs, rows) for f in _CABLE_FIELDS}
        for f in _CABLE_ZERO:
            if f in cs:
                _tagged(where, f, cs, rows)
        r20 = r_lf = v["r_ohm_per_km"]
        if "r_basis" in cs and R_OPERATING in cs:
            raise ContractError(f"{where}: give r_basis or {R_OPERATING}, not both")
        if "r_basis" in cs:              # LG-05: a library cable's 20 degC DC R; load flow and losses run hot and AC
            r_lf = operating_r(r20, check_basis(f"{where}.r_basis", cs["r_basis"]), f_hz)
        elif R_OPERATING in cs:
            r_lf = _tagged(where, R_OPERATING, cs, rows)   # _tagged refuses a value not > 0
        pp.create_line_from_parameters(
            net, idx[a], idx[b], length_km=v["length_km"], r_ohm_per_km=r_lf,
            x_ohm_per_km=v["x_ohm_per_km"], c_nf_per_km=v["c_nf_per_km"], max_i_ka=v["max_i_ka"],
            endtemp_degree=FH.THETA_START_C, parallel=parallel, name=str(cname), r20_ohm_per_km=r20)
        edges.append((a, b, str(cname)))

    et_rows = []
    for ename, es in ets.items():
        where = f"earthing_transformers.{ename}"
        _fields(where, es, ("x0_ohm", "r_n_ohm"), ("bus",))
        bus = text_name(where, "bus", es.get("bus"))
        _bus_kv(where, buses, bus)
        et_rows.append({"name": str(ename), "bus": bus, "x0_ohm": _tagged(where, "x0_ohm", es, rows),
                        "r_n_ohm": _tagged(where, "r_n_ohm", es, rows) if "r_n_ohm" in es else math.nan})
    earthing_transformers = (pd.DataFrame(et_rows, columns=["name", *_ET_COLUMNS]).set_index("name") if et_rows
                             else _empty_earthing_transformers())

    series_capacitors = _series_capacitors(scaps, buses, idx, net, rows, edges)
    for sname, row in switching.switches.items():
        for contact, a, b, closing in contacts(sname, row):
            pp.create_switch(net, idx[a], idx[b], et="b", closed=row["normal_position"] == closing, name=contact)
            edges.append((a, b, sname, closing))
        rows.extend({"element": sname, "param": f, "value": v["value"], "source": v["source"]}
                    for f, v in row.items() if isinstance(v, dict))
    reachable = _connected_from(pcc_bus, edges, buses)
    stranded = sorted(set(buses) - reachable)
    if stranded:
        raise ContractError(f"campus: bus(es) {stranded} are not connected to the PCC {pcc_bus!r}")
    unfed = unfed_buses(switching, pcc_bus, edges, buses)
    if unfed:
        raise ContractError(f"campus: bus(es) {unfed} are not connected to the PCC {pcc_bus!r} in any position "
                            "the switches and interlocks allow")

    unit_rows, reg_rows, island_units = [], [{"unit_id": GRID_NAME, "bus": pcc_bus, "kind": "ext_grid"}], {}
    motors, motor_totals = {}, {}
    torsional_modes, torsional_mode_sources = {}, {}
    torsional_modes, torsional_mode_sources, load_interruption, load_kinds = {}, {}, {}, {}
    for uname, us in units.items():
        where = f"units.{uname}"
        if not isinstance(us, dict):
            raise ContractError(f"{where}: expected a mapping, got {type(us).__name__}")
        kind = us.get("kind")
        if kind not in UNIT_KINDS:
            raise ContractError(f"{where}: unknown kind {short(kind)}; allowed {list(UNIT_KINDS)}")
        required = _UNIT_FIELDS[kind]
        if LOAD_KIND in us and kind != "load":
            raise ContractError(f"{where}.{LOAD_KIND}: only a load has a load kind; this is a {kind}")
        _fields(where, us, required,
                ("kind", "bus", "pypsa_name", PYPSA_SHARE, "island", *INTERRUPTION_FIELDS.get(kind, ()),
                 *((TORSIONAL_MODES_KEY,) if kind == "genset" else ()),
                 *((*_MOTOR_FIELDS, "motors_total_kw", LOAD_KIND) if kind == "load" else ())))
        _share(where, us)
        if LOAD_KIND in us:
            load_kinds[str(uname)] = _load_kind(f"{where}.{LOAD_KIND}", us[LOAD_KIND])
        bus = text_name(where, "bus", us.get("bus"))
        _bus_kv(where, buses, bus)
        v = {f: _tagged(where, f, us, rows) for f in required}
        uname = str(uname)
        row = {"unit_id": uname, "kind": kind, "bus": bus, "p_mw": v["p_mw"],
               "s_mva": v.get("s_mva", math.nan), "e_mwh": v.get("e_mwh", math.nan),
               "pf": v.get("pf", math.nan), "pypsa_name": us.get("pypsa_name")}
        if kind == "load":
            if not 0 < v["pf"] <= 1:
                raise ContractError(f"{where}.pf must be in (0, 1], got {v['pf']}")
            pp.create_load(net, idx[bus], p_mw=v["p_mw"], q_mvar=v["p_mw"] * math.tan(math.acos(v["pf"])), name=uname)
            motor = _motor(where, us, rows)
            if motor:
                motors[uname] = motor
            if "motors_total_kw" in us:
                motor_totals[uname] = _tagged(where, "motors_total_kw", us, rows)
                if motor and motor_totals[uname] < motor["motor_kw"]:
                    raise ContractError(f"{where}: motors_total_kw ({motor_totals[uname]:g}) is below its largest motor, "
                                        f"motor_kw ({motor['motor_kw']:g})")
        else:
            if v["s_mva"] < v["p_mw"]:
                raise ContractError(f"{where}: s_mva ({v['s_mva']}) is below p_mw ({v['p_mw']}); the inverter or machine cannot carry its own rating")
            k = {"genset": lambda: 1.0 / v["xd_pp"], "ups": lambda: UPS_K}.get(kind, lambda: v["k_sc"])()
            pp.create_sgen(net, idx[bus], p_mw=0.0 if kind in ("bess", "ups") else v["p_mw"], q_mvar=0.0,
                           sn_mva=v["s_mva"], name=uname, k=k, rx=UPS_RX if kind == "ups" else v["rx_sc"],
                           generator_type="current_source")
            reg_rows.append({"unit_id": uname, "bus": bus, "kind": REGISTRY_KIND[kind]})
        unit_rows.append(row)
        if TORSIONAL_MODES_KEY in us:
            modes = check_torsional_modes(where, us[TORSIONAL_MODES_KEY], f_hz, SOURCES)
            torsional_modes[uname] = [f for f, _ in modes]
            torsional_mode_sources[uname] = [src for _, src in modes]
            rows.extend({"element": uname, "param": "torsional_mode_hz", "value": f, "source": src} for f, src in modes)
        if "island" in us:
            block = validate_unit_island(f"{where}.island", kind, us["island"])
            island_units[uname] = block
            for f, val in block["values"].items():
                if not isinstance(val, list):
                    rows.append({"element": uname, "param": f, "value": float(val), "source": block["sources"][f]})
        elif kind == "ups":
            raise ContractError(f"{where}: a ups needs its island block, which names the loads it protects (it_load)")
        if kind in INTERRUPTION_FIELDS:
            fields = load_interruption[uname] = check_load_interruption(where, kind, us,
                                                                        island_units.get(uname, {}).get("control"))
            rows.extend({"element": uname, "param": f, "value": v["value"], "source": v["source"]}
                        for f, v in fields.items() if isinstance(v, dict))

    _shares_sum(units)

    comp_rows = []
    for cs in comps:
        cname = str(cs["name"])
        where = f"compensation.{cname}"
        kind = cs.get("kind")
        if kind not in COMP_KINDS:
            raise ContractError(f"{where}: unknown kind {short(kind)}; allowed {list(COMP_KINDS)}")
        _fields(where, cs, ("q_mvar", "steps") if kind == "capacitor_bank" else ("q_mvar",),
                (*_COMP_STRUCTURAL, _COMMISSIONED))
        bus = text_name(where, "bus", cs.get("bus"))
        _bus_kv(where, buses, bus)
        _flags(where, cs)
        _commissioned(where, cs, rows)
        q = _tagged(where, "q_mvar", cs, rows)
        steps = _whole(where, "steps", cs.get("steps")) if kind == "capacitor_bank" else 1
        if kind == "statcom":
            pp.create_sgen(net, idx[bus], p_mw=0.0, q_mvar=0.0, sn_mva=q, name=cname, k=STATCOM_K, rx=STATCOM_RX,
                           generator_type="current_source", controllable=True, max_q_mvar=q, min_q_mvar=-q)
        else:
            sign = -1.0 if kind == "capacitor_bank" else 1.0       # pandapower shunt: load convention
            pp.create_shunt(net, idx[bus], q_mvar=sign * q / steps, p_mw=0.0, step=0, max_step=steps, name=cname)
        comp_rows.append({"name": cname, "kind": kind, "bus": bus, "q_mvar": q, "steps": steps,
                          "library_id": cs.get("library_id"), "pypsa_name": cs.get("pypsa_name")})
    compensation = (pd.DataFrame(comp_rows, columns=_COMP_COLUMNS).set_index("name") if comp_rows
                    else _empty_compensation())

    units_df = pd.DataFrame(unit_rows).set_index("unit_id")
    registry = pd.DataFrame(reg_rows).set_index("unit_id")
    island = {"units": island_units, "requirements": _island_requirements(c, units_df, island_units, rows)}
    relays = _relays(c, buses, trafos, cables, rows)
    params = pd.DataFrame(rows, columns=["element", "param", "value", "source"])
    campus = Campus(name=name, net=net, units=units_df, params=params, registry=registry, compensation=compensation,
                  island=island, earthing=earthing, relays=relays, windings=windings,
                  earthing_transformers=earthing_transformers, assumptions=assumptions, taps=taps,
                  tie_normally_open=tie_open, vendor_models=vendor_models,
                  series_capacitors=series_capacitors, motors=motors, motor_totals=motor_totals,
                  torsional_modes=torsional_modes,
                  torsional_mode_sources=torsional_mode_sources, load_kinds=load_kinds, switches=switching.switches,
                  interlocks=switching.interlocks, branches=switching.branches, load_interruption=load_interruption,
                  branch_years={b: y for b, y in branch_years.items() if y})
    if "plant" in pcc:
        campus.plant = _plant(campus, pcc["plant"], pcc_bus)
    return campus


_PLANT_FIELDS = ("unit", "transformer")


def _plant(campus, spec, pcc_bus):
    """
    ``pcc.plant`` (GC-04e) as a ``psse_pack.Plant``: the declared unit, which
    must be a grid-following converter (``psse_pack.grid_following``, the pack's
    own rule), on the declared transformer, which must touch the PCC bus (the
    PoC, the branch's grid end). A single aggregated unit only: a detailed
    plant's ``members`` (GC-04b) is refused. The handoff imports are local by
    layering: ``handoff`` imports ``ingest`` (``emt_workbook`` reads this
    module), so only this declaration reaches up, at call time.
    """
    from gridspine.handoff.dyr_writer import PocBranch
    from gridspine.handoff.psse_pack import Plant, grid_following

    where = "campus.pcc.plant"
    if isinstance(spec, dict) and "members" in spec:
        raise ContractError(f"{where}.members: a single aggregated plant unit only; a detailed plant's "
                            "members cannot be declared yet")
    _fields(where, spec, (), _PLANT_FIELDS)
    for f in _PLANT_FIELDS:
        if not isinstance(spec.get(f), (str, int)) or isinstance(spec.get(f), bool) or spec[f] == "":
            raise ContractError(f"{where}.{f}: needs a {'unit id' if f == 'unit' else 'transformer name'}, "
                                f"got {short(spec.get(f))}")
    unit, trafo = str(spec["unit"]), str(spec["transformer"])
    if unit not in campus.units.index:
        raise ContractError(f"{where}.unit: {short(unit)} is not a unit of this campus")
    if not grid_following(campus, unit):
        raise ContractError(f"{where}.unit: {short(unit)} is not a grid-following converter "
                            "(a genset, a UPS or a grid-forming converter takes no REPCA1)")
    net = campus.net
    rows = net.trafo.index[net.trafo["name"].astype(str) == trafo]
    if len(rows) != 1:
        raise ContractError(f"{where}.transformer: {short(trafo)} is not a transformer of this campus")
    element = int(rows[0])
    grid_bus = int(net.bus.index[net.bus["name"] == pcc_bus][0])
    if grid_bus not in (net.trafo.at[element, "hv_bus"], net.trafo.at[element, "lv_bus"]):
        raise ContractError(f"{where}.transformer: {short(trafo)} does not touch the PCC bus {pcc_bus!r}")
    return Plant(unit, PocBranch("trafo", element, grid_bus))


def _island_requirements(c, units_df, island_units, rows):
    """The campus-level island requirements, validated and cross-checked
    against the units, or None when the campus has none. The UPS and
    redundancy checks run whenever there are island blocks."""
    kinds = {uid: {"kind": k} for uid, k in units_df["kind"].items()}
    every = {**kinds, **island_units}
    req = None
    if "island" in c:
        req = validate_requirements(c["island"], "campus.island")
        for f, val in req["values"].items():
            if not isinstance(val, list):
                rows.append({"element": "island", "param": f, "value": float(val), "source": req["sources"][f]})
        for name, lim in req["frequency_limits"].items():
            for f, val in lim["values"].items():
                rows.append({"element": f"island.{name}", "param": f, "value": val, "source": lim["sources"][f]})
        check_cross(every, req, "campus")
        critical = [uid for uid, b in island_units.items() if b["kind"] == "load" and b["critical"]]
        check_island({"requirements": req}, float(units_df.loc[critical, "p_mw"].sum()) if critical else 0.0)
    elif island_units:
        dummy = {"values": {"genset_redundancy_n": 0}, "ride_through_storage": []}
        check_cross(every, dummy, "campus")
    return req


def load_campus(path) -> Campus:
    """``build_campus`` from a YAML file. A missing file is an error."""
    path = Path(path)
    if not path.is_file():
        raise ContractError(f"campus file not found: {path}")
    return build_campus(load_yaml(path.read_bytes()))
