import { useQuery } from '@tanstack/react-query'
import { assetSchemaApi, type NewUnitDefaults } from '../api/assetSchema'

/**
 * What a new unit of each class starts from when nothing is entered (`GET /network/new_unit_defaults`). The same
 * for every project and fixed while the app runs, so, like the asset schema, the key is not project-scoped.
 * `undefined` until it is read: a form or dialog waits for it and never opens on a number of its own.
 */
export function useNewUnitDefaults(): Record<string, NewUnitDefaults> | undefined {
  return useQuery({
    queryKey: ['newUnitDefaults'],
    queryFn: () => assetSchemaApi.newUnitDefaults(),
    staleTime: Infinity,
    gcTime: Infinity,
  }).data
}
