// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
/**
 * The new page frame, off until its header, save and search are complete.
 * Start the app with VITE_NEW_FRAME=1 to see it.
 */
export const newFrame = (): boolean => import.meta.env.VITE_NEW_FRAME === '1'
