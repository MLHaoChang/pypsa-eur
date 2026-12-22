// Step 2 — Site (guided-mode spec §5.3): what the study needs to know about
// the site, in words, read from GET /results/eh_readiness. Every gap has a fix
// button that hands a §5.7 request to the assistant; the one choice is the
// site type (the archetype pack).
//
// Off-grid (P24-BE gate N4): the pack islands the import, so a tagged tie is
// "normally open", not a grid connection with a rating, and its missing
// outage data is not a gap — the island is studied without it.
import { SkeletonLines } from '../../../components/Skeleton'
import { useEffect, useRef } from 'react'
import { useUIStore } from '../../../store/uiStore'
import type { BessRole, EhArchetype, EhReadiness, EhTemplateMeta } from '../../../api/simulation'
import Kpi from '../../../components/Kpi'
import Explain from '../../../components/Explain'
import { kpiFigure } from '../../../utils/format'
import { useHubDesignStore } from '../hubDesignStore'
import { useReliabilityGoal } from '../../../hooks/useReliabilityGoal'
import { SiteTypeSelect } from '../../../components/reliabilityGoal/SiteTypeSelect'
import { siteFixText, type SiteFix } from '../delegate'
import { bessRoleWord } from '../../../plainNames'
import { CardShell, DelegateButton } from '../shared/CardShell'
import { Term, type TermKey } from '../shared/Term'
import { useConnectionLimit, useEnergization, useHubReadiness, useHubStudy, useHubTemplate } from '../useHubData'
import { displayName } from '../../../utils/displayName'
import { openBackgroundHarmonicsEditor, openConnectionLimitEditor, openContingencyListEditor, openFlowTargetInPlace } from '../../../layout/flowNavigation'
import { BackgroundHarmonicsSummary } from '../../../components/gridReadiness/BackgroundHarmonicsRow'
import { ContingencyListSummary } from '../../../components/gridReadiness/ContingencyListRow'
import { useCapacityUnit, useImportLinks, useStagedConnection } from '../../../components/gridReadiness/ConnectionLimits'
import type { Link } from '../../../api/types'
import type { FlowEnergization, FlowTarget } from '../../../api/flow'
import { energizationRows } from '../../../components/gridReadiness/EnergizationRows'
import { EnergizationTimeline } from '../../../components/gridReadiness/EnergizationTimeline'
import { withLedgerWords } from '../../../catalogue/fieldWords'
import { GridConnectionCard } from '../../../components/gridReadiness/GridConnectionCard'
import { GridReadinessScorecard, useGridReadiness, useScorecardOpen }
  from '../../../components/gridReadiness/GridReadinessScorecard'

// The site type is the stored reliability goal's (W3b-R): one select, also at
// the top of Expert's Connection & grid panel.
export { SITE_TYPES } from '../../../components/reliabilityGoal/SiteTypeSelect'

const mw = (v: number) => `${Number(v.toPrecision(6))} MW`

/** The SCR gate's own words for inverters a solve has not sized yet (`scr_gate.py`). */
const SCR_FILLS_AFTER_RUN = 'This fills in after the run.'

interface Row { value: string; gap: boolean; fix?: string; link?: { label: string; target: FlowTarget } }

/** One sentence per battery role (DC chain 04), in this order: [role, they do, it does]. The role's name is
 *  the shared word map's (`bessRoleWord`), the same words as the Expert column and select. */
const BESS_ROLE_SENTENCE: [Exclude<BessRole, ''>, string, string][] = [
  ['load_side', 'They smooth the load and ride through outages.', 'It smooths the load and rides through outages.'],
  ['generation_side', 'They shift energy and hold reserve.', 'It shifts energy and holds reserve.'],
  ['both', 'They smooth the load, ride through outages, shift energy and hold reserve.',
    'It smooths the load, rides through outages, shifts energy and holds reserve.'],
]
/** Names shown before the rest fold into "(N more)". */
const NAMES_SHOWN = 5

/** Plain names, comma-separated, the sixth on folded (UX 40 on DC 04). */
export function foldedNames(ids: string[]): string {
  const shown = ids.slice(0, NAMES_SHOWN).map(displayName).join(', ')
  return ids.length > NAMES_SHOWN ? `${shown} (${ids.length - NAMES_SHOWN} more)` : shown
}

