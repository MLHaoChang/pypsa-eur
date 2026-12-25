import client from './client'

/** One case of a machine that has no failure data of its own (services/adequacy/assumed_ranges.py). */
export interface RangeEnd { failures_per_year: number; repair_hours: number; source: string }
/** `good` is null where the case depends on hours the user states (`asks_replacement_hours`) and none were sent. With
 *  `asks_cable_length` both cases follow the length; without one they are those of a cable whose length nobody stated. */
export interface MachineClass {
  key: string; label: string; good: RangeEnd | null; bad: RangeEnd | null; note?: string | null; asks_replacement_hours?: boolean
  asks_cable_length?: boolean
}

export const assumedRangesApi = {
  classes: (replacementHours: number | null = null, cableLengthKm: number | null = null) =>
    client.get<{ classes: MachineClass[] }>('/network/assumed_ranges',
      replacementHours === null && cableLengthKm === null ? undefined : { params: {
        ...(replacementHours !== null && { replacement_hours: replacementHours }),
        ...(cableLengthKm !== null && { cable_length_km: cableLengthKm }),
      } }).then(r => r.data.classes),
}
