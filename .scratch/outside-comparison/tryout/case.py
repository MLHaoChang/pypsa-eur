"""Try-out case: an island feeder, six hours. Made-up round figures, to show the way, not a validation site."""

HOURS = 6
WEIGHT = 8760 / HOURS  # hours of the year that each hour stands for
LOAD_MW = [0.40, 0.40, 0.60, 0.90, 0.80, 0.50]
PV_PU = [0.00, 0.30, 0.80, 0.60, 0.10, 0.00]

RATE, YEARS = 0.08, 20
CAPEX = {"pv": 800_000, "diesel": 500_000, "battery": 300_000}  # EUR per MW
FUEL = 90.0  # EUR per MWh of diesel output
PV_MAX_MW = 1.6  # room for panels
MAX_MW = 10.0  # ceiling on every build size: the app refuses an unlimited one; none reaches it
BATTERY_HOURS, BATTERY_ETA = 4.0, 0.95  # hours of storage; efficiency each way

# Feeder for the load flow: diesel busbar (slack, 1.0 pu) -> line -> load, PV and battery.
KV, KM, R_OHM_KM, X_OHM_KM, POWER_FACTOR = 11.0, 10.0, 0.40, 0.35, 0.95

# Allowed differences, fixed before the app was run on this case.
TOL = {
    "cost_rel": 1e-6,   # both sides solve the same linear programme to optimality
    "size_mw": 1e-4,    # 0.1 kW
    "npv_rel": 1e-6,    # the same sum of the same cash flows
    "v_pu": 1e-5,       # both power flows iterate to a mismatch far below this
    "loss_kw": 0.01,
    "slack_kw": 0.01,
}
