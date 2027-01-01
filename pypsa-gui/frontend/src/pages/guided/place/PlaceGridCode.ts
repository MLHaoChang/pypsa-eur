// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { campusApi, errorText, GRID_CODE_SETTING_KEY } from '../../../api/campusElectrical'
import { GRID_COMPLIANCE_KEY } from '../../../api/gridCompliance'
import { gridCodeSourceLine } from '../../../components/GridCodeSelect'
import { placeFields } from '../../../texts/fields/place'
import type { FieldProps } from '../../../ui/contracts'
import { useDraftSessionActive, useStepDraft } from '../shell/stepDraft'
import { assumedGridCode } from './placeProgress'

export function usePlaceGridCode(project: string | null) {
  const sessionActive = useDraftSessionActive()
  const [draft, setDraft] = useStepDraft<string | undefined>('place.gridCode', undefined)
  const [failure, setFailure] = useStepDraft<string | undefined>('place.gridFailure', undefined)
  const qc = useQueryClient()
  const key = GRID_CODE_SETTING_KEY(project ?? '')
  const setting = useQuery({
    queryKey: key, queryFn: () => campusApi.gridCodeSetting(project!),
    enabled: !!project, retry: false,
  })
  const codes = useQuery({
    queryKey: ['campusElectrical', 'gridCodes', project], queryFn: () => campusApi.gridCodes(project!),
    enabled: !!project, retry: false,
  })
  const unsupported = [setting.error, codes.error].some(error =>
    (error as { response?: { status?: number } } | null)?.response?.status === 409,
  )
  const current = setting.data
  const value = draft ?? current?.id ?? null
  const options = [
    ...Object.entries(codes.data?.shipped ?? {}).map(([id, label]) => ({ id, label })),
    ...(codes.data?.published ?? []).map(code => ({
      id: code.id, label: code.unconfirmed.length ? `${code.title} (unconfirmed limits)` : code.title,
    })),
  ]
  const dirty = draft !== undefined && draft !== current?.id
  const ready = setting.isSuccess && codes.isSuccess
  const save = async () => {
    if (!dirty) return true
    if (!project || !ready) return false
    setFailure(undefined)
    try {
      const next = await campusApi.setGridCodeSetting(project, draft)
      if (!sessionActive()) return false
      await qc.cancelQueries({ queryKey: key, exact: true })
      if (!sessionActive()) return false
      qc.setQueryData(key, next)
      setDraft(undefined)
      void qc.invalidateQueries({ queryKey: ['campusElectrical'] })
      void qc.invalidateQueries({ queryKey: GRID_COMPLIANCE_KEY(project) })
      return true
    } catch (error) {
      setFailure(errorText(error))
      return false
    }
  }

  const field: FieldProps = {
    ...placeFields.gridCode,
    input: { type: 'select', options },
    value,
    source: current && !dirty ? { kind: current.source === 'set' ? 'yours' : 'assumed' } : undefined,
    help: current && gridCodeSourceLine(current),
    fault: failure,
    readOnly: ready ? undefined : setting.isError || codes.isError ? 'The grid code could not be read.' : 'Reading the grid code…',
    onChange: id => { setDraft(id || undefined); setFailure(undefined) },
  }

  const assumed = assumedGridCode(setting.isSuccess ? current : undefined)
  return { field, unsupported, dirty, save, assumed }
}
