// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
/** Why the grid study chose an hour: gridspine's reasons (`ranking/campus.py`) in words. */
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
}

/** The words for a reason; one this list doesn't know stays as it is. */
export function criticalHourWords(reason: string): string {
  const group = /^max_trafo_(.+)_mw$/.exec(reason)
  return group ? `most power through “${group[1]}”` : REASON_WORDS[reason] ?? reason
}
