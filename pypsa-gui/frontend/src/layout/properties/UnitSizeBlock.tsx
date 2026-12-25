// The unit size of a generator's or Link's form (E4-56): how much of the plant fails at once in the reliability
// studies. It is kept in the solver settings, not in the network, so it has its own Save.
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { isAxiosError } from 'axios'
import { Save } from 'lucide-react'
import { unitSizeApi, type UnitSizeClass, type UnitSizeEntry } from '../../api/unitSize'
import { AssumedChip } from '../../components/AssumedChip'
import { Btn } from '../../components/PageKit'
import { useUIStore } from '../../store/uiStore'
import { errorText } from '../../utils/errorText'
import { nk } from '../../utils/queryKeys'
import { Section } from './cardKit'

const mw = (v: number) => `${v.toLocaleString(undefined, { maximumFractionDigits: 2 })} MW`

/** What is wrong with a typed size; null when it can be saved. Empty takes the size out. */
export function sizeProblem(text: string): string | null {
  const t = text.trim()
  if (t === '') return null
  const v = Number(t)
  return Number.isFinite(v) && v > 0 ? null : 'Enter a number of MW above 0, or leave it empty.'
}

/** How the studies count the plant now, in one sentence. */
export function countedAs(e: UnitSizeEntry): string {
  if (e.units === null) return ''
  if (e.units === 0) return 'No capacity yet: the units are counted once it has one.'
  const from = e.unit_mw === null ? e.elsewhere[0] : undefined
  if (e.unit_mw === null && !from) return `No size entered: all ${mw(e.capacity_mw)} count as one unit and fail together.`
  const count = e.units === 1 ? 'one unit' : `${e.units} units`
  return `Counts as ${count}${from ? `${e.units === 1 ? '' : ` of up to ${mw(from.mw)}`}, from ${from.place}` : ''}.`
}

export default function UnitSizeBlock({ component, name }: { component: UnitSizeClass; name: string }) {
  const project = useUIStore(s => s.currentProject)
  const qc = useQueryClient()
  // Under the assets' own key, so an edit of the asset reads it again.
  const key = nk(project, component === 'Link' ? 'links' : 'generators', 'unitSize', name)
  const { data, error, isFetching, refetch } = useQuery({ queryKey: key, queryFn: () => unitSizeApi.read(component, name), retry: false })
  const [draft, setDraft] = useState<string | null>(null)
  const save = useMutation({
    mutationFn: (text: string) =>
      unitSizeApi.save(component, name, text.trim() === '' ? null : Number(text), data!.unit_mw),
    onSuccess: fresh => {
      qc.setQueryData(key, fresh)
      setDraft(null)
      void qc.invalidateQueries({ queryKey: nk(project, 'solverConfig') })
    },
  })
  if (!data && error) {
    const reason = errorText(error, '')
    return (
      <div data-testid="unit-size-block">
        <Section title="Units">
          <p role="alert" className="text-[12px] text-danger flex flex-wrap gap-2 items-center" data-testid="unit-size-unread">
            {reason ? `The unit size could not be read: ${reason}` : 'The unit size could not be read.'}
            <Btn onClick={() => void refetch()} disabled={isFetching}>Try again</Btn>
          </p>
        </Section>
      </div>
    )
  }
  // An asset the studies draw no outages for has no units to count, unless a size is still kept for it.
  if (!data || (!data.counted && data.unit_mw === null)) return null

  const text = draft ?? (data.unit_mw === null ? '' : String(data.unit_mw))
  const problem = sizeProblem(text)
  const edited = draft !== null && draft.trim() !== (data.unit_mw === null ? '' : String(data.unit_mw))
  const id = `unit-size-${component}-${name}`
  const unused = data.unit_mw === null ? [] : data.elsewhere.filter(e => e.assumed)
  return (
    <div data-testid="unit-size-block">
      <Section title="Units">
        <label htmlFor={id} className="text-[12px] text-text">Unit size (MW)</label>
        <div className="flex gap-2 items-center mt-0.5" data-field="unit_size_mw">
          <input id={id} inputMode="decimal" value={text} aria-invalid={!!problem} aria-describedby={`${id}-note`}
            onChange={e => { setDraft(e.target.value); save.reset() }}
            className="min-w-0 flex-1 px-2 py-1 text-[12px] border border-border rounded bg-bg focus:outline-none focus:border-accent" />
          <Btn onClick={() => save.mutate(text)} disabled={!edited || !!problem || save.isPending}>
            <Save size={13} /> Save size
          </Btn>
        </div>
        <div id={`${id}-note`} className="text-[11px] text-muted mt-1 grid gap-0.5">
          <p>
            How much fails at once in the reliability studies. A solve with a firm power rule uses it too.
            {component === 'Link' && ' In MW of what the Link takes in, like its rating.'}
          </p>
          {!data.problem && (
            <p className="text-text" data-testid="unit-size-count">
              {countedAs(data)} {data.assumed && data.units !== 0 && <AssumedChip bare />}
            </p>
          )}
          {data.also.map(c => <p key={c}>The {c === 'Link' ? 'Link' : 'generator'} of the same name uses this size too.</p>)}
          {unused.map(e => <p key={e.place}>Not used: {mw(e.mw)}, assumed in {e.place}.</p>)}
        </div>
        {data.problem && <p role="alert" className="text-[12px] text-danger mt-1" data-testid="unit-size-problem">{data.problem}</p>}
        {problem && <p role="alert" className="text-[12px] text-danger mt-1">{problem}</p>}
        {save.isError && (
          <p role="alert" className="text-[12px] text-danger mt-1 flex flex-wrap gap-2 items-center" data-testid="unit-size-refusal">
            {errorText(save.error, 'The size was not saved.')}
            {isAxiosError(save.error) && save.error.response?.status === 409
              ? <Btn onClick={() => { save.reset(); setDraft(null); void qc.invalidateQueries({ queryKey: key }) }}>Reload</Btn>
              : <Btn onClick={() => save.mutate(text)}>Try again</Btn>}
          </p>
        )}
      </Section>
    </div>
  )
}
