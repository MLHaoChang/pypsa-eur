import { useQuery } from '@tanstack/react-query'
import { assetSchemaApi, type NewUnitDefaults } from '../api/assetSchema'

export const NEW_UNIT_DEFAULTS_FAILED = 'Could not read the starting values of a new unit.'

/**
 * What a new unit of each class starts from when nothing is entered (`GET /network/new_unit_defaults`). The same
 * for every project and fixed while the app runs, so, like the asset schema, the key is not project-scoped.
 * `data` is `undefined` until it is read: a form or dialog waits for it and never opens on a number of its own.
 * `failed` says the read gave up, so the waiting view can say so and offer `retry`.
 */
export function useNewUnitDefaultsState(): {
  data: Record<string, NewUnitDefaults> | undefined; failed: boolean; retry: () => void
} {
  const q = useQuery({
    queryKey: ['newUnitDefaults'],
    queryFn: () => assetSchemaApi.newUnitDefaults(),
    staleTime: Infinity,
    gcTime: Infinity,
  })
  return { data: q.data, failed: q.isError, retry: () => { void q.refetch() } }
}

export function useNewUnitDefaults(): Record<string, NewUnitDefaults> | undefined {
  return useNewUnitDefaultsState().data
}
