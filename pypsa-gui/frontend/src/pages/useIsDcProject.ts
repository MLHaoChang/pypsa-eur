// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT

// Whether the project is a data centre: its template record carries a `dc_load` block. The same cached query
// the architecture section reads, so it costs no extra request.
import { useQuery } from '@tanstack/react-query'
import { resultsApi } from '../api/simulation'
import { nk } from '../utils/queryKeys'

export function useIsDcProject(name: string): boolean {
  const { data: meta } = useQuery({
    queryKey: nk(name, 'adequacy', 'eh_template'),
    queryFn: () => resultsApi.getEhTemplate(name, { quiet: true }),
    staleTime: Infinity,
  })
  return (meta as { dc_load?: { spec?: unknown } } | null | undefined)?.dc_load?.spec != null
}
