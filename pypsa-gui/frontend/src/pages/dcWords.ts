// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT

// The power-architecture words, a leaf module so the backup and architecture sections can share them.
import type { DcArchitecture } from '../api/campusElectrical'

/** The section's own title; the create form shares it (DC 22). */
export const ARCH_FIELD = 'Power architecture'
export const ARCH_LABEL: Record<DcArchitecture, string> = {
  ac: 'AC (LV UPS)', mv_ups: 'MV UPS', dc_800v: '800 VDC', sst: 'Solid-state transformer',
}
