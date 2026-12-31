// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import type { GeocodeHit } from '../../../api/geocode'
import { sceneErrorCopy, sceneErrorWantsReload, siteSceneApi, type SiteAnchor, type SiteAnchorDoc } from '../../../api/siteScene'
import { anchorInputErrors, outcomeNote, SITE_ANCHOR_ROOT } from '../../../site3d/SiteAnchorField'
import { useUIStore } from '../../../store/uiStore'
import { placeFields } from '../../../texts/fields/place'
import { guidedPlaceText as t } from '../../../texts/pages/guidedPlace'
import { Button, TextLink } from '../../../ui/Button'
import { ClosedRow } from '../../../ui/ClosedRow'
import { Field } from '../../../ui/Field'
import type { SourceKind } from '../../../ui/contracts'
import { evaluateMutation } from '../../../utils/mutationGuard'
import { invalidateNetworkQueries } from '../../../utils/projectActions'
import { nk } from '../../../utils/queryKeys'
import { GuidedStep } from '../shell/GuidedStep'
import { useLookedAt } from '../shell/lookedAt'
import { AddressSearch } from './AddressSearch'
import { usePlaceGridCode } from './PlaceGridCode'

const coordinates = ['lat', 'lng'] as const
type Coordinate = typeof coordinates[number]
type Position = Pick<SiteAnchor, Coordinate>

interface Draft {
  base: SiteAnchorDoc
  fields: Partial<Record<Coordinate, string>>
  source: SiteAnchor['source']
}

export interface GuidedPlaceProps {
  project: string | null
  /** Frame visit scope (project and scenario). */
  scope?: string
  anchorSource?: SourceKind
  exampleCountry?: { name: string; contains: (position: Position) => boolean }
  map?: (position: Position | null) => ReactNode
  fill?: ReactNode
  /** Freshness supplied by the project flow response. */
  resultOutOfDate?: boolean
  onBack?: () => void
  onNext: () => void
}

function blockedFor(project: string | null, ui: ReturnType<typeof useUIStore.getState>): string | undefined {
  if (!project) return t.unavailable
  if (ui.projectMismatch || ui.currentProject !== project) return t.wrongProject
  return evaluateMutation(ui.readOnly, ui.readOnlyReason).blockedMessage ?? undefined
}

