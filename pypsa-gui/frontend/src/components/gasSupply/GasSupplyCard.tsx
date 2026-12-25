// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// E4-42: the one "Gas supply" card, in Guided's Site step and Expert's Connection & grid. Absent while no machine
// of the site runs on piped gas. Every change saves at once, for the whole site.
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { gasSupplyApi, type GasCut, type GasSupply, type GasSupplyEdit } from '../../api/gasSupply'
import type { RangeEnd } from '../../api/assumedRanges'
import { errorText } from '../../api/campusElectrical'
import { useUIStore } from '../../store/uiStore'
import { openParameter } from '../../catalogue/openParameter'
import { openGasSupply } from '../../layout/flowNavigation'
import { nk } from '../../utils/queryKeys'
import { invalidateNetworkQueries } from '../../utils/projectActions'
import { countryName } from '../../pages/admin/liveFetchWords'

const ANSWERS: [GasCut, string][] = [['yes', 'Yes'], ['no', 'No'], ['', 'Not known']]
/** ISO 3166-1 alpha-2, without the few that are not a site's country. */
const COUNTRIES = ('AD AE AF AG AL AM AO AR AT AU AZ BA BB BD BE BF BG BH BI BJ BN BO BR BS BT BW BY BZ CA CD CF CG CH CI CL CM '
  + 'CN CO CR CU CV CY CZ DE DJ DK DM DO DZ EC EE EG ER ES ET FI FJ FR GA GB GD GE GH GM GN GQ GR GT GW GY HK HN HR HT HU ID IE '
  + 'IL IN IQ IR IS IT JM JO JP KE KG KH KR KW KZ LA LB LK LR LS LT LU LV LY MA MD ME MG MK ML MM MN MR MT MU MV MW MX MY MZ NA '
  + 'NE NG NI NL NO NP NZ OM PA PE PG PH PK PL PR PS PT PY QA RO RS RU RW SA SC SD SE SG SI SK SL SN SO SR SS SV SY SZ TD TG TH '
  + 'TJ TM TN TR TT TW TZ UA UG US UY UZ VE VN XK YE ZA ZM ZW').split(' ')

export const gasSupplyKey = (project: string | null) => nk(project, 'gasSupply')

export function useGasSupply() {
  const project = useUIStore(s => s.currentProject)
  return useQuery({ queryKey: gasSupplyKey(project), queryFn: gasSupplyApi.get, enabled: !!project, retry: false })
}

const INPUT = 'rounded border border-border bg-bg px-2 py-1 text-[12px] text-text disabled:opacity-50'
const HELP = 'text-[11px] text-muted'

const yearly = (end: RangeEnd) => Number((end.failures_per_year * end.repair_hours).toPrecision(2))

function CaseLine({ name, end }: { name: string; end: RangeEnd }) {
  return (
    <p className={HELP} data-testid={`gas-supply-${name.toLowerCase()}`}>
      {name}: {yearly(end)} h a year without gas. {end.source}.
    </p>
  )
}

/** Both or neither; an empty pair takes the country's figures back. */
export function ownRecordProblem(rate: string, hours: string): string | null {
  if (!rate.trim() && !hours.trim()) return null
  if (!rate.trim() || !hours.trim()) return 'Enter both, or leave both empty.'
  if (!(Number(rate) >= 0)) return 'Failures a year must be 0 or more.'
  if (!(Number(hours) > 0)) return 'Hours without gas must be above 0.'
  return Number(rate) * Number(hours) < 8760 ? null : 'These leave no hour of the year with gas.'
}

