import { openParameter } from '../../catalogue/openParameter'
import type { BatteryResult, BatteryUse, EhStage } from '../../api/simulation'
import { openSectionInGuided } from '../../layout/flowNavigation'
import { useUIStore } from '../../store/uiStore'
import { displayName } from '../../utils/displayName'
import { besideLole, inPeriod } from '../../utils/stageGoal'

const MAX_SHOWN = 5

/** The field that settles why a battery is not counted, by the engine's code; none where the project says "no control". */
function fieldToState(u: BatteryUse): { field: string; words: string } | null {
  if (u.code === 'no_control_stated') return { field: 'relief_control', words: 'State a control ›' }
  if (u.code === 'control_incomplete') return { field: u.missing?.[0] ?? 'relief_control', words: 'Complete the control ›' }
  if (u.code === 'connection_not_watched') return { field: 'relief_protects', words: 'Change what it watches ›' }
  return null
}

/** "With the battery's help" / "Without the automatic control": what the figure beside the result counts. */
function besideName(b: BatteryResult): string {
  if (b.beside?.id === 'without_control') return 'Without the automatic control'
  return b.uses.filter(u => u.use !== 'not_counted').length > 1 ? "With the batteries' help" : "With the battery's help"
}

/** A goal that only one of two results meets (with and without the batteries' help, or with empty and with full storage
 *  at the start), or whose other result is missing. */
export const undecidedText = (goal: { settle_reason: string | null; worst_stage?: EhStage | null }): string =>
  `Reliability goal not decided${inPeriod(goal.worst_stage)}${goal.settle_reason ? `: ${goal.settle_reason}` : ''}.`

/** The batteries of some results that these do not count after a failure, by name; null when they count them all. */
export function uncountedBatteries(results: (BatteryResult | null | undefined)[]): string[] | null {
  const uses = results.flatMap(b => Array.isArray(b?.uses) ? b.uses : []).filter(u => u && typeof u === 'object')
  const names = (use: BatteryUse['use']) => [...new Set(uses.filter(u => u.use === use).map(u => u.battery))]
  const held = names('held'), unknown = names('connection_unknown')
  const lines = [
    held.length && `Not counted while a grid connection is still in use: ${quoted(held)}.`,
    unknown.length && `Not counted after a failure, because the app can't tell which connection limits this site: ${quoted(unknown)}.`,
  ].filter((x): x is string => !!x)
  return lines.length ? lines : null
}

const quoted = (names: string[]): string => {
  const shown = names.slice(0, MAX_SHOWN).map(x => `“${x}”`)
  if (names.length > MAX_SHOWN) return `${shown.join(', ')} and ${names.length - MAX_SHOWN} more`
  return shown.length > 1 ? `${shown.slice(0, -1).join(', ')} and ${shown[shown.length - 1]}` : shown[0]
}

const lowerFirst = (s: string) => s.charAt(0).toLowerCase() + s.slice(1)

/** One muted line about how a result counts the batteries, for results that keep their help without a control. */
export function BatteryLine({ text }: { text: string | null | undefined }) {
  return text ? <p className="text-[10.5px] text-muted" data-testid="battery-line">{text}</p> : null
}

/** Whether a record's list of connections that are not known can be shown; a result without one has none. */
const readable = (unknown: unknown): boolean => unknown == null || (Array.isArray(unknown)
  && unknown.every(c => Array.isArray(c?.names) && c.names.every((x: unknown) => typeof x === 'string')))

/**
 * Under a reliability figure (BATTERY-RELIEF-2): the figure the other way where it differs, why a battery is not
 * counted with the field that settles it, and the rule itself folded. The sentences are the engine's own.
 * `unit`: the figure's unit; `perYear`: show the hub study's yearly figure, of `stage` alone in a plan
 * with several periods; `figureName`: its name, where the figure
 * itself does not stand right above.
 */
