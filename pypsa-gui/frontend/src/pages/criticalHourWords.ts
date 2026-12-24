// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
/** Why the grid study checked an hour in full: gridspine's reasons (`ranking/campus.py`, `static/campus_hours.py`) in words. */
const REASON_WORDS: Record<string, string> = {
  max_no_supply_mw: 'most power without supply',
  max_import_mw: 'highest import',
  max_export_mw: 'highest export',
  max_consumption_mw: 'highest consumption (with battery charging)',
  max_renewable_mw: 'most wind and solar',
  max_island_dp_up: 'most import lost when islanding',
  max_island_dp_down: 'most export lost when islanding',
  min_island_inertia: 'least inertia in island operation',
  min_gfm_headroom: 'least grid-forming reserve in island operation',
  max_island_load: 'highest critical load in island operation',
  max_gfl_share: 'highest share of grid-following wind and solar',
  min_stored_energy: 'least stored energy when islanding',
  max_reactive_draw: 'most reactive power drawn',
  max_reactive_feed: 'most reactive power fed in',
  max_inverter_reactive: 'most reactive power from the site’s inverters',
  outside_grid_code_power_range: 'outside the grid code’s power range',
  max_voltage: 'highest voltage',
  min_voltage: 'lowest voltage',
  max_loading: 'highest loading',
  max_losses: 'highest losses',
  no_load_flow_solution: 'no load-flow solution',
}

/** The words for a reason; one this list doesn't know stays as it is. */
export function criticalHourWords(reason: string): string {
  const group = /^max_trafo_(.+)_mw$/.exec(reason)
  return group ? `most power through “${group[1]}”` : REASON_WORDS[reason] ?? reason
}
