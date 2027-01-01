// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/PyPSA/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useRef } from 'react'
import { networkApi } from '../../../api/network'
import { simulationApi } from '../../../api/simulation'
import type { Load } from '../../../api/types'
import { isTonneBus } from '../../../catalogue/parameterRows'
import { useUIStore } from '../../../store/uiStore'
import { guidedYearsText as words } from '../../../texts/pages/guidedYears'
import { blockerMessage } from '../../../utils/blockerMessage'
import { nk } from '../../../utils/queryKeys'
import { useDraftSessionActive, useStepDraft } from '../shell/stepDraft'
import { effectiveFactor, effectiveYears, rawLoadTable, planAmount, planGrowth, planPeriods, type YearsData } from './yearsPersistence'
import type { LoadGroup } from './yearsLoad'

type Edit =
  | { kind: 'periods'; years: readonly number[] }
  | { kind: 'amount'; group: LoadGroup; year: number; value: number; locks: readonly string[]; rowId?: string }
  | { kind: 'growth'; carrier: string; rate: number | null }

/** Only admit names whose solver mapping is known. The presentation alias map
 * treats some names differently and must not decide a persistence key. */
function knownSolverCarrier(raw: string) {
  if (['', 'ac', 'el', 'electricity', 'electrical', 'electric'].includes(raw)) return 'electrical'
  if (raw === 'heat' || raw === 'thermal') return 'heat'
  if (raw === 'hydrogen' || raw === 'h2') return 'hydrogen'
  return null
}

async function readYears(): Promise<YearsData> {
  const [{ periods, weightings }, config, loads, profiles, buses] = await Promise.all([
    networkApi.getInvestmentPeriods(), simulationApi.getSolverConfig(), networkApi.getLoads(),
    networkApi.getLoadProfiles(), networkApi.getBuses(),
  ])
  const busByName = new Map(buses.map(bus => [bus.name, { ...bus }]))
  const yearWeights = Object.fromEntries(weightings.flatMap(row => {
    const period = Number(row.period ?? row.name)
    const years = row.years
    return Number.isSafeInteger(period) && typeof years === 'number' && Number.isFinite(years) && years >= 0
      ? [[period, years] as const] : []
  }))
  return {
    periods, config, yearWeights,
    loads: loads.map((load: Load & { active?: boolean }) => {
      const raw = (load.carrier ?? '').trim().toLowerCase()
      const solverKey = knownSolverCarrier(raw)
      const bus = busByName.get(load.bus)
      const unit = bus ? (isTonneBus(bus) ? 't/h' : 'MW') : ''
      const profile = profiles[load.name]
      const base = profile?.has_profile === false && Number.isFinite(load.p_set) && load.p_set >= 0 ? load.p_set : null
      const peak = load.p_set_peak
      // The load endpoint can fall back to the static value for an empty series.
      const hourlyPeak = profile?.has_profile
        ? (profile.rows > 0 && peak != null && Number.isFinite(peak) && peak >= 0 ? peak : null) : undefined
      return { id: load.name, energyType: solverKey ?? (raw || words.unknownCarrier), solverKey, unit, base, hourlyPeak, active: load.active }
    }),
  }
}

function matchesEdit(before: YearsData, fresh: YearsData, edit: Edit): boolean {
  if (JSON.stringify(effectiveYears(before)) !== JSON.stringify(effectiveYears(fresh))) return false
  if (edit.kind === 'periods') {
    const removed = effectiveYears(before).filter(year => !edit.years.includes(year))
    if (!removed.length) return true
    const affected = (data: YearsData) => rawLoadTable(data, []).rows.flatMap(row => removed.flatMap(year => {
      const value = row.active === false ? null : row.years[year]?.value
      return value == null ? [] : [JSON.stringify([row.id, row.unit, year, value])]
    })).sort()
    return JSON.stringify(affected(before)) === JSON.stringify(affected(fresh))
  }
  if (edit.kind === 'growth') {
    return before.config.load_growth_pct_per_year?.[edit.carrier] === fresh.config.load_growth_pct_per_year?.[edit.carrier]
      && before.config.load_growth_base_year === fresh.config.load_growth_base_year
  }
  const carrier = edit.group.energyType
  const source = (data: YearsData) => data.loads.filter(load => load.active !== false && load.solverKey === carrier)
    .map(({ id, unit, base }) => [id, unit, base]).sort(([left], [right]) => String(left).localeCompare(String(right)))
  return effectiveFactor(before.config, carrier, edit.year) === effectiveFactor(fresh.config, carrier, edit.year)
    && JSON.stringify(source(before)) === JSON.stringify(source(fresh))
}

const reasons = {
  overrideYears: words.overrideYears, invalidYear: words.year, sharedFactor: words.sharedFactor,
  lockedFactor: words.lockedFactor, unknownFactor: words.unknownFactor, invalidGrowth: words.invalidGrowth,
}

export function useYearsData(readOnly?: string) {
  const project = useUIStore(state => state.currentProject)
  const readonlyReason = useUIStore(state => state.readOnly) ? words.viewOnly : undefined
  const key = nk(project, 'guidedYears')
  const client = useQueryClient()
  const result = useQuery({ queryKey: key, queryFn: readYears, enabled: !!project })
  const sessionActive = useDraftSessionActive()
  const running = useRef(false)
  const [busy, setBusy] = useStepDraft('years.busy', false)
  const [failure, setFailure] = useStepDraft<string | undefined>('years.failure', undefined)

  async function apply(edit: Edit, initial = result.data): Promise<boolean> {
    if (busy || running.current || !sessionActive() || !initial || !project || readOnly || readonlyReason) return false
    running.current = true
    setBusy(true)
    setFailure(undefined)
    const binding = useUIStore.getState()
    const stillCurrent = () => {
      const active = useUIStore.getState()
      return sessionActive() && active.currentProject === project && binding.currentProject === project
        && active.lastProjectId === binding.lastProjectId
    }
    try {
      const fresh = await readYears()
      if (!stillCurrent()) return false
      const active = useUIStore.getState()
      if (active.projectMismatch) throw new Error(words.projectChanged)
      if (active.readOnly) throw new Error(words.viewOnly)
      if (!matchesEdit(initial, fresh, edit)) throw new Error(words.beforeSave)

      const request = edit.kind === 'periods' ? planPeriods(fresh, edit.years)
        : edit.kind === 'amount' ? planAmount(fresh, edit.group, edit.year, edit.value, edit.locks, edit.rowId)
          : planGrowth(fresh, edit.carrier, edit.rate)
      if (request.kind === 'refused') throw new Error(reasons[request.reason])
      if (request.kind === 'unchanged') return true
      if (request.kind === 'periods') await networkApi.setInvestmentPeriods(request.body)
      else await simulationApi.updateSolverConfig(request.body)
      if (!stillCurrent()) return false
      void client.invalidateQueries({ queryKey: nk(project, 'solverConfig') })
      if (request.kind === 'periods') {
        for (const scope of ['investmentPeriods', 'snapshots', 'meta']) {
          void client.invalidateQueries({ queryKey: nk(project, scope) })
        }
      }
      await client.invalidateQueries({ queryKey: key, exact: true })
      return stillCurrent()
    } catch (error) {
      if (stillCurrent()) setFailure(blockerMessage(error))
      return false
    } finally {
      running.current = false
      if (sessionActive()) setBusy(false)
    }
  }

  return { project, result, busy, failure, disabled: readOnly ?? readonlyReason, apply }
}
