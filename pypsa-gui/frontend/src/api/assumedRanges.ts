import client from './client'

/** One case of a machine that has no failure data of its own (services/adequacy/assumed_ranges.py). */
export interface RangeEnd { failures_per_year: number; repair_hours: number; source: string }
/** `good` is null where the case depends on hours the user states (`asks_replacement_hours`). */
export interface MachineClass {
  key: string; label: string; good: RangeEnd | null; bad: RangeEnd | null; note?: string | null; asks_replacement_hours?: boolean
}

export const assumedRangesApi = {
  classes: () => client.get<{ classes: MachineClass[] }>('/network/assumed_ranges').then(r => r.data.classes),
}