function Place({ project, scope, anchorSource, exampleCountry, map, fill, resultOutOfDate, onBack, onNext }: GuidedPlaceProps) {
  const qc = useQueryClient()
  const key = nk(project, SITE_ANCHOR_ROOT)
  const anchor = useQuery({ queryKey: key, queryFn: () => siteSceneApi.getAnchor(project!), enabled: !!project, retry: false })
  const blocked = useUIStore(ui => blockedFor(project, ui))
  const grid = usePlaceGridCode(project)
  const [climateOpen, setClimateOpen] = useState(false)
  const [draft, setDraft] = useState<Draft>()
  const [checking, setChecking] = useState(false)
  const [showErrors, setShowErrors] = useState(false)
  const [failure, setFailure] = useState<{ message: string; reload: boolean }>()
  const [review, setReview] = useState(false)
  const [notes, setNotes] = useState<ReturnType<typeof outcomeNote>>([])
  const inFlight = useRef(false)
  const mounted = useRef(false)
  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])
  const readable = anchor.isSuccess
  useLookedAt(scope ?? project ?? undefined, 'place', readable)
  const server = anchor.data?.anchor
  const baseline = draft ? draft.base.anchor : server
  const text = (k: Coordinate) => draft?.fields[k] ?? baseline?.[k]?.toString() ?? ''
  const parse = (k: Coordinate) => {
    const value = text(k).trim()
    return /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$/.test(value) ? Number(value) : NaN
  }
  const position = { lat: parse('lat'), lng: parse('lng') }
  const errors = anchorInputErrors(position.lat, position.lng)
  const valid = !errors.lat && !errors.lng
  const changed = !!draft && (!baseline?.confirmed || coordinates.some(k => position[k] !== baseline[k]))
  const hasEdit = changed || grid.dirty
  const countryWarning = valid && !!exampleCountry && !exampleCountry.contains(position)
    ? t.otherCountry(exampleCountry.name) : undefined

  const change = (fields: Draft['fields'], source: Draft['source']) => {
    if (!anchor.data || blocked || inFlight.current) return
    setDraft(before => ({ base: before?.base ?? anchor.data, fields: { ...before?.fields, ...fields }, source }))
    if (!failure?.reload) setFailure(undefined)
    setReview(false)
    setNotes([])
  }

  const choose = (hit: GeocodeHit) => change({ lat: String(hit.lat), lng: String(hit.lon) }, 'geocode')

  const proceed = async () => {
    if (inFlight.current || failure?.reload || !readable) return
    if (!hasEdit) { onNext(); return }
    if (!project || blockedFor(project, useUIStore.getState())) return
    if (changed && !valid) {
      setShowErrors(true)
      document.getElementById(placeFields[errors.lat ? 'lat' : 'lng'].id)?.focus()
      return
    }
    inFlight.current = true
    setChecking(true)
    setFailure(undefined)
    setReview(false)
    try {
      if (changed) {
        const doc = await siteSceneApi.putAnchor(project, { ...position, source: draft.source, confirmed: true }, draft.base.revision)
        // Retire a GET started on the previous revision before publishing the answer.
        await qc.cancelQueries({ queryKey: key, exact: true })
        void qc.invalidateQueries({ queryKey: nk(project, 'flow') })
        if (doc.site_location?.buses === 'placed') invalidateNetworkQueries(qc, project)
        if (doc.site_location?.timezone === 'stale') {
          setFailure({ message: t.locationChangedDuringSave, reload: true })
          return
        }
        qc.setQueryData(key, doc)
        setDraft(undefined)
        setNotes(outcomeNote(doc.site_location, doc.anchor))
        setShowErrors(false)
      }
      if (!mounted.current || blockedFor(project, useUIStore.getState())) return
      if (grid.dirty && !await grid.save()) return
      if (grid.dirty) void qc.invalidateQueries({ queryKey: nk(project, 'flow') })
      if (mounted.current && !blockedFor(project, useUIStore.getState())) onNext()
    } catch (error) {
      setFailure({ message: sceneErrorCopy(error), reload: sceneErrorWantsReload(error) })
    } finally {
      inFlight.current = false
      setChecking(false)
    }
  }

  const reload = async () => {
    if (inFlight.current) return
    inFlight.current = true
    setChecking(true)
    try {
      const latest = await anchor.refetch({ throwOnError: true })
      if (latest.data) {
        setDraft(before => before && { ...before, base: latest.data })
        setFailure(undefined)
        setReview(!!draft)
      }
    } catch {
      setFailure({ message: t.readFailed, reload: true })
    } finally {
      inFlight.current = false
      setChecking(false)
    }
  }

  const reason = checking ? t.saving
    : failure?.reload ? t.conflictBlocked
      : !readable ? (anchor.isError ? t.readFailed : blocked ?? t.loadingPlace)
        : hasEdit ? blocked : undefined
  const source = server ? { kind: anchorSource ?? 'source' } : undefined
  return (
    <GuidedStep title={t.title} subtitle={t.subtitle} aside={fill}
      onBack={onBack && (() => { if (!inFlight.current) onBack() })} backDisabled={checking ? t.saving : undefined}
      onNext={() => void proceed()} nextDisabled={reason}
      status={resultOutOfDate ? { kind: 'outOfDate', word: t.resultOutOfDate } : undefined}>
      <AddressSearch disabled={blocked ?? (checking ? t.saving : undefined)} onChoose={choose} />
      {map?.(valid ? position : null) ?? <p>{t.noMap}</p>}
      {readable && !server && <p>{t.noPlace}</p>}
      {source?.kind === 'template' && <p className="text-attention">{t.example}</p>}
      {readable && coordinates.map(k => (
        <Field key={k} {...placeFields[k]} input={{ type: 'number' }}
          value={text(k)} source={draft?.fields[k] === undefined ? source : undefined}
          onChange={value => change({ [k]: value }, 'manual')}
          readOnly={checking ? t.saving : blocked}
          fault={showErrors ? errors[k] ?? undefined : undefined} />
      ))}
      {countryWarning && <p role="status" className="text-attention">{countryWarning}</p>}
      {anchor.isError && !failure && (
        <Button label={t.reload} onClick={() => void reload()} disabled={checking ? t.saving : undefined} />
      )}
      {failure && (
        <div className="space-y-2">
          <p role="alert" className="text-failed">{failure.message}</p>
          {failure.reload && <Button label={t.conflictReload} onClick={() => void reload()} disabled={checking ? t.saving : undefined} />}
        </div>
      )}
      {review && <p role="status">{t.conflictReview}</p>}
      {notes.length > 0 && <div role="status">
        {notes.map(note => <p key={note.text} className={note.warn ? 'text-attention' : undefined}>{note.text}</p>)}
      </div>}
      {!grid.unsupported && (
        <ClosedRow title={t.climateAndGrid} open={climateOpen} onToggle={() => setClimateOpen(open => !open)}
          summary={grid.field.input.type === 'select' ? grid.field.input.options.find(option => option.id === grid.field.value)?.label : undefined}
          assumed={grid.field.source?.kind === 'assumed' ? 1 : undefined} fault={grid.field.fault}>
          <Field {...grid.field} fault={undefined} readOnly={checking ? t.saving : blocked ?? grid.field.readOnly} />
        </ClosedRow>
      )}
      {!hasEdit && readable && <TextLink label="Use the defaults and go on" onClick={() => { if (!inFlight.current) onNext() }} disabled={reason} />}
    </GuidedStep>
  )
}

export function GuidedPlace(props: GuidedPlaceProps) {
  return <Place key={JSON.stringify([props.project, props.scope])} {...props} />
}
