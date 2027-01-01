// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useCallback, useSyncExternalStore } from 'react'

/** Whether the window matches the media query now, and after each change. */
export function useMediaQuery(query: string): boolean {
  const watch = useCallback((changed: () => void) => {
    const list = window.matchMedia(query)
    list.addEventListener('change', changed)
    return () => list.removeEventListener('change', changed)
  }, [query])
  return useSyncExternalStore(watch, () => window.matchMedia(query).matches)
}
