import client from './client'

/** One case of a machine that has no failure data of its own (services/adequacy/assumed_ranges.py). */
export interface RangeEnd { failures_per_year: number; repair_hours: number; source: string }
export interface MachineClass { key: string; label: string; good: RangeEnd; bad: RangeEnd | null; note?: string | null }

export const assumedRangesApi = {
  classes: () => client.get<{ classes: MachineClass[] }>('/network/assumed_ranges').then(r => r.data.classes),
}
