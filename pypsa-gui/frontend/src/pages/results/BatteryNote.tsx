import { openParameter } from '../../catalogue/openParameter'
import type { BatteryResult, BatteryUse } from '../../api/simulation'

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

/** A goal that only one of the results with and without the batteries' help meets, or whose other result is missing. */
export function batteryUndecidedText(goal: { settle_reason?: string | null }): string {
  return `Not confident: ${goal.settle_reason ?? "the goal is met by only one of the two results, with and without the batteries' help"}.`
}

const lowerFirst = (s: string) => s.charAt(0).toLowerCase() + s.slice(1)

/** One muted line about how a result counts the batteries, for results that keep their help without a control. */
export function BatteryLine({ text }: { text: string | null | undefined }) {
  return text ? <p className="text-[10.5px] text-muted" data-testid="battery-line">{text}</p> : null
}

/**
 * Under a reliability figure (BATTERY-RELIEF-2): the figure the other way where it differs, why a battery is not
 * counted with the field that settles it, and the rule itself folded. The sentences are the engine's own.
 * `unit`: the figure's unit; `perYear`: show the hub study's yearly figure; `figureName`: its name, where the figure
 * itself does not stand right above.
 */
export function BatteryNote({ batteries, unit, perYear, figureName }: {
  batteries: BatteryResult | null | undefined; unit: string; perYear?: boolean; figureName?: string
}) {
  // A stored study may hold a damaged record: the figure above stands without this block.
  if (!batteries || !Array.isArray(batteries.uses) || !Array.isArray(batteries.notes) || !batteries.notes.length
    || batteries.notes.some(x => typeof x !== 'string') || batteries.uses.some(u => !u || typeof u !== 'object')) return null
  const { uses, notes, beside } = batteries
  const figure = perYear ? beside?.lole_h_per_year : beside?.lole_hours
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
  return (
    <div className="flex flex-col gap-1 text-[10.5px] text-muted" data-testid="battery-note">
      {typeof figure === 'number' && (
        <p data-testid="battery-beside">{figureName ? `${figureName}, ${lowerFirst(besideName(batteries))}` : besideName(batteries)}: <span className="font-mono">{figure.toFixed(2)} {unit}</span></p>
      )}
      <Lines texts={said.slice(0, MAX_SHOWN)} linkOf={linkOf} warnFirst={unknown} />
      {noData.length > 0 && (
        <p className="flex flex-wrap gap-x-3">
          {noData.map(link => (
            <button key={link} type="button" className="text-accent underline"
              onClick={() => openParameter({ entry: { scope: 'Link', model_name: 'outage_rate_value' }, asset: link })}>
              Enter the outage data of {link} ›
            </button>
          ))}
        </p>
      )}
      {said.length > MAX_SHOWN && (
        <details>
          <summary className="cursor-pointer hover:text-accent">{said.length - MAX_SHOWN} more on the batteries</summary>
          <div className="mt-1 flex flex-col gap-1"><Lines texts={said.slice(MAX_SHOWN)} linkOf={linkOf} /></div>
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

function Lines({ texts, linkOf, warnFirst }: {
  texts: string[]; warnFirst?: boolean
  linkOf: (text: string) => { field: string; words: string; battery: string; component: string } | null
}) {
  return (
    <>
      {texts.map((text, i) => {
        const link = linkOf(text)
        return (
          <p key={i} className={warnFirst && i === 0 ? 'text-warn' : undefined}>
            {text}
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