/** The battery-role row: one sentence per role present, grouped by role. A battery with no role is a gap (the
 *  study treats it as generation side until one is set, or as load side when its Store is flagged
 *  smoothing_tier: `derived`, DC chain 73b; a set role that contradicts that flag is `contradicted`, which the
 *  study refuses, DC chain 73d), with the assistant's fix and a link to the battery's own role
 *  field. None when the network uses no roles (`bess_roles` null). */
function bessRoleRow(r: EhReadiness): Row | undefined {
  const b = r.bess_roles
  if (!b) return undefined
  const sentences = BESS_ROLE_SENTENCE.flatMap(([role, they, it]) => {
    const ids = Object.keys(b.units).filter(u => b.units[u] === role)
    return ids.length ? [`${bessRoleWord(role)}: ${foldedNames(ids)}. ${ids.length > 1 ? they : it}`] : []
  })
  const n = b.missing.length
  const derived = new Set(b.derived ?? [])
  const contradicted = new Set(b.contradicted ?? [])
  const unset = b.missing.filter(u => !derived.has(u) && !contradicted.has(u))
  const tier = b.missing.filter(u => derived.has(u))
  const clash = b.missing.filter(u => contradicted.has(u))
  if (unset.length) {
    const k = unset.length
    sentences.push(`${k} ${k > 1 ? 'batteries' : 'battery'} without a role: ${foldedNames(unset)}. `
      + `The study treats ${k > 1 ? 'them' : 'it'} as generation side until a role is set.`)
  }
  if (tier.length) {
    const k = tier.length
    sentences.push(`${k} ${k > 1 ? 'batteries' : 'battery'} without a role: ${foldedNames(tier)}. `
      + `${k > 1 ? 'They smooth the load, so the study treats them' : 'It smooths the load, so the study treats it'}`
      + ' as load side until a role is set.')
  }
  if (clash.length) {
    const k = clash.length
    sentences.push(`${k} ${k > 1 ? 'batteries with conflicting roles' : 'battery with a conflicting role'}: `
      + `${foldedNames(clash)}. ${k > 1
        ? 'They smooth the load, but their roles do not, so the study stops until the roles are changed.'
        : 'It smooths the load, but its role does not, so the study stops until the role is changed.'}`)
  }
  return {
    value: sentences.length ? sentences.join(' ') : 'no batteries', gap: n > 0,
    fix: n ? siteFixText('bess_role', n) : undefined,
    link: n ? { label: n > 1 ? 'Set roles' : 'Set role', target: {
      section: 'assets', panel: null, component: 'StorageUnit', entity: b.missing[0], field: 'eh_bess_role',
      entityLabel: displayName(b.missing[0]) } } : undefined,
  }
}

/** The rows in words; the battery-role row only when the network uses roles. Exported for the smoke's
 *  expectations. */
/** `limitMw`: the connection limit the server reads from the network (`useConnectionLimit`), never
 *  readiness's own sum of the links' capacity (GK B (64) 4). */
