// SPDX-License-Identifier: MIT
import { useRef, useState, type ComponentType, type ReactNode } from 'react'
import { skipToken, useQuery, useQueryClient } from '@tanstack/react-query'
import type { LibraryItem } from '../../../api/commercial'
import type { ReferenceDetail } from '../../../api/libraryReferences'
import type { LibraryItemRef } from '../../../api/types'
import { libraryPayload } from '../../results/investment/SaveToLibrary'
import { useUIStore } from '../../../store/uiStore'
import { libraryEntryText as w } from '../../../texts/pages/libraryEntry'
import { Band } from '../../../ui/Band'
import { Button, TextLink } from '../../../ui/Button'
import { ClosedRow } from '../../../ui/ClosedRow'
import { Dialog } from '../../../ui/Dialog'
import { Field } from '../../../ui/Field'
import { Heading } from '../../../ui/Heading'
import { SourceMark } from '../../../ui/SourceMark'
import type { DataTableProps, EmptyProps, FailedProps, LoadingProps } from '../../../ui/contracts'
import { libraryKeys, shelvesApi, type Entry as ShelfEntry, type Figure } from '../api'
import { shelfForEntryId } from '../entryReader'
import { shelfSymbols } from '../shelf/Shelf'
import {
  readItem, readReference, referenceSelector, referenceTarget, refusal, safeSource, savedSelector, unavailable,
  writeReason, type SavedSelector,
} from './entryApi'
import { UseInProject, type ApplyTargets } from './UseInProject'
import { FigureDetails, ValuePage, figureText } from './ValuePage'

type From = keyof typeof w.back
type FigureRow = { id: string; figure: Figure }
export interface EntryParts {
  DataTable?: ComponentType<DataTableProps<FigureRow>>
  Empty?: ComponentType<EmptyProps>
  Loading?: ComponentType<LoadingProps>
  Failed?: ComponentType<FailedProps>
}
export interface LibraryCopyRequest {
  scope: string
  source: LibraryItemRef
  name: string
  payload: Record<string, unknown>
  meta: Record<string, unknown>
}
type CreateCopy = (request: LibraryCopyRequest) => Promise<LibraryItemRef>

export interface EntryTargets extends ApplyTargets {
  /** Callbacks use the caller's navigation, with no address-bar link targets. */
  onBack?: (from: From) => void
  compare?: () => void
  years?: () => void
  newer?: () => void
  /** Must atomically create a new item in this scope or refuse if its name is taken. */
  createCopy?: CreateCopy
  onCopy?: (item: LibraryItemRef) => void
}
interface EntryProps {
  id: string
  projectId: string | null
  unitId?: string
  from: string
  /** Same authenticated user and organization scope as the shelf. */
  scope: string
  parts?: EntryParts
  targets?: EntryTargets
  usage?: readonly { name: string; open?: () => void }[]
  versions?: readonly { label: string; open?: () => void }[]
  /** Provenance already read for the project by the caller, keyed by a native pack field. */
  projectValues?: Readonly<Record<string, { project?: Figure | null; own?: Figure | null }>>
}

const groupLabels = [w.technical, w.failures, w.cost, w.space] as const
function groupOf(figure: Figure): (typeof groupLabels)[number] {
  const words = `${figure.label} ${figure.pack_key ?? ''}`
  if (/failure|outage|repair|mttr|eford/i.test(words)) return w.failures
  if (/cost|price|tariff|fom|overnight|opex|capex|lifetime|contract|money/i.test(words)) return w.cost
  if (/space|footprint|area|land|setback/i.test(words)) return w.space
  return w.technical
}

function Row({ title, empty, children }: { title: string; empty?: string; children?: ReactNode }) {
  const [open, setOpen] = useState(false)
  return <ClosedRow title={title} summary={empty} open={open} onToggle={() => setOpen(!open)}>
    {children ?? (empty && <p>{empty}</p>)}
  </ClosedRow>
}