function OwnRecord({ data, disabled, save }: { data: GasSupply; disabled: boolean; save: (e: GasSupplyEdit) => void }) {
  const [rate, setRate] = useState(data.outages_per_year?.toString() ?? '')
  const [hours, setHours] = useState(data.outage_hours?.toString() ?? '')
  const problem = ownRecordProblem(rate, hours)
  const number = (s: string) => (s.trim() ? Number(s) : null)
  const mixed = data.mixed.includes('outages_per_year') || data.mixed.includes('outage_hours')
  const changed = mixed || number(rate) !== data.outages_per_year || number(hours) !== data.outage_hours
  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex flex-wrap items-end gap-3">
        <label className="flex flex-col gap-0.5 text-[12px] text-text">Gas supply failures (per year)
          <input data-testid="gas-supply-rate" type="number" min={0} step="any" value={rate} disabled={disabled}
            onChange={e => setRate(e.target.value)} className={`${INPUT} w-28`} />
        </label>
        <label className="flex flex-col gap-0.5 text-[12px] text-text">Hours without gas per failure (h)
          <input data-testid="gas-supply-hours" type="number" min={0} step="any" value={hours} disabled={disabled}
            onChange={e => setHours(e.target.value)} className={`${INPUT} w-28`} />
        </label>
        <button type="button" data-testid="gas-supply-own-save" disabled={disabled || !changed || !!problem}
          onClick={() => save({ outages_per_year: number(rate), outage_hours: number(hours) })}
          className="rounded border border-border px-2 py-1 text-[12px] text-text disabled:opacity-50">Save</button>
      </div>
      <p className={HELP}>From your own records. Leave both empty to use the figures for the country.</p>
      {mixed && (
        <p data-testid="gas-supply-own-mixed" className="text-[11px] text-warn">
          Different records are set on the buses of this site. {data.good || !data.bad ? 'None of them can be used, so the figures for the country count.'
            : `The worst one counts: ${yearly(data.bad)} h a year without gas.`} Enter one here for the whole site, or save both empty.
        </p>
      )}
      {data.problem && !problem && (
        <p role="alert" data-testid="gas-supply-own-stored-problem" className="text-[11px] text-warn">
          A record on a bus of this site leaves no hour of the year with gas, so it does not count.
        </p>
      )}
      {problem && <p role="alert" data-testid="gas-supply-own-problem" className="text-[11px] text-warn">{problem}</p>}
    </div>
  )
}

/** Shown in place of the card and its line when the read failed: a link from a result must never open an empty drawer. */
function ReadFailed({ testId, again }: { testId: string; again: () => void }) {
  return (
    <p role="alert" data-testid={testId} className="text-[12px] text-text">
      The gas supply could not be read.{' '}
      <button type="button" className="text-link underline underline-offset-2" onClick={again}>Try again</button>
    </p>
  )
}