export function siteRows(r: EhReadiness, archetype: EhArchetype,
  limitMw: number | null = null): Record<Exclude<SiteFix, 'bess_role'>, Row> & { bess_role?: Row } {
  const island = archetype === 'off_grid'
  const links = r.import?.links ?? []
  // Plain names in Guided, never the raw ids (UX S6, G1).
  const names = (ids: string[]) => ids.map(displayName).join(', ')
  const grid: Row = island
    ? { value: links.length
      ? `${names(links)} — normally open; the study runs the site as an island`
      : 'none — the study runs the site as an island', gap: false }
    : links.length
      ? { value: `${names(links)}${limitMw != null ? ` (${mw(limitMw)}${
          r.import_firm_mw != null && r.import_firm_mw < limitMw
            ? `; ${mw(r.import_firm_mw)}${r.import_firm_period ? ` in ${r.import_firm_period},` : ''} until fully energized`
            : ''})` : ''}${r.import_unsized?.length ? '. Its size is not known yet: the run decides it' : ''}`, gap: false }
      : { value: 'none tagged', gap: true, fix: siteFixText('grid') }

  const crit = r.critical_buses ?? []
  const critical: Row = crit.length
    ? { value: `${names(crit)}: everything on ${crit.length > 1 ? 'these buses' : 'this bus'} keeps power`, gap: false }
    : { value: 'none tagged', gap: true, fix: siteFixText('critical') }

  const scr = r.scr?.status
  const strength: Row = scr === 'ok' ? { value: 'data present', gap: false }
    : scr === 'not_required' ? { value: 'not needed for this site type', gap: false }
      // Inverters not sized yet: the run sizes them, so there is nothing to fix before it (coherence 07, S7).
      : r.scr?.note?.includes(SCR_FILLS_AFTER_RUN)
        ? { value: 'final after the run, which sizes the new inverters', gap: true }
        : { value: `data missing${r.scr?.note ? `: ${r.scr.note}` : ''}`, gap: true,
          fix: siteFixText('strength') }

  const ou = r.outage_units
  const missing = (ou?.missing ?? []).filter(m =>
    !(island && m.class === 'Link' && links.includes(m.name)))
  const outage: Row = !ou ? { value: 'not reported', gap: false }
    : missing.length
      ? { value: `${ou.count} units — ${missing.length} without outage data`, gap: true,
        fix: siteFixText('outage', missing.length) }
      : { value: `${ou.count} units`, gap: false }

  return { grid, critical, strength, outage, bess_role: bessRoleRow(r) }
}

const ROW_META: { k: SiteFix; term: TermKey; label: string }[] = [
  { k: 'grid', term: 'grid_connection', label: 'Connection point' },
  { k: 'critical', term: 'critical_load', label: 'Must stay on' },
  { k: 'strength', term: 'grid_strength', label: 'Grid strength' },
  { k: 'outage', term: 'outage_data', label: 'Outage data' },
  { k: 'bess_role', term: 'bess_role', label: 'Battery roles' },
]

function SiteRow({ k, term, label, row }: {
  k: SiteFix; term: TermKey; label: string; row: Row
}) {
  return (
    <li className="flex flex-wrap items-center gap-2 text-[12px]">
      <span data-testid={`hub-site-${k}`} className="flex-1 min-w-[16rem]">
        <span className={`mr-1 ${row.gap ? 'text-warn' : 'text-success'}`}>{row.gap ? '!' : '✓'}</span>
        <Term k={term}>{label}</Term>: <span className="text-text">{row.value}</span>
      </span>
      {row.gap && row.fix && (
        <DelegateButton testId={`hub-site-fix-${k}`} text={row.fix} label="Fix with the assistant" hideWithoutAssistant />
      )}
      {row.gap && row.link && (
        // The manual path, which works without the assistant: the battery's own role field, Back to here.
        <span className="basis-full">
          <button type="button" data-testid={`hub-site-open-${k}`}
            onClick={() => openFlowTargetInPlace(row.link!.target)}
            className="text-[12px] text-accent underline disabled:opacity-50">{row.link.label} ›</button>
        </span>
      )}
    </li>
  )
}

/** The connection limit (template-e2e 02): read here, edited on the Connection limits line in the field
 *  drawer, the same editor Expert's Connection & grid shows. One row per import link. A staged site's
 *  link with an energization schedule reads its limit per period, edited as rows in that drawer
 *  (template-e2e 02b); a staged one without a schedule is shown with that reason and no Edit. */
export function ConnectionLimitRows() {
  // The import links themselves, the record the editor writes, so a save shows here at once.
  const links = useImportLinks()
  const staged = useStagedConnection()
  const schedules = useEnergization()
  return <>{links.map(l => (
    <ConnectionLimitRow key={l.name} link={l} named={links.length > 1} staged={staged}
      schedule={schedules.find(e => e.link === l.name)} />
  ))}</>
}

