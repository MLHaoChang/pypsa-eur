// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
//
// SPDX-License-Identifier: MIT
// E4-11: a goal in h/yr holds in every period of a staged plan. The verdict comes from the worst period, so the
// figures beside a verdict are that period's, never the average over all years.
import type { EhStage } from '../api/simulation'

/** The hours per year a verdict is about: the worst period's, or the plan's when it has one period. */
export function judgedLole(
  worst: EhStage | null | undefined, average: number | null | undefined,
): number | null {
  return worst?.lole_h_per_year ?? average ?? null
}

/** " in the 2035 period", or nothing for a plan with one period. */
export const inPeriod = (worst: EhStage | null | undefined): string =>
  worst ? ` in the ${worst.period} period` : ''
