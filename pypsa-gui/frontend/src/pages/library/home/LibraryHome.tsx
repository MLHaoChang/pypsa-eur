// SPDX-License-Identifier: MIT
import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { Band } from '../../../ui/Band'
import { Button } from '../../../ui/Button'
import { CheckBox } from '../../../ui/Choice'
import { ChoiceCard, ChoiceCards } from '../../../ui/ChoiceCard'
import { Field } from '../../../ui/Field'
import { Heading } from '../../../ui/Heading'
import { ListRow } from '../../../ui/ListRow'
import { libraryWords as w } from '../../../texts/pages/library'
import { libraryKeys, shelfIds, shelvesApi, type Hit, type ShelfId } from '../api'
import { LibraryEntries, shelfSymbols, useShelves, type LibraryPageProps } from '../shelf/Shelf'

interface LibraryHomeProps extends LibraryPageProps {
  onOpenShelf: (shelf: ShelfId) => void
  /** For fit searches the caller applies the filter before the result cap. */
  search?: (text: string, fits: boolean, signal?: AbortSignal) => Promise<{ hits: readonly Hit[] }>
  targets?: Partial<Record<keyof typeof w.actions, () => void>>
}

export function LibraryHome({ onOpenShelf, search, targets, ...props }: LibraryHomeProps) {
  const [params, setParams] = useSearchParams()
  const urlText = params.get('q') ?? ''
  const [draft, setDraft] = useState(urlText)
  const { project, viewOnly, parts: { Empty, Loading } } = props
  const text = urlText.trim()
  const fits = !!project && !!search && params.get('fit') === '1'
  const setOnlyFits = (value: boolean) => {
    const next = new URLSearchParams(params)
    if (value) next.set('fit', '1')
    else next.delete('fit')
    setParams(next, { replace: true })
  }
  const shelves = useShelves(props.scope, props.read)
  const results = useQuery({
    queryKey: libraryKeys.search(props.scope, text, project?.id ?? null, fits),
    queryFn: ({ signal }) => search ? search(text, fits, signal) : shelvesApi.search(text, signal),
    enabled: !!text,
  })
  const commit = () => {
    if (draft === urlText) return
    const next = new URLSearchParams(params)
    if (draft.trim()) next.set('q', draft)
    else next.delete('q')
    setParams(next)
  }

  useEffect(() => setDraft(urlText), [urlText])
  useEffect(() => {
    if (draft === urlText) return
    const timer = window.setTimeout(commit, 300)
    return () => window.clearTimeout(timer)
  }, [draft, urlText, params, setParams])

  const pending = text ? results.isPending : shelves.isPending
  const failed = text ? results.isError : shelves.isError
  const retry = () => { void (text ? results.refetch() : shelves.refetch()) }
  const unreadable = shelves.data?.unreadable

  return (
    <section className="mx-auto flex max-w-ui-page flex-col gap-ui-card p-ui-card">
      <Heading level={1} text={w.title} subtitle={w.subtitle} />
      {viewOnly && <Band kind="viewOnly" text={viewOnly} />}
      <form className="flex flex-wrap items-center gap-ui-card" onSubmit={event => { event.preventDefault(); commit() }}>
        <div className="min-w-0 grow basis-ui-input">
          <Field id="library-query" label={w.search} input={{ type: 'text', placeholder: w.searchHint }} value={draft} onChange={setDraft} />
        </div>
        <Button label={w.search} type="submit" onClick={() => {}} />
        <CheckBox label={w.fits} checked={fits} onChange={setOnlyFits}
          disabled={!project ? w.noProject : !search ? w.noFitSearch : undefined} />
      </form>
      {!!unreadable && <p role="status">{w.unreadable(unreadable)}</p>}
      {text && shelves.isError && <Loading state="unreadable" what={w.totalsError} onRetry={() => void shelves.refetch()} />}
      {pending ? <Loading state="loading" what={w.librarySubject} /> : failed ?
        <Loading state="unreadable" what={text ? w.searchError : w.error} onRetry={retry} /> : text ?
          (results.data?.hits.length ? <>
            <p role="status">{w.ranked(results.data.hits.length)}</p>
            <LibraryEntries {...props} rows={results.data.hits} />
          </> : <Empty text={fits ? w.noFits : w.noResults}
            action={fits ? { label: w.showAll, onClick: () => setOnlyFits(false) } : undefined} />) :
          shelves.data && <>
            <ChoiceCards label={w.shelves} starts>
              {shelfIds.map(id => {
                const Symbol = shelfSymbols[id]
                const counts = shelves.data!.counts[id]
                return <ChoiceCard key={id} title={w.sections[id].title} text={w.sections[id].blurb}
                  detail={w.shelfCounts(counts.total, counts.sourced, counts.assumed, counts.yours)}
                  picture={<span className="flex min-h-ui-row items-center justify-center bg-panel"><Symbol aria-hidden="true" /></span>}
                  onSelect={() => onOpenShelf(id)} />
              })}
            </ChoiceCards>
            {targets?.newer && <ListRow title={w.actions.newer} onOpen={targets.newer} />}
            {targets?.quality && <ListRow title={w.actions.quality} onOpen={targets.quality} />}
            {targets?.add && !viewOnly && <ListRow title={w.actions.add} onOpen={targets.add} />}
          </>}
    </section>
  )
}
