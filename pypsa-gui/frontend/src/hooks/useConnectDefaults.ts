import { newUnitFallback } from '../api/assetSchema'
import { useEffect } from 'react'
import toast from 'react-hot-toast'
import { NEW_UNIT_DEFAULTS_FAILED, useNewUnitDefaultsState } from './useNewUnitDefaults'

/** What a connection drawn between two buses starts from, as the inputs show it. */
export interface ConnectDefaults {
  line: { s_nom: string; x: string; length: string }
  transformer: { s_nom: string; x: string; tap_ratio: string }
}

/**
 * The starting values of the connect dialogs (map and diagram): the backend's (`new_unit_defaults.py`, way
 * `connect`). `null` until they are read, so a dialog never opens on a number of its own. When the read fails the
 * dialog cannot open: the user is told and `onFailed` (the dialog's close) runs, so the canvas is not left waiting.
 */
export function useConnectDefaults(onFailed: () => void): ConnectDefaults | null {
  const { data: all, failed } = useNewUnitDefaultsState()
  useEffect(() => {
    if (!failed) return
    toast.error(`${NEW_UNIT_DEFAULTS_FAILED} Try the connection again.`)
    onFailed()
    // Once per failure: the close handler is a new function on every render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [failed])
  const line = all?.Line
  const transformer = all?.Transformer
  if (!line || !transformer) return null
  const of = (nu: typeof line, key: string) => String(newUnitFallback(nu, 'connect', key) ?? '')
  return {
    line: { s_nom: of(line, 's_nom'), x: of(line, 'x'), length: of(line, 'length') },
    transformer: { s_nom: of(transformer, 's_nom'), x: of(transformer, 'x'), tap_ratio: of(transformer, 'tap_ratio') },
  }
}
