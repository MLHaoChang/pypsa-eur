import { newUnitFallback } from '../api/assetSchema'
import { useAssetSchema } from './useAssetSchema'

/** What a connection drawn between two buses starts from, as the inputs show it. */
export interface ConnectDefaults {
  line: { s_nom: string; x: string; length: string }
  transformer: { s_nom: string; x: string; tap_ratio: string }
}

/**
 * The starting values of the connect dialogs (map and diagram): the backend's (`new_unit_defaults.py`, way
 * `connect`), read with the Line and Transformer schemas. `null` until both are read, so a dialog never opens on a
 * number of its own.
 */
export function useConnectDefaults(): ConnectDefaults | null {
  const line = useAssetSchema('Line').data?.new_unit
  const transformer = useAssetSchema('Transformer').data?.new_unit
  if (!line || !transformer) return null
  const of = (nu: typeof line, key: string) => String(newUnitFallback(nu, 'connect', key) ?? '')
  return {
    line: { s_nom: of(line, 's_nom'), x: of(line, 'x'), length: of(line, 'length') },
    transformer: { s_nom: of(transformer, 's_nom'), x: of(transformer, 'x'), tap_ratio: of(transformer, 'tap_ratio') },
  }
}