function SourceAddress({ url }: { url: string }) {
  const safe = safeSource(url)
  return safe ? <a className="ui-focus underline" href={safe.href} target="_blank" rel="noopener noreferrer">
    {w.source} · {safe.hostname}
  </a> : <span>{url}</span>
}

function Credit({ reference }: { reference: NonNullable<ReferenceDetail['reference']> }) {
  return <div className="grid gap-1 text-ui-small">
    <p>{reference.publisher}</p>
    <p>{w.licence} <span>{reference.licence}</span></p>
    <p>{w.attribution} <span>{reference.attribution}</span></p>
    {reference.source_url && <SourceAddress url={reference.source_url} />}
    {reference.applicability && <p>{reference.applicability}</p>}
    {reference.included_costs && <p>{w.included} {reference.included_costs}</p>}
  </div>
}

function SavedCredit({ meta }: { meta: LibraryItem['meta'] }) {
  return <div className="grid gap-1 text-ui-small">
    {typeof meta.provider === 'string' && <p>{meta.provider}</p>}
    {typeof meta.description === 'string' && <p>{meta.description}</p>}
    {typeof meta.licence === 'string' && <p>{w.licence} <span>{meta.licence}</span></p>}
    {typeof meta.attribution === 'string' && <p>{w.attribution} <span>{meta.attribution}</span></p>}
    {typeof meta.source_url === 'string' && <SourceAddress url={meta.source_url} />}
    {Array.isArray(meta.notes) && meta.notes.filter(note => typeof note === 'string').map((note, i) => <p key={i}>{note}</p>)}
  </div>
}

function CopyEntry({ item, selected, existing, createCopy, onCopy, scope }: {
  item: LibraryItem
  selected: SavedSelector
  existing: readonly ShelfEntry[]
  createCopy: CreateCopy
  onCopy?: (ref: LibraryItemRef) => void
  scope: string
}) {
  const client = useQueryClient()
  const [open, setOpen] = useState(false)
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)
  const [saved, setSaved] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const sent = useRef(false)
  const copyName = name.trim()
  const reason = !copyName ? w.copyRequired : /[/\\?#\u0000-\u001f\u007f]/.test(copyName) || copyName === '.' || copyName === '..' ? w.copyInvalid :
    existing.some(entry => entry.id === `item:${selected.kind}:${copyName}`) ? w.copyExists : busy ? w.copyBusy : undefined
  async function save() {
    if (sent.current || reason || useUIStore.getState().readOnlyReason === 'viewer') return
    const payload = selected.kind === 'contract' ? libraryPayload(item.payload) : { ...item.payload, name: copyName }
    sent.current = true
    setBusy(true)
    setError(null)
    try {
      const meta = item.meta.scope === 'common' ? { ...item.meta, scope: 'org' } : item.meta
      const ref = await createCopy({ scope, source: item.ref, name: copyName, payload, meta })
      setOpen(false)
      setSaved(true)
      void client.invalidateQueries({ queryKey: libraryKeys.shelves(scope) })
      try { onCopy?.(ref) } catch { setError(w.copyFollowup) }
    } catch (cause) {
      setError(refusal(cause, w.copyFailed))
    } finally {
      sent.current = false
      setBusy(false)
    }
  }
  return <>
    <Button label={w.copy} onClick={() => { setName(''); setSaved(false); setError(null); setOpen(true) }} />
    {saved && <p role="status">{w.copySaved}{error && <> {error}</>}</p>}
    <Dialog title={w.copy} open={open} onClose={() => { if (!sent.current) setOpen(false) }}>
      <div className="grid gap-2">
        <Field id="library-copy-name" label={w.copyName} value={name} onChange={setName} input={{ type: 'text' }} />
        {error && <p role="alert">{error}</p>}
        <Button label={w.copySave} disabled={reason} onClick={() => { void save() }} />
      </div>
    </Dialog>
  </>
}

