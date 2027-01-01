// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { errorText, profilesApi, type ProfileSource } from '../../../api/profiles'
import { weatherKey } from '../../../components/series/WeatherBar'
import { Button } from '../../../ui/Button'
import { Field } from '../../../ui/Field'
import { placeFields as fields } from '../../../texts/fields/place'
import { guidedPlaceText as t } from '../../../texts/pages/guidedPlace'
import { useDraftSessionActive, useStepDraft } from '../shell/stepDraft'
import { assumedWeather } from './placeProgress'

export function usePlaceWeather(project: string | null, blocked: string | undefined) {
  const sessionActive = useDraftSessionActive()
  const qc = useQueryClient()
  const key = weatherKey(project)
  const current = useQuery({ queryKey: key, queryFn: () => profilesApi.weather(project!), enabled: !!project, retry: false })
  const [source, setSource] = useStepDraft<ProfileSource | undefined>('place.weatherSource', undefined)
  const [year, setYear] = useStepDraft('place.weatherYear', '')
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState<string>()
  const pending = useRef(false)
  const low = source === 'atlite' ? 1940 : 1900
  const high = new Date().getUTCFullYear() - 1
  const numeric = Number(year)
  const validYear = /^\d{4}$/.test(year) && numeric >= low && numeric <= high
  const dirty = !!source || !!year
  const disabled = blocked ?? (busy ? t.saving : undefined)
  const save = async () => {
    if (!project || disabled || pending.current || !source || !validYear) return
    pending.current = true
    setBusy(true)
    setFailure(undefined)
    try {
      const next = await profilesApi.saveWeather(project, { source, year: numeric })
      if (!sessionActive()) return
      await qc.cancelQueries({ queryKey: key, exact: true })
      if (!sessionActive()) return
      qc.setQueryData(key, next)
      setSource(undefined)
      setYear('')
    } catch (error) {
      setFailure(errorText(error))
    } finally {
      pending.current = false
      setBusy(false)
    }
  }
  const data = current.data
  const editor = data ? (
    <div className="space-y-2">
      <p>{data.source === 'atlite' ? t.era5 : t.synthetic}, {data.year} · {data.year_source === 'saved' ? t.weatherSaved : t.weatherAssumed}</p>
      <Field {...fields.weatherSource} value={source ?? null} readOnly={disabled}
        input={{ type: 'select', options: [{ id: 'synthetic', label: t.synthetic }, { id: 'atlite', label: t.era5 }] }}
        onChange={value => setSource(value === '' ? undefined : value === 'atlite' ? 'atlite' : 'synthetic')} />
      <Field {...fields.weatherYear} value={year} readOnly={disabled} input={{ type: 'number' }}
        fault={year && !validYear ? t.weatherRange(low, high) : undefined} onChange={setYear} />
      <Button label={t.saveWeather} onClick={() => void save()}
        disabled={disabled ?? (!source || !validYear ? t.chooseWeather : undefined)} />
      {dirty && <Button label={t.discardWeather} onClick={() => { setSource(undefined); setYear(''); setFailure(undefined) }} disabled={disabled} />}
      {failure && <p role="alert">{failure}</p>}
    </div>
  ) : <p role="status">{current.isError ? t.weatherReadFailed : t.readWeather}</p>
  return { editor, dirty, busy, assumed: assumedWeather(current.isSuccess ? data : undefined) }
}
