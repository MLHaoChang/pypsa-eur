# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
IEC 60909-0's voltage factor c, in one place for every short-circuit study:
the pandapower route (``calc_sc``) and the sequence networks (``c_factor``).

Low voltage is up to and including 1 kV (IEC 60038). pandapower draws the
line below 1 kV, so ``calc_sc`` hands it a bus of exactly 1 kV as low voltage.
Its minimum there is 0.95, the value before the 2016 edition and still that of
the 6 % tolerance; ``calc_sc`` puts ``C_LV`` in its place.
"""

#: c by voltage level: low voltage at the 10 % tolerance, and above 1 kV.
C_LV = {"max": 1.1, "min": 0.90}
C_HV = {"max": 1.1, "min": 1.0}
#: The highest nominal voltage that counts as low, kV.
LV_KV = 1.0

LEDGER = (
    "voltage factor c (IEC 60909-0:2016, Table 1): 1.1 maximum; minimum 1.0 above 1 kV and 0.90 up to and including "
    "1 kV. Voltage tolerance at low voltage: 10 % (assumed). Editions before 2016 gave 0.95 there. Read in published "
    "descriptions of the table, not in the standard itself",
)


def c_factor(vn_kv, case):
    """
    The voltage factor of a fault at a bus of ``vn_kv`` in ``case``
    (``max`` or ``min``). The maximum is the same at every
    voltage, so ``vn_kv`` may be None there; a minimum needs it.
    """
    if case == "max":
        return C_HV["max"]
    return (C_LV if vn_kv <= LV_KV else C_HV)[case]


#: Marks a net whose calculation takes ``C_LV``; any other net keeps pandapower's.
_MARK = "_gridspine_c_lv"


def _teach_pandapower():
    """
    Let pandapower give a marked net's low-voltage buses ``C_LV["min"]``.

    It does so where pandapower writes c per bus, so that a grid's impedance,
    the currents of every fault type and the branches all follow. A net
    without the mark is calculated as before; doing this twice changes nothing.
    """
    from pandapower import build_bus
    from pandapower.pypower.idx_bus import BASE_KV
    from pandapower.pypower.idx_bus_sc import C_MIN

    theirs = build_bus._add_c_to_ppc
    if hasattr(theirs, _MARK):
        return

    def with_c_lv(net, ppc):
        theirs(net, ppc)
        if _MARK in net:
            ppc["bus"][ppc["bus"][:, BASE_KV] < LV_KV, C_MIN] = C_LV["min"]

    setattr(with_c_lv, _MARK, True)
    build_bus._add_c_to_ppc = with_c_lv


def calc_sc(net, **kwargs):
    """
    Pandapower's ``calc_sc`` with this module's factors: a bus of exactly
    1 kV counts as low voltage, and the minimum there is ``C_LV``. ``net``'s
    own voltages are as before when it returns.
    """
    import pandapower.shortcircuit as sc  # ``c_factor`` alone needs no pandapower

    _teach_pandapower()
    vn = net.bus["vn_kv"].copy()
    net.bus["vn_kv"] = vn.where(vn != LV_KV, LV_KV * (1.0 - 1e-9))
    net[_MARK] = True
    try:
        sc.calc_sc(net, **kwargs)
    finally:
        net.bus["vn_kv"] = vn
        del net[_MARK]