function ConnectionLimitRow({ link, named, staged, schedule }: {
  link: Link; named: boolean; staged: boolean; schedule?: FlowEnergization
}) {
  const unit = useCapacityUnit(link.name)
  // No Edit while the project is read-only (another user's edit lock, or a solve).
  const readOnly = useUIStore(s => s.readOnly)
  if (schedule) {
    return (
      <li className="flex flex-wrap items-center gap-2 text-[12px]">
        <span data-testid="hub-site-connection-limit" className="flex-1 min-w-[16rem]">
          <span className="mr-1 text-success">✓</span>
          {`Connection limit (${unit})${named ? ` · ${displayName(link.name)}` : ''}`}:
          {/* One row per period; the energization schedule is this, not a second line (coherence 07). */}
          <ul className="ml-4 mt-0.5 flex flex-col">
            {energizationRows(schedule).map(r => (
              <li key={r.period} data-testid={`hub-site-connection-limit-${r.period}`}
                className="text-text tabular-nums">{r.label}: {r.value}</li>
            ))}
          </ul>
        </span>
        {!readOnly && (
          <button type="button" data-testid="hub-site-connection-limit-edit"
            onClick={openConnectionLimitEditor}
            className="shrink-0 text-[11px] text-text underline disabled:opacity-50">
            Edit ›
          </button>
        )}
      </li>
    )
  }
  return (
    <li className="flex flex-wrap items-center gap-2 text-[12px]">
      <span data-testid="hub-site-connection-limit" className="flex-1 min-w-[16rem]">
        <span className="mr-1 text-success">✓</span>
        Connection limit{named ? ` · ${displayName(link.name)}` : ''}:{' '}
        <span className="text-text">{`${Number(link.p_nom.toPrecision(6))} ${unit}`}</span>
        {staged && <span className="text-muted"> (set per period by the energization schedule)</span>}
      </span>
      {!staged && (
        <button type="button" data-testid="hub-site-connection-limit-edit"
          onClick={openConnectionLimitEditor}
          className="shrink-0 text-[11px] text-text underline disabled:opacity-50">
          Edit ›
        </button>
      )}
    </li>
  )
}

/** "3.6 MW" at the tile rounding, without padding zeros. */
const mwText = (x: number) => `${kpiFigure(String(x), 'MW').value.replace(/\.0+$|(\.\d*?)0+$/, '$1')} MW`

/** The generic site's must-stay-on load as entered: "3.6 MW in 2030 · 30 % of peak"
 *  (data inside one line split with "·"). Null without a positive share, never "0 %".
 *  The Results card states the same words (te-24), so the two cannot disagree. */
export function genericCritical(t: EhTemplateMeta): string | null {
  const p = t.params
  if (!t.site_type || !p || !(p.critical_share > 0) || !p.stages.length) return null
  const last = p.stages[p.stages.length - 1]
  return `${mwText(p.critical_share * last.peak_mw)} in ${last.year} · `
    + `${Math.round(p.critical_share * 100)} % of peak`
}

/** The generic site's load and connection schedule, read-only: everything
 *  the form asked is shown here, never asked again (G2). */