function Figures({ title, rows, entry, pick, Table }: {
  title: string
  rows: readonly FigureRow[]
  entry: ShelfEntry
  pick: (figure: Figure) => void
  Table?: EntryParts['DataTable']
}) {
  if (!rows.length) return null
  const label = (figure: Figure) => <TextLink label={figure.label} onClick={() => pick(figure)} />
  return Table ? <Table label={title} rows={rows} rowId={row => row.id} empty={{ text: w.noData }} columns={[
    { id: 'name', label: w.field, value: row => row.figure.label, show: row => label(row.figure) },
    { id: 'value', label: w.libraryValue, value: row => row.figure.value, show: row => <FigureDetails figure={row.figure} mark={entry.mark} /> },
  ]} /> : <dl className="grid gap-3">
    {rows.map(({ id, figure }) => <div key={id} className="grid gap-2 border-b border-line pb-2">
      <dt>{label(figure)}</dt><dd><FigureDetails figure={figure} mark={entry.mark} /></dd>
    </div>)}
  </dl>
}

function LibraryEntry({ id, scope, projectId, unitId, from, parts, targets, usage, versions, projectValues }: EntryProps) {
  const write = useUIStore(s => writeReason(projectId, s))
  const viewer = useUIStore(s => s.readOnlyReason === 'viewer')
  const [picked, setPicked] = useState<Figure | null>(null)
  const origin: From = from === 'shelf' || from === 'unit' || from === 'value' ? from : 'library'
  const shelfId = shelfForEntryId(id)
  const shelf = useQuery({
    queryKey: libraryKeys.shelves(scope, shelfId ?? undefined),
    queryFn: shelfId ? ({ signal }) => shelvesApi.read(signal, shelfId) : skipToken,
    retry: false,
  })
  const item = shelf.data?.entries.find(row => row.id === id)
  const Symbol = item && shelfSymbols[item.shelf]
  const selector = item && !item.unreadable ? referenceSelector(item.id) : null
  const stored = item && !item.unreadable ? savedSelector(item.id, item.origin_version) : null
  const reference = useQuery({
    queryKey: ['library', scope, 'entry', id, 'reference'],
    queryFn: ({ signal }) => readReference(selector!, signal), enabled: Boolean(selector), retry: false,
  })
  const saved = useQuery({
    queryKey: ['library', scope, 'entry', id, 'saved', stored ? stored.version : null],
    queryFn: ({ signal }) => readItem(stored!, signal), enabled: Boolean(stored), retry: false,
  })
  const error = shelf.error || reference.error || saved.error
  const details = reference.data?.reference
  const refMatches = !details || !!selector && details.reference_id === selector.id &&
    details.technology === selector.technology && details.projection_year === selector.year
  const savedRef = saved.data?.ref
  const savedMatches = !saved.data || !!stored && savedRef?.kind === stored.kind &&
    savedRef.id === stored.name && savedRef.version === stored.version
  const missing = !shelfId || unavailable(error) || !refMatches || !savedMatches || (shelf.isSuccess && (!item || item.unreadable))
  const pending = shelf.isPending || !!selector && reference.isPending || !!stored && saved.isPending
  const retry = { label: w.retry, onClick: () => {
    if (shelf.isError) void shelf.refetch()
    else if (reference.isError) void reference.refetch()
    else if (saved.isError) void saved.refetch()
  } }
  const supported = details && refMatches ? referenceTarget(details) : undefined

  return <section className="mx-auto grid max-w-ui-page gap-4 p-ui-card text-ui text-text">
    {targets?.onBack && <TextLink label={w.back[origin]} onClick={() => targets.onBack?.(origin)} />}
    {missing && (parts?.Empty ? <parts.Empty text={w.unavailable} /> : <p role="status">{w.unavailable}</p>)}
    {!missing && error && (parts?.Loading ? <parts.Loading state="unreadable" what={w.unreadableSubject} onRetry={retry.onClick} /> :
      parts?.Failed ? <parts.Failed title={w.unreadableSubject} cause={w.unreadableCause} others={[retry]} /> :
      <div role="alert"><p>{w.readFailed}</p><Button {...retry} /></div>)}
    {!missing && !error && pending && (parts?.Loading ? <parts.Loading state="loading" what={w.loadingSubject} /> : <p role="status">{w.loading}</p>)}
    {!missing && !error && !pending && item && (
      <>
        <div className="flex items-center gap-3">
          {Symbol && <Symbol aria-hidden className="size-6 text-ink-600" />}
          <Heading level={1} text={item.name} subtitle={item.kind} />
          {item.mark === 'missing' ? <span>{w.unknown}</span> :
            <SourceMark kind={item.mark === 'sourced' ? 'source' : item.mark} of={item.name} />}
        </div>
        {write && <Band kind="viewOnly" text={write} />}
        {!supported && <p>{w.unsupported}</p>}
        <div className="flex flex-wrap items-start gap-3">
          {supported && details && projectId && !write && <UseInProject key={`${projectId}-${unitId ?? ''}`} projectId={projectId} unitId={unitId}
            reference={details} target={supported} onApplied={targets?.onApplied} undoReceipt={targets?.undoReceipt} />}
          {!viewer && stored && saved.data && targets?.createCopy &&
            <CopyEntry scope={scope} item={saved.data} selected={stored} createCopy={targets.createCopy}
              existing={shelf.data?.entries ?? []} onCopy={targets.onCopy} />}
          {targets?.compare && <Button label={w.compare} onClick={targets.compare} />}
          {targets?.years && <Button label={w.years} onClick={targets.years} />}
          {targets?.newer && <Button label={w.newer} onClick={targets.newer} />}
        </div>
        <dl className="flex flex-wrap gap-3">
          {item.figures.slice(0, 3).map((figure, i) => <div key={i} className="rounded-ui-card border border-line p-ui-card">
            <dt><TextLink label={figure.label} onClick={() => setPicked(figure)} /></dt>
            <dd className="font-semibold">{figureText(figure)}</dd>
          </div>)}
        </dl>
        {item.assumed_because.map((why, i) => <p key={i}>{why}</p>)}
        {details && <Credit reference={details} />}
        {saved.data && <SavedCredit meta={saved.data.meta} />}
        {groupLabels.map(title => {
          const rows = item.figures.map((figure, i) => ({ id: String(i), figure })).filter(row => groupOf(row.figure) === title)
          return <Row key={title} title={title} empty={rows.length ? undefined : w.noData}>
            {rows.length > 0 ? <Figures title={title} rows={rows} entry={item} pick={setPicked} Table={parts?.DataTable} /> : undefined}
          </Row>
        })}
        <Row title={w.used} empty={usage?.length ? undefined : w.usesNotKnown}>
          {usage?.length ? <ul>{usage.map((place, i) => <li key={i}>{place.open ? <TextLink label={place.name} onClick={place.open} /> : place.name}</li>)}</ul> : undefined}
        </Row>
        <Row title={w.versions} empty={versions?.length || item.origin_version != null ? undefined : w.versionsNotKnown}>
          {versions?.length || item.origin_version != null ? <div>
            {item.origin_version != null && <p>{w.currentVersion(item.origin_version)}</p>}
            {versions?.length ? <ul>{versions.map((version, i) => <li key={i}>
              {version.open ? <TextLink label={version.label} onClick={version.open} /> : version.label}
            </li>)}</ul> : <p>{w.versionsNotKnown}</p>}
          </div> : undefined}
        </Row>
        {picked && <Dialog title={w.viewValue} open onClose={() => setPicked(null)}>
          <ValuePage name={picked.label} library={picked} mark={item.mark}
            {...(picked.pack_key && projectValues && Object.prototype.hasOwnProperty.call(projectValues, picked.pack_key) ? projectValues[picked.pack_key] : {})} />
        </Dialog>}
      </>
    )}
  </section>
}

export function Entry(props: EntryProps) {
  return <LibraryEntry key={JSON.stringify([props.scope, props.id])} {...props} />
}
