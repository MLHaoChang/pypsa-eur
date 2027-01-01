// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useEffect, useId, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { geocodeApi, type GeocodeHit } from '../../../api/geocode'
import { guidedPlaceText as t } from '../../../texts/pages/guidedPlace'
import { Button } from '../../../ui/Button'

const SEARCH_PAUSE_MS = 400

export function AddressSearch({ disabled, onChoose }: { disabled?: string; onChoose: (hit: GeocodeHit) => void }) {
  const id = useId()
  const [text, setText] = useState('')
  const [query, setQuery] = useState('')
  const active = !disabled && !!query && query === text
  const status = useQuery({ queryKey: ['geocode', 'status'], queryFn: geocodeApi.status, staleTime: Infinity, retry: false })
  const search = useQuery({
    queryKey: ['geocode', 'guided', query], queryFn: () => geocodeApi.search(query),
    enabled: active && status.data?.configured === true,
    retry: false, refetchOnWindowFocus: false, refetchOnReconnect: false,
  })

  useEffect(() => {
    if (!status.data?.configured || disabled || !text.trim()) return
    const timer = window.setTimeout(() => setQuery(text), SEARCH_PAUSE_MS)
    return () => window.clearTimeout(timer)
  }, [disabled, status.data?.configured, text])

  if (!status.data?.configured) return null
  return (
    <div className="space-y-2">
      <label className="block text-ui" htmlFor={id}>{t.search}</label>
      <input id={id} type="search" autoComplete="off" value={text} disabled={!!disabled}
        onChange={e => {
          setQuery('')
          setText(e.target.value)
        }} className="ui-focus w-full rounded-ui border border-control bg-bg px-ui-field-x py-2 text-ui" />
      {active && search.isFetching && <p role="status">{t.searching}</p>}
      {active && search.isError && <p role="status">{t.searchFailed}</p>}
      {active && search.data?.length === 0 && <p role="status">{t.noResults}</p>}
      {active && !!search.data?.length && (
        <ul className="space-y-1">
          {search.data.map((hit, i) => (
            <li key={i}>
              <Button label={hit.display_name} onClick={() => {
                onChoose(hit)
                setText('')
                setQuery('')
              }} />
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