function SiteSchedule({ template }: { template: EhTemplateMeta }) {
  const setSiteSeed = useHubDesignStore(s => s.setSiteSeed)
  const setStep = useHubDesignStore(s => s.setStep)
  const p = template.params
  if (!p) return null
  const avail = new Map((template.energization ?? []).map(e => [e.year, e.available_import_mw]))
  return (
    <section data-testid="hub-site-schedule" aria-label="Load and grid connection"
      className="flex flex-col gap-2">
      <p data-testid="hub-site-kind" className="text-[12px] text-text">
        <span className="text-muted">Site type:</span> {template.site_type_label ?? template.site_type}
      </p>
      <div className="flex flex-wrap items-start gap-3">
        <table className="text-[12px]">
          <thead>
            <tr className="text-left text-muted">
              <th className="pr-4 font-normal">Year</th>
              <th className="pr-4 font-normal">Peak load (MW)</th>
              <th className="font-normal">Available from grid (MW)</th>
            </tr>
          </thead>
          <tbody>
            {p.stages.map(s => (
              <tr key={s.year} data-testid={`hub-site-stage-${s.year}`}>
                <td className="pr-4">{s.year}</td>
                <td className="pr-4">{mwText(s.peak_mw).replace(' MW', '')}</td>
                <td>{mwText(avail.get(s.year) ?? p.connection_mw).replace(' MW', '')}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <div className="w-44">
          <Kpi testId="hub-site-connection" label="Connection limit" value={String(p.connection_mw)}
            unit="MW" basis="once fully energized" />
        </div>
      </div>
      <Explain origin="computed" text={[
        'Synthetic illustrative numbers unless you set them.',
        (template.ledger ?? []).some(r => r.item === 'power factor and load damping')
          ? 'The electrical studies assume power factor 0.98 and no load damping.' : '',
      ].filter(Boolean).join(' ')} />
      <button type="button" data-testid="hub-site-new-from-values"
        onClick={() => {
          setSiteSeed({ params: p, entered: template.entered ?? [] })
          setStep('start', { user: true })
        }}
        className="self-start text-[12px] text-accent hover:underline">
        Start a new project from these values
      </button>
    </section>
  )
}

export function SiteCard() {
  const { running, isPending: studyPending } = useHubStudy()
  const { template, isPending: templatePending } = useHubTemplate()
  const { archetype } = useReliabilityGoal()
  const { readiness, isError } = useHubReadiness(template, running,
    !studyPending && !templatePending)
  const limitMw = useConnectionLimit()?.mw ?? null
  const rows = readiness ? siteRows(readiness, archetype, limitMw) : null
  // A generic site says what was entered, not a bus name (UX G2 note 7).
  const critical = template ? genericCritical(template) : null
  if (rows && critical) rows.critical = { value: critical, gap: false }

  return (
    <CardShell step="site" testId="hub-card-site" title="Site" next="goal">
      <SiteTypeSelect mode="guided" testId="hub-site-type" disabled={running}
        label={<Term k="site_type">Connection type</Term>} />

      {template?.site_type && <SiteSchedule template={template} />}

      <div data-testid="hub-site-readiness" className="flex flex-col gap-2">
        {running ? (
          <p data-testid="hub-site-paused" className="text-[12px] text-muted">
            Readiness is paused while the study runs
          </p>
        ) : rows ? (
          <ul className="flex flex-col gap-2">
            {ROW_META.map(m => {
              const row = rows[m.k]
              return row && <SiteRow key={m.k} {...m} row={row} />
            })}
            {archetype !== 'off_grid' && <BackgroundHarmonicsSummary onEdit={openBackgroundHarmonicsEditor} />}
            {archetype !== 'off_grid' && <ContingencyListSummary onEdit={openContingencyListEditor} />}
          </ul>
        ) : (
          isError ? (
            <p className="text-[12px] text-muted">
              The site check could not be read: ask the assistant for help.
            </p>
          ) : <SkeletonLines what="the site check" rows={3} testId="hub-site-loading" />
        )}
      </div>

      {!running && (
        <GridConnectionCard mode="guided"
          limits={archetype !== 'off_grid' ? <ConnectionLimitRows /> : undefined} />
      )}
      {!running && <SiteGridReadiness template={template} />}
    </CardShell>
  )
}

/** The grid-readiness scorecard in Guided (DC 02), collapsed under the Site
 *  rows: plain words, no jump out of Guided, Ask on each row. Paused while
 *  the study runs, like the rows above. */
function SiteGridReadiness({ template }: { template: EhTemplateMeta | null }) {
  const { data } = useGridReadiness()
  const open = useScorecardOpen(s => s.open['guided:card'] ?? false)
  const toggle = useScorecardOpen(s => s.toggle)
  // "Readiness › Grid readiness ›" asks for the scorecard: scroll to it once mounted.
  const gridRequest = useUIStore(s => s.gridReadinessRequest)
  const sectionRef = useRef<HTMLElement>(null)
  useEffect(() => {
    if (!gridRequest || !data) return
    sectionRef.current?.scrollIntoView({ block: 'start' })
    useUIStore.getState().clearGridReadinessRequest()
  }, [gridRequest, data])
  if (!data) return null
  // The catalogue's words for the fields a row points at (UX: no item ids).
  const fieldWords = withLedgerWords(template?.ledger)
  return (
    <section ref={sectionRef} data-testid="hub-site-grid-readiness" className="flex flex-col rounded border border-border">
      <button type="button" aria-expanded={open} data-testid="hub-site-grid-readiness-toggle"
        onClick={() => toggle('guided:card', false)}
        className="flex items-center gap-1 px-3 py-2 text-left text-[12px] text-text">
        <span className="font-semibold">Scorecard</span>
        <span className="text-muted" aria-hidden>{open ? '\u2212' : '+'}</span>
      </button>
      {open && <GridReadinessScorecard data={data} mode="guided" fieldWords={fieldWords} />}
      {open && <EnergizationTimeline />}
    </section>
  )
}