export function BatteryNote({ batteries, unit, perYear, stage, figureName }: {
  batteries: BatteryResult | null | undefined; unit: string; perYear?: boolean; figureName?: string
  stage?: EhStage | null
}) {
  const uiMode = useUIStore(st => st.uiMode)
  // A stored study may hold a damaged record: the figure above stands without this block.
  if (!batteries || !Array.isArray(batteries.uses) || !Array.isArray(batteries.notes) || !batteries.notes.length
    || batteries.notes.some(x => typeof x !== 'string') || batteries.uses.some(u => !u || typeof u !== 'object')
    || !readable(batteries.connection_unknown)) return null
  const { uses, notes, beside } = batteries
  const guided = uiMode === 'guided'
  const figure = perYear ? besideLole(batteries, stage) : beside?.lole_hours
  const unknown = !!batteries.connection_unknown?.length
  const noData = (batteries.connection_unknown ?? []).filter(c => c.cause === 'no_outage_data')
    .flatMap(c => c.names).slice(0, MAX_SHOWN)
  const rule = notes.slice(0, batteries.rule_notes ?? 0)
  const said = notes.slice(rule.length)
  const linkOf = (text: string) => {
    const u = uses.find(x => x.reason === text)
    const to = u && fieldToState(u)
    return u?.component && to ? { ...to, battery: u.battery, component: u.component } : null
  }
  // Its own sentence says why, not what follows from it; the others say both.
  const lead = (text: string) => uses.some(u => u.reason === text && (u.code === 'no_control_stated' || u.code === 'no_control'))
    ? `Not counted: ${lowerFirst(text)}` : text
  return (
    <div className="flex flex-col gap-1 text-[10.5px] text-muted" data-testid="battery-note">
      {typeof figure === 'number' && (
        <p data-testid="battery-beside">{figureName ? `${figureName}, ${lowerFirst(besideName(batteries))}` : besideName(batteries)}{perYear ? inPeriod(stage) : ''}: <span className="font-mono">{figure.toFixed(2)} {unit}</span></p>
      )}
      <Lines texts={said.slice(0, MAX_SHOWN)} linkOf={linkOf} lead={lead} warnFirst={unknown} />
      {noData.length > 0 && (
        <p className="flex flex-wrap gap-x-3">
          {noData.map(link => (
            <button key={link} type="button" className="text-accent underline"
              onClick={() => openParameter({ entry: { scope: 'Link', model_name: 'outage_rate_value' }, asset: link })}>
              Enter the outage data of {guided ? displayName(link) : link} ›
            </button>
          ))}
        </p>
      )}
      {guided && uses.some(u => u.use === 'off_grid') && (
        <p><button type="button" className="text-accent underline" onClick={() => openSectionInGuided('connection')}>
          Open Connection &amp; grid ›
        </button></p>
      )}
      {said.length > MAX_SHOWN && (
        <details>
          <summary className="cursor-pointer hover:text-accent">{said.length - MAX_SHOWN} more on the batteries</summary>
          <div className="mt-1 flex flex-col gap-1"><Lines texts={said.slice(MAX_SHOWN)} linkOf={linkOf} lead={lead} /></div>
        </details>
      )}
      {rule.length > 0 && (
        <details data-testid="battery-rule">
          <summary className="cursor-pointer hover:text-accent">When a battery counts</summary>
          <div className="mt-1 flex flex-col gap-1"><Lines texts={rule} linkOf={() => null} /></div>
        </details>
      )}
    </div>
  )
}

function Lines({ texts, linkOf, warnFirst, lead = x => x }: {
  texts: string[]; warnFirst?: boolean; lead?: (text: string) => string
  linkOf: (text: string) => { field: string; words: string; battery: string; component: string } | null
}) {
  return (
    <>
      {texts.map((text, i) => {
        const link = linkOf(text)
        return (
          <p key={i} className={warnFirst && i === 0 ? 'text-warn' : undefined}>
            {lead(text)}
            {link && (
              <>{' '}<button type="button" className="text-accent underline" aria-label={`${link.words.replace(' ›', '')} for ${link.battery}`}
                onClick={() => openParameter({ entry: { scope: link.component, model_name: link.field }, asset: link.battery })}>
                {link.words}
              </button></>
            )}
          </p>
        )
      })}
    </>
  )
}
