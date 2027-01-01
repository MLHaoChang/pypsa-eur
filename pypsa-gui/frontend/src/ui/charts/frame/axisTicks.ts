// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT

/** Round ticks extending to both sides of the data; count is a target, not a limit. */
export function axisTicks(min: number, max: number, count: number): number[] {
  if (!Number.isFinite(min) || !Number.isFinite(max) || min > max) return []
  if (min === max) return [min || 0]

  const endpoints = min < 0 && max > 0 ? [min, 0, max] : [min, max]
  const intervals = Number.isFinite(count) ? Math.min(999, Math.max(1, Math.trunc(count) - 1)) : 4
  const span = max - min
  const target = Number.isFinite(span) ? span / intervals : max / intervals - min / intervals
  if (!(target > 0) || !Number.isFinite(target)) return endpoints

  const exponent = Math.floor(Math.log10(target))
  const factor = [1, 2, 2.5, 5, 10].find(n => Number(`${n}e${exponent}`) >= target)
  if (factor === undefined) return endpoints
  const step = Number(`${factor}e${exponent}`)
  if (!step || !Number.isFinite(step)) return endpoints

  const start = Math.floor(min / step)
  const end = Math.ceil(max / step)
  const ticks = new Set<number>()
  for (let offset = 0; offset <= end - start; offset += 1) {
    const index = start + offset
    const mantissa = index * factor
    const tick = Number.isSafeInteger(index) && Math.abs(mantissa) < 1e21
      ? Number(`${mantissa}e${exponent}`) : index * step
    if (Number.isFinite(tick)) ticks.add(tick || 0)
  }
  const result = [...ticks]
  if (result.length === 0 || result[0] > min) result.unshift(min)
  if (result[result.length - 1] < max) result.push(max)
  return result
}