export function GasSupplyCard({ detailsOpen = false }: { detailsOpen?: boolean }) {
  const project = useUIStore(s => s.currentProject)
  const readOnly = useUIStore(s => s.readOnly)
  const qc = useQueryClient()
  const { data, isError, refetch } = useGasSupply()
  const save = useMutation({
    mutationFn: gasSupplyApi.save,
    onSuccess: now => { qc.setQueryData(gasSupplyKey(project), now); invalidateNetworkQueries(qc, project) },
  })
  if (!data && isError) return <ReadFailed testId="gas-supply-card-failed" again={() => void refetch()} />
  if (!data?.machines.length) return null
  const disabled = readOnly || save.isPending
  // The server gives no good case where a record of the user counts, also when the buses hold different ones.
  const own = data.good === null
  return (
    <section data-testid="gas-supply-card" aria-label="Gas supply"
      className="flex flex-col gap-2.5 rounded border border-border px-3 py-2">
      <h3 className="text-[12px] font-semibold text-text">Gas supply</h3>
      <fieldset className="flex flex-col gap-1" disabled={disabled}>
        <legend className="text-[12px] text-text">Does your gas contract let the supplier cut the supply?</legend>
        <div className="flex flex-wrap gap-4">
          {ANSWERS.map(([value, label]) => (
            <label key={value || 'unknown'} className="flex items-center gap-1 text-[12px] text-text">
              <input type="radio" name="gas-supply-cut" data-testid={`gas-supply-cut-${value || 'unknown'}`}
                checked={data.can_be_cut === value} onChange={() => save.mutate({ can_be_cut: value })} />
              {label}
            </label>
          ))}
        </div>
        <p className={HELP}>
          Such cuts can come just when the grid is short of power too. If you answer Yes, a goal counts as reached only if
          the site also reaches it without gas.
        </p>
        {data.mixed.includes('can_be_cut') && (
          <p data-testid="gas-supply-cut-mixed" className="text-[11px] text-warn">Different answers are set on the buses of this site. Choose one here for the whole site.</p>
        )}
      </fieldset>
      <div className="flex flex-col gap-1">
        <label className="flex flex-col gap-1 text-[12px] text-text">Country of the site
          <select data-testid="gas-supply-country" value={data.country ?? ''} disabled={disabled}
            onChange={e => save.mutate({ country: e.target.value })} className={`max-w-sm ${INPUT}`}>
            <option value="">Not set</option>
            {(data.country && !COUNTRIES.includes(data.country) ? [data.country, ...COUNTRIES] : COUNTRIES)
              .map(c => ({ c, name: countryName(c) })).sort((a, b) => a.name.localeCompare(b.name))
              .map(({ c, name }) => <option key={c} value={c}>{name}</option>)}
          </select>
        </label>
        <p className={HELP} data-testid="gas-supply-country-help">
          {own ? 'Not used: your own figures count.' : 'Decides how often the gas supply fails in the bad case.'}
        </p>
        {!own && data.country && !data.country_has_figure && (
          <p data-testid="gas-supply-country-no-figure" className={HELP}>No published figure for {countryName(data.country)}: the worst published one counts.</p>
        )}
        {data.mixed.includes('country') && (
          <p data-testid="gas-supply-country-mixed" className="text-[11px] text-warn">Different countries are set on the buses of this site. Choose one here for the whole site.</p>
        )}
      </div>
      <details open={detailsOpen || !!data.problem || data.mixed.includes('outages_per_year') || data.mixed.includes('outage_hours')} data-testid="gas-supply-details">
        <summary className="cursor-pointer text-[12px] text-text">Details</summary>
        <div className="mt-1.5 flex flex-col gap-1.5">
          {!own && data.good && <CaseLine name="Good" end={data.good} />}
          {!own && data.bad && <CaseLine name="Bad" end={data.bad} />}
          {/* Keyed on what is stored, so a saved record reloads the fields. */}
          <OwnRecord key={`${data.outages_per_year}:${data.outage_hours}`} data={data} disabled={disabled} save={save.mutate} />
        </div>
      </details>
      {save.isError && <p role="alert" className="text-[12px] text-danger">{errorText(save.error)}</p>}
    </section>
  )
}

const STATED: Record<GasCut, string> = {
  yes: 'the supplier may cut it', no: 'the supplier may not cut it', '': 'not stated whether the supplier may cut it',
}

/** The read-only line under "Backup and power". */
export function GasSupplyLine({ origin }: { origin: string }) {
  const { data, isError, refetch } = useGasSupply()
  if (!data && isError) return <ReadFailed testId="gas-supply-line-failed" again={() => void refetch()} />
  if (!data?.machines.length) return null
  return (
    <p data-testid="gas-supply-line" className="text-[12px] text-text">
      Gas supply: {data.mixed.includes('can_be_cut') ? 'different answers are set on the buses of this site' : STATED[data.can_be_cut ?? '']}.{' '}
      <button type="button" data-testid="gas-supply-line-open" className="text-link underline underline-offset-2"
        onClick={() => openGasSupply(origin)}>Set in Gas supply ›</button>
    </p>
  )
}

const POINTS_HERE = /^(.*?)([^.]* under Gas supply)\.$/s

/** A sentence of the server; one that ends by sending the user to the card carries the link in its place. */
/** The same for two cables that may fail together: the question is at the first one named. */
const POINTS_AT_CABLE = /^(.*only if “(.+?)”[ ,].*)(Say whether they share a trench or a board)\.\s*$/s

export function WithGasSupplyLink({ text }: { text: string }) {
  const cable = POINTS_AT_CABLE.exec(text)
  if (cable) {
    return (
      <>{cable[1]}
        <button type="button" data-testid="open-feeder-question" className="text-link underline underline-offset-2"
          onClick={() => openParameter({ entry: { scope: 'Link', model_name: 'shares_feeder_route' }, asset: cable[2] })}>{cable[3]} ›</button>
      </>
    )
  }
  const found = POINTS_HERE.exec(text)
  if (!found) return <>{text}</>
  return (
    <>{found[1]}{" "}
      <button type="button" data-testid="open-gas-supply" className="text-link underline underline-offset-2"
        onClick={() => openGasSupply()}>{found[2].trim()} ›</button>
    </>
  )
}
