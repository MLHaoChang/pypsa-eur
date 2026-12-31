// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { expect, it } from 'vitest'
import type { CalculationField } from './calcSettings'

const calculationSettings = {
  solver_name: 'Solver and its limits',
  presolve_enabled: 'Solver and its limits',
  user_objective_scale: 'Solver and its limits',
  auto_objective_scale: 'Solver and its limits',
  solve_strategy: 'Years and hours in windows',
  rolling_horizon: 'Hours in windows',
  rolling_overlap: 'Hours in windows',
  lf_aggregate_future: 'Years',
  lf_k_periods: 'Sample weeks of the look ahead',
  lf_period_length_h: 'Sample weeks of the look ahead',
  lf_cluster_method: 'Sample weeks of the look ahead',
  lf_include_extreme: 'Sample weeks of the look ahead',
  transmission_losses: 'Transmission losses',
  mip_gap: 'Accuracy',
  mip_time_limit_s: 'On and off limits',
  ac_pf_slack_bus: 'Load flow settings',
  ac_pf_x_tol: 'Load flow settings',
} satisfies Record<CalculationField, string>

const otherLocations = {
  'What is calculated (through the existing scope editor)': ['run_ac_pf_after_lopf'],
  'Demand and growth': [
    'dsr_price_eur_per_mwh', 'dsr_share_of_load', 'dsr_buses', 'load_scalers_by_carrier',
    'load_growth_pct_per_year', 'load_growth_base_year',
  ],
  'Goals and reliability': [
    'voll', 'ens_cap_permyriad', 'ens_zone_cap_multiple', 'target_lole_h', 'mc_draws', 'site_archetype',
    'reserve_margin', 'min_renewable_fraction', 'min_cfe_share', 'reserve_share_load',
    'reserve_share_pv', 'reserve_share_wind', 'scuc', 'scuc_contingencies', 'scuc_response_min', 'design_goal',
  ],
  'Outages and maintenance': ['contingency_scenarios'],
  'Technical limits': [
    'island_constraints', 'sclopf', 'sclopf_include_all_lines', 'sclopf_include_all_transformers',
    'sclopf_voltage_threshold_kv', 'sclopf_extra_lines', 'sclopf_extra_transformers', 'sclopf_scope',
  ],
  CO2: ['co2_price', 'co2_price_per_period', 'co2_price_pays_removal', 'co2_limit_t_per_yr'],
  Money: ['discount_rate', 'inflation_rate', 'annuity_rate_basis', 'default_lifetime',
    'auto_discount_periods', 'capex_budget_per_period', 'finance', 'business_case'],
  'Prices and contracts': ['commercial'],
  'Capacity sizing': ['fixed_sizes'],
  'No screen today (legacy settings or derived; Model Horizon owns the current years)': [
    'mode', 'multi_investment_periods', 'investment_periods', 'load_scalers', 'load_scalers_derived',
  ],
  'No screen today (unit and reserve settings)': [
    'firm_power_k', 'firm_power_availability_target', 'firm_power_bess_duration_h', 'firm_power_unit_mw',
    'reserve_fast_share', 'reserve_fast_response_s', 'reserve_fast_duration_min',
    'reserve_spinning_response_min', 'reserve_spinning_duration_min', 'prm_peak_hours',
    'prm_storage_duration_h', 'process_uc', 'envelope_floors',
  ],
  'No screen today (stored sample-day settings preserved)': ['lf_time_base', 'lf_linkage', 'lf_day_selection'],
  'No control on this page (power-user option store and own code)': ['solver_options', 'extra_functionality_code'],
}

it('gives every SolverConfigSchema field one recorded home', () => {
  const path = resolve(__dirname, '../../../../backend/models/schemas.py')
  const schema = readFileSync(path, 'utf8').split('class SolverConfigSchema(BaseModel):')[1].split(/^class /m)[0]
  const declared = [...schema.matchAll(/^ {4}([a-z][a-z_0-9]*): /gm)].map(match => match[1])
  const inventoried = [...Object.keys(calculationSettings), ...Object.values(otherLocations).flat()]
  expect(inventoried.sort()).toEqual(declared.sort())
})
