import { parseDocument } from 'yaml'
import { setInDocument } from './campusFormData'
import { afterEach, expect, it, vi, describe } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import CampusFileForm from './CampusFileForm'
import type { SiteValues } from '../api/campusElectrical'
import { defaultLoadPf } from './loadKinds'
import { campusLabel, itemLabel, parseEdit } from './campusFormData'

afterEach(() => cleanup())

export const SAMPLE = {
  campus: {
    f_hz: 50,
    pcc: {
      bus: 'PCC', vn_kv: 110, pypsa_name: 'grid', tie_normally_open: false,
      sk_min_mva: { value: 1500, source: 'datasheet' },
      sk_max_mva: { value: 3000, source: 'assumed' },
    },
    buses: [{ name: 'MV', vn_kv: 20 }, { name: 'LV', vn_kv: 0.4 }],
  },
}

it('names list rows in the singular, "Bus 1", with an "Item n" fallback', () => {
  render(<CampusFileForm tree={SAMPLE} onSet={() => {}} onRemove={() => {}} />)
  expect(screen.getByText('Bus 1')).toBeTruthy()
  expect(screen.getByText('Bus 2')).toBeTruthy()
  expect(screen.queryByText('Buses 1')).toBeNull()
  cleanup()
  render(<CampusFileForm tree={{ campus: { mystery_rows: [{ a: 1 }] } }} onSet={() => {}} onRemove={() => {}} />)
  expect(screen.getByText('Item 1')).toBeTruthy()
})

it('shows plain labels, never the file keys', () => {
  render(<CampusFileForm tree={SAMPLE} onSet={() => {}} onRemove={() => {}} />)
  expect(screen.getByLabelText('Minimum short-circuit power (MVA)')).toBeTruthy()
  expect(screen.getAllByLabelText('Nominal voltage (kV)').length).toBe(3)
  expect(document.body.textContent).not.toMatch(/sk_min_mva|vn_kv|pypsa_name/)
})

it('editing a number sets only its value; editing the source sets only the source', () => {
  const onSet = vi.fn()
  render(<CampusFileForm tree={SAMPLE} onSet={onSet} onRemove={() => {}} />)
  fireEvent.change(screen.getByLabelText('Minimum short-circuit power (MVA)'), { target: { value: '1200' } })
  expect(onSet).toHaveBeenLastCalledWith(['campus', 'pcc', 'sk_min_mva', 'value'], 1200)
  fireEvent.change(screen.getByLabelText('Minimum short-circuit power (MVA): source'), { target: { value: 'measured' } })
  expect(onSet).toHaveBeenLastCalledWith(['campus', 'pcc', 'sk_min_mva', 'source'], 'measured')
})

it('source options read in words; an unknown source shows as "Unrecognised source", never raw', () => {
  const tree = { campus: { pcc: { sk_min_mva: { value: 1, source: 'guess' } } } }
  render(<CampusFileForm tree={tree} onSet={() => {}} onRemove={() => {}} />)
  const select = screen.getByLabelText('Minimum short-circuit power (MVA): source') as HTMLSelectElement
  expect([...select.options].map(o => o.text)).toEqual(['Unrecognised source', 'Measured', 'Datasheet', 'Assumed', 'Entered in the campus file'])
  expect(document.body.textContent).not.toMatch(/guess/)
})

it('a power factor taken from the project says so; no other field offers that source', () => {
  const load = { kind: 'load', bus: 'MV', p_mw: { value: 14, source: 'assumed' }, pf: { value: 0.82, source: 'project' } }
  render(<CampusFileForm tree={{ campus: { units: { COOLING: load } } }} onSet={() => {}} onRemove={() => {}} />)
  const sources = [...document.querySelectorAll('select')].filter(s => /: source$/.test(s.getAttribute('aria-label') ?? ''))
  const words = (s: HTMLSelectElement) => [...s.options].map(o => o.text)
  const pf = sources.filter(s => s.value === 'project')
  expect(pf).toHaveLength(1)
  expect(pf[0].selectedOptions[0].text).toBe('From the project (entered or imported)')
  expect(words(pf[0])).not.toContain('Unrecognised source')
  expect(words(pf[0])).toContain('Entered in the campus file')
  expect(sources.filter(s => words(s).includes('From the project (entered or imported)'))).toEqual(pf)
})

it.each([
  [{ value: 0.8165, source: 'user' }, {}, 'Power factor 0.816, from 9.9 Mvar at 14 MW.'],
  [{ value: 0.95, source: 'assumed' }, {}, 'The project now gives a power factor of 0.816 (9.9 Mvar at 14 MW). The study still uses 0.95 from this file. To use the new value, enter it above.'],
  [{ value: 1, source: 'user' }, { pf: -0.99, q_leading_mvar: 2 }, 'In the project this load supplies 2 Mvar (leading). This file can’t hold that, so the study counts no reactive power for it.'],
  [{ value: 0.95, source: 'assumed' }, { q_leading_mvar: 2 }, 'In the project this load supplies 2 Mvar (leading). This file can’t hold that, so the study uses a power factor of 0.95 for it.'],
  [{ value: 0.9, source: 'datasheet' }, {}, 'The project now gives a power factor of 0.816 (9.9 Mvar at 14 MW). The study still uses 0.9 from this file. To use the new value, enter it above.'],
  [{ value: 0.9, source: 'measured' }, {}, null],
  [{ value: 0.82, source: 'measured' }, { pf: 0.9, typed: true }, 'The project says 0.9 for this load. That value is used.'],
  [{ value: 0.9, source: 'project' }, { pf: 0.9, typed: true }, 'Power factor 0.9, typed on the load in the project.'],
  [{ value: 0.9, source: 'measured' }, { q_leading_mvar: 2 }, 'In the project this load supplies 2 Mvar (leading). This file can’t hold that, so the study uses a power factor of 0.9 for it.'],
])('says how a stated power factor was found, or that the project states another now: %j', (pf, over, want) => {
  const load = { kind: 'load', bus: 'MV', pypsa_name: 'cooling', p_mw: { value: 14, source: 'assumed' }, pf }
  const demand = { pf: 0.81649, p_mw: 14, q_mvar: 9.9, q_leading_mvar: 0, ...over }
  render(<CampusFileForm tree={{ campus: { units: { COOLING: load } } }} siteLoadDemands={{ cooling: demand }} onSet={() => {}} onRemove={() => {}} />)
  const note = screen.queryByTestId('load-demand-note')
  expect(note?.textContent ?? null).toBe(want)
  if (note) expect(note.classList.contains('text-warn')).toBe(!want?.startsWith('Power factor'))
})

it.each([
  [{ value: 1, source: 'project' }, 'cooling', 'The project no longer gives a power factor for this load, so the study assumes 0.95. To use your own, enter it above.'],
  [{ value: 1, source: 'user' }, 'cooling', null],
  [{ value: 1, source: 'project' }, 'other', null],
])('says that a number the project no longer gives is not used: %j', (pf, open, want) => {
  const load = { kind: 'load', bus: 'MV', pypsa_name: 'cooling', p_mw: { value: 14, source: 'project' }, pf }
  render(<CampusFileForm tree={{ campus: { units: { COOLING: load } } }} siteLoadsOpen={[open]} onSet={() => {}} onRemove={() => {}} />)
  expect(screen.queryByTestId('load-demand-note')?.textContent ?? null).toBe(want)
})

it.each(['assumed', 'project'])('marks a power factor typed over one that is %s as entered, so no later pick of a kind replaces it', source => {
  const load = { kind: 'load', bus: 'MV', pypsa_name: 'dc', p_mw: { value: 14, source: 'assumed' }, pf: { value: 0.98, source } }
  const onSet = vi.fn()
  const { rerender } = render(<CampusFileForm tree={{ campus: { units: { DC: load } } }} onSet={onSet} onRemove={() => {}} />)
  fireEvent.change(screen.getByLabelText('Power factor'), { target: { value: '0.95' } })
  const typed = { value: 0.95, source: 'user' }
  expect(onSet).toHaveBeenLastCalledWith(['campus', 'units', 'DC', 'pf'], typed)
  rerender(<CampusFileForm tree={{ campus: { units: { DC: { ...load, pf: typed } } } }} onSet={onSet} onRemove={() => {}} />)
  fireEvent.change(screen.getByLabelText('Load kind'), { target: { value: 'it' } })
  expect(onSet).toHaveBeenLastCalledWith(['campus', 'units', 'DC', 'load_kind'], { value: 'it', source: 'user' })
})

it('removes a list row and toggles a flag', () => {
  const onSet = vi.fn()
  const onRemove = vi.fn()
  render(<CampusFileForm tree={SAMPLE} onSet={onSet} onRemove={onRemove} />)
  fireEvent.click(screen.getByLabelText('Remove bus 1'))
  expect(onRemove).toHaveBeenCalledWith(['campus', 'buses', 0])
  fireEvent.click(screen.getByLabelText('Connection is a normally open tie'))
  expect(onSet).toHaveBeenCalledWith(['campus', 'pcc', 'tie_normally_open'], true)
})

it('a file without a campus description says so', () => {
  render(<CampusFileForm tree={{ other: 1 }} onSet={() => {}} onRemove={() => {}} />)
  expect(screen.getByText(/no campus description/)).toBeTruthy()
})

it('helpers: parseEdit keeps the old number on bad text, unknown keys read as sentence case', () => {
  expect(itemLabel('buses', 0)).toBe('Bus 1')
  expect(itemLabel('mystery_rows', 2)).toBe('Item 3')
  expect(parseEdit('x', 5)).toBe(5)
  expect(parseEdit('7.5', 5)).toBe(7.5)
  expect(campusLabel('earthing_transformers')).toBe('Earthing transformers')
})

it('a number can be cleared and retyped; text that is not a number is not passed up', () => {
  const onSet = vi.fn()
  render(<CampusFileForm tree={SAMPLE} onSet={onSet} onRemove={() => {}} />)
  const field = screen.getByLabelText('Maximum short-circuit power (MVA)') as HTMLInputElement
  fireEvent.change(field, { target: { value: '' } })
  expect(field.value).toBe('')
  expect(onSet).not.toHaveBeenCalled()
  fireEvent.change(field, { target: { value: '12x' } })
  expect(onSet).not.toHaveBeenCalled()
  fireEvent.change(field, { target: { value: '2500' } })
  expect(onSet).toHaveBeenCalledWith(['campus', 'pcc', 'sk_max_mva'], { value: 2500, source: 'user' })
})

it('a cable that stands for several links names them on one line that is not edited, never by its file key', () => {
  const tree = { campus: { cables: { GRID: { from_bus: 'GRID', pypsa_names: ['grid_import', 'grid_export'] } } } }
  const { container } = render(<CampusFileForm tree={tree} onSet={() => {}} onRemove={() => {}} />)
  expect(screen.getByText('grid_import, grid_export').closest('p')!.textContent).toBe('Links of this connection: grid_import, grid_export')
  expect(container.querySelectorAll('input')).toHaveLength(1)
  expect(screen.queryByRole('button')).toBeNull()
  expect(document.body.textContent).not.toMatch(/pypsa_names/)
})

// Package G, G2: what each load is.
const units = (load_kind?: unknown) => ({ campus: { units: {
  HALL: { kind: 'load', bus: 'MV', pypsa_name: 'hall', ...(load_kind === undefined ? {} : { load_kind }) },
  PV1: { kind: 'pv', bus: 'MV', pypsa_name: 'pv' },
} } })
const kindField = () => screen.getByLabelText('Load kind') as HTMLSelectElement
const chosen = () => kindField().selectedOptions[0].text
const showUnits = (load_kind?: unknown, site?: Record<string, string>, onSet = vi.fn()) => {
  render(<CampusFileForm tree={units(load_kind)} siteLoadKinds={site} onSet={onSet} onRemove={() => {}} />)
  return onSet
}

it('asks every load for its kind, also when the file has none, and no other unit', () => {
  showUnits()
  expect(screen.getAllByLabelText('Load kind')).toHaveLength(1)
  expect(chosen()).toBe('Not stated')
  expect([...kindField().options].map(o => o.text)).toEqual(
    ['Not stated', 'IT', 'Cooling', 'Office', 'Process', 'Electrolysis', 'Residential', 'Hospital', 'Other'])
  expect(screen.queryByText('from the project')).toBeNull()
})

it.each([
  ['the project, for a file without a kind', undefined, 'IT', true],
  ['the template, in the file', { value: 'it', source: 'template' }, 'IT', true],
  ['the user, in the file', { value: 'cooling', source: 'user' }, 'Cooling', false],
  ['the user, as plain text', 'cooling', 'Cooling', false],
  ['the user, who left it open', { value: 'not_stated', source: 'user' }, 'Not stated', false],
])('shows whose kind it is: %s', (_, inFile, word, marked) => {
  const onSet = showUnits(inFile, { hall: 'it' })
  expect(chosen()).toBe(word)
  expect(screen.queryAllByText('from the project')).toHaveLength(marked ? 1 : 0)
  expect(kindField().getAttribute('aria-describedby')).toBe(marked ? screen.getByText('from the project').id : null)
  expect(onSet).not.toHaveBeenCalled()  // showing a kind is no edit
})

it.each([['process', 'process'], ['not_stated', 'not_stated']])('saves a pick as the user’s: %s', (pick, value) => {
  const onSet = showUnits(undefined, { hall: 'it' })
  fireEvent.change(kindField(), { target: { value: pick } })
  expect(onSet).toHaveBeenCalledExactlyOnceWith(['campus', 'units', 'HALL', 'load_kind'], { value, source: 'user' })
})

it('says when the project now gives another kind than the draft wrote, and keeps the file’s kind in one click', () => {
  const onSet = showUnits({ value: 'it', source: 'template' }, { hall: 'cooling' })
  expect(chosen()).toBe('IT')
  expect(screen.queryByText('from the project')).toBeNull()
  expect(kindField().getAttribute('aria-describedby')).toBe(screen.getByText('the project now says Cooling').id)
  fireEvent.click(screen.getByRole('button', { name: 'Keep IT for HALL' }))
  expect(onSet).toHaveBeenCalledExactlyOnceWith(['campus', 'units', 'HALL', 'load_kind'], { value: 'it', source: 'user' })
})

it('records "Not stated" as the user’s answer in one click, and then stops offering it', () => {
  const onSet = showUnits()
  fireEvent.click(screen.getByRole('button', { name: 'Keep “Not stated” for HALL' }))
  expect(onSet).toHaveBeenCalledExactlyOnceWith(['campus', 'units', 'HALL', 'load_kind'], { value: 'not_stated', source: 'user' })
  cleanup()
  showUnits({ value: 'not_stated', source: 'user' })
  expect(screen.queryByRole('button', { name: /^Keep/ })).toBeNull()
})

it('a project that no longer knows the load leaves the drafted kind as it is', () => {
  showUnits({ value: 'it', source: 'template' }, {})
  expect(screen.getByText('from the project')).toBeTruthy()
  expect(screen.queryByRole('button', { name: /^Keep/ })).toBeNull()
})

it('a kind the form does not know reads in words, never raw', () => {
  showUnits({ value: 'server', source: 'user' })
  expect(chosen()).toBe('Unrecognised kind')
  expect(document.body.textContent).not.toMatch(/server|load_kind/)
})

// The default power factor follows the kind (LOAD-PF-1).
const withPf = (pf: unknown, load_kind?: unknown) => {
  const tree = units(load_kind)
  const hall = Object.values(tree.campus.units).find(u => u.kind === 'load') as Record<string, unknown>
  hall.pf = pf
  const onSet = vi.fn()
  render(<CampusFileForm tree={tree} onSet={onSet} onRemove={() => {}} />)
  return { onSet, hall }
}
const user = (value: string) => ({ value, source: 'user' })
const assumed = (value: number) => ({ value, source: 'assumed' })

it('has the engine\'s two default power factors', () => {
  const py = readFileSync(resolve(process.cwd(), '../../gridspine/ingest/load_pf.py'), 'utf8')
  const num = (name: string) => Number(new RegExp(`^${name} = ([\\d.]+)$`, 'm').exec(py)![1])
  expect([defaultLoadPf('it'), defaultLoadPf('cooling'), defaultLoadPf('not_stated')])
    .toEqual([num('IT_LOAD_PF'), num('LOAD_PF'), num('LOAD_PF')])
})

it.each([
  ['not_stated', 0.95, 'it', 0.98],
  ['it', 0.98, 'cooling', 0.95],
  ['it', 0.98, 'not_stated', 0.95],
])('picking a kind moves its default power factor in the same edit: %s to %s', (from, pf, to, want) => {
  const { onSet, hall } = withPf(assumed(pf as number), user(from as string))
  fireEvent.change(kindField(), { target: { value: to } })
  expect(onSet).toHaveBeenCalledTimes(1)
  expect(onSet.mock.calls[0][0]).toHaveLength(3)
  expect(onSet.mock.calls[0][1]).toEqual({ ...hall, pf: assumed(want as number), load_kind: user(to as string) })
})

it.each([
  ['a given one', { value: 0.95, source: 'datasheet' }],
  ['a number that is not the default, whatever its source', assumed(0.9)],
  ['the 0.98 an older draft gave every load', assumed(0.98)],
])('picking a kind leaves the power factor alone: %s', (_, pf) => {
  const { onSet } = withPf(pf)
  fireEvent.change(kindField(), { target: { value: 'it' } })
  expect(onSet.mock.calls).toEqual([[expect.arrayContaining(['load_kind']), user('it')]])
})

it('says what the default leaves out for an electrolyser and for IT, and nothing beside a given value', () => {
  withPf(assumed(0.95), user('electrolysis'))
  expect(screen.getByTestId('load-pf-note').textContent).toBe(
    'A thyristor rectifier without filters draws more reactive power than this, above all at part load. Enter its own power factor.')
  cleanup()
  withPf(assumed(0.98), user('it'))
  expect(screen.getByTestId('load-pf-note').textContent).toContain('Choose another kind for a load that includes its cooling')
  for (const [pf, kind] of [[{ value: 0.95, source: 'measured' }, 'electrolysis'], [assumed(0.95), 'cooling']] as const) {
    cleanup()
    withPf(pf, user(kind))
    expect(screen.queryByTestId('load-pf-note')).toBeNull()
  }
})

describe('where a value comes from (E7-07)', () => {
  const file = (field: string, value: number, source: string, over = {}) =>
    ({ campus: { units: { BESS: { kind: 'bess', bus: 'MV', pypsa_name: 'bess', [field]: { value, source }, ...over } } } })
  const options = (el: HTMLElement) => [...el.querySelectorAll('option')].map(o => o.textContent)

  it.each([
    ['result', 'Size chosen by the solve'],
    ['project', 'From the project (entered or imported)'],
    ['calculated', 'Calculated from assumed values'],
  ])('shows %s in words, and offers it only while the value has it', (source, word) => {
    const onSet = vi.fn()
    const { rerender } = render(<CampusFileForm tree={file('p_mw', 10, source)} onSet={onSet} onRemove={() => {}} />)
    const pick = () => screen.getByLabelText(/: source$/) as HTMLSelectElement
    expect(pick().selectedOptions[0].textContent).toBe(word)
    fireEvent.change(screen.getAllByRole('textbox').find(i => (i as HTMLInputElement).value === '10')!, { target: { value: '12' } })
    expect(onSet).toHaveBeenLastCalledWith(['campus', 'units', 'BESS', 'p_mw'], { value: 12, source: 'user' })
    rerender(<CampusFileForm tree={file('p_mw', 12, 'user')} onSet={onSet} onRemove={() => {}} />)
    expect(pick().selectedOptions[0].textContent).toBe('Entered in the campus file')
    expect(options(pick())).toEqual(['Measured', 'Datasheet', 'Assumed', 'Entered in the campus file'])
  })

  it.each([
    ['result', 12, 'result', 'The last solve now gives 12 MW. The study still uses 10 MW from this file. To use the new value, enter it above.'],
    ['project', 12, 'project', 'The project now gives 12 MW. The study still uses 10 MW from this file. To use the new value, enter it above.'],
    ['result', 10.005, 'result', null], // rounding
    ['user', 12, 'result', null], // the user's own number is not behind anything
    ['assumed', 12, 'result', null],
  ] as const)('says where a %s value of 10 is behind %f', (source, now, from, want) => {
    render(<CampusFileForm tree={file('p_mw', 10, source)} onSet={() => {}} onRemove={() => {}}
                           siteValues={{ units: { bess: { p_mw: { value: now, source: from } } } }} />)
    expect(screen.queryByTestId(/^campus-behind-/)?.textContent ?? null).toBe(want)
  })

  it('compares no share of an element with the whole', () => {
    render(<CampusFileForm tree={file('p_mw', 5, 'project', { pypsa_share: 0.5 })} onSet={() => {}} onRemove={() => {}}
                           siteValues={{ units: { bess: { p_mw: { value: 10, source: 'project' } } } }} />)
    expect(screen.queryByTestId(/^campus-behind-/)).toBeNull()
  })

  it('says that the one fault level of the project is taken as the highest', () => {
    const pcc = (source: string) => ({ campus: { pcc: { bus: 'GRID', pypsa_name: 'grid', sk_max_mva: { value: 250, source } } } })
    const { container, rerender } = render(<CampusFileForm tree={pcc('project')} onSet={() => {}} onRemove={() => {}} />)
    expect(container.textContent).toContain('The project’s fault level, taken as the highest.')
    rerender(<CampusFileForm tree={pcc('assumed')} onSet={() => {}} onRemove={() => {}} />)
    expect(container.textContent).not.toContain('taken as the highest')
  })

  it('names a calculated value that no longer fits the new size, or the file could not be saved', () => {
    render(<CampusFileForm tree={file('s_mva', 10.53, 'calculated')} onSet={() => {}} onRemove={() => {}}
                           siteValues={{ units: { bess: { s_mva: { value: 12.632, source: 'calculated' } } } }} />)
    expect(screen.getByTestId(/^campus-behind-/).textContent)
      .toBe('Calculated from the project as it is now, this is 12.63 MVA. The study still uses 10.53 MVA from this file. To use the new value, enter it above.')
  })

  const TAIL = 'choose “Draft again”. This replaces your edits.'
  it.each([
    ['result', { bess: 'unbuilt' }, `The last solve no longer builds this. The study still uses 10 MW from this file. To follow the solve, ${TAIL}`],
    ['result', { bess: 'removed' }, `This is no longer in the project. The study still uses 10 MW from this file. To take it out, ${TAIL}`],
    ['project', { bess: 'removed' }, `This is no longer in the project. The study still uses 10 MW from this file. To take it out, ${TAIL}`],
    ['user', { bess: 'removed' }, null], // the user's own number
    ['result', { pv: 'removed' }, null], // another unit
    ['result', {}, null], // without a solve the state names nothing
  ] as const)('says why a %s unit is gone: %o', (source, missing, want) => {
    render(<CampusFileForm tree={file('p_mw', 10, source)} siteMissing={missing} onSet={() => {}} onRemove={() => {}} />)
    expect(screen.queryByTestId(/^campus-behind-/)?.textContent ?? null).toBe(want)
  })
})

it('an edit keeps the comment on its line and removes the keys the new value lacks', () => {
  const doc = parseDocument('campus:\n  pcc:\n    sk_max_mva: {value: 1500, source: assumed} # operator letter, March\n    bus: A\n')
  setInDocument(doc, ['campus', 'pcc', 'sk_max_mva'], { value: 1600, source: 'user' })
  expect(String(doc)).toMatch(/sk_max_mva: \{ ?value: 1600, source: user ?\} # operator letter, March/)
  setInDocument(doc, ['campus', 'pcc'], { sk_max_mva: { value: 1600, source: 'user' }, name: 'B' })
  expect(doc.toJS()).toEqual({ campus: { pcc: { sk_max_mva: { value: 1600, source: 'user' }, name: 'B' } } })
})

describe('the years a transformer or cable is in service', () => {
  const cable = { from_bus: 'A', to_bus: 'B', pypsa_name: 'feeder' }
  const project = {
    build_year: { value: 2040, source: 'project' as const }, lifetime: { value: 50, source: 'project' as const },
  }
  const form = (branch: Record<string, unknown>, now: SiteValues, onSet = vi.fn()) => {
    render(<CampusFileForm tree={{ campus: { cables: { NEW: branch } } }} siteValues={now} onSet={onSet} onRemove={() => {}} />)
    return onSet
  }
  const YEAR = 'Build year (0: from the first period)'

  it('can be entered in a file that has none, in a project over several periods', () => {
    const onSet = form(cable, { cables: { feeder: project } })
    expect(screen.getByTestId('campus-years-NEW').textContent).toContain('In the project it is in service from 2040 until 2090.')
    expect(screen.queryByLabelText('Lifetime (years)')).toBeNull()  // the file takes none without a build year
    fireEvent.change(screen.getByLabelText(YEAR), { target: { value: '2035' } })
    expect(onSet).toHaveBeenLastCalledWith(['campus', 'cables', 'NEW', 'build_year'], { value: 2035, source: 'user' })
  })

  it('keeps the cursor while the year is typed into a file that had none', () => {
    let text = 'campus:\n  cables:\n    NEW:\n      from_bus: A\n      to_bus: B\n      pypsa_name: feeder\n'  // read again at each edit, as the page does
    const view = () => (
      <CampusFileForm tree={parseDocument(text).toJS()} siteValues={{ cables: { feeder: project } }} onRemove={() => {}}
        onSet={(path, value) => {
          const doc = parseDocument(text)
          setInDocument(doc, path, value)
          text = String(doc)
          again()
        }} />
    )
    const { rerender } = render(view())
    const again = () => rerender(view())
    const input = screen.getByLabelText(YEAR)
    for (const text of ['2', '20', '203', '2035']) fireEvent.change(input, { target: { value: text } })
    expect(screen.getByLabelText(YEAR)).toBe(input)
    expect(parseDocument(text).toJS().campus.cables.NEW.build_year).toEqual({ value: 2035, source: 'user' })
  })

  it('can be taken over from the project, and nothing else in the file changes', () => {
    const doc = parseDocument('campus:\n  cables:\n    NEW: # the user\'s remark\n      from_bus: A\n      to_bus: B\n      pypsa_name: feeder\n')
    const onSet = form(doc.toJS().campus.cables.NEW, { cables: { feeder: project } })
    fireEvent.click(screen.getByRole('button', { name: 'Use the project’s years for NEW' }))
    const [path, value] = onSet.mock.lastCall!
    setInDocument(doc, path, value)
    expect(doc.toJS().campus.cables.NEW).toEqual({ ...cable, ...project })
    expect(String(doc)).toContain('# the user\'s remark')
  })

  it('show as entered, with a lifetime to add', () => {
    const onSet = form({ ...cable, build_year: { value: 2030, source: 'user' } }, { cables: { feeder: project } })
    expect((screen.getByLabelText(YEAR) as HTMLInputElement).value).toBe('2030')
    expect(screen.queryByTestId('campus-years-NEW')).toBeNull()
    fireEvent.change(screen.getByLabelText('Lifetime (years)'), { target: { value: '30' } })
    expect(onSet).toHaveBeenLastCalledWith(['campus', 'cables', 'NEW', 'lifetime'], { value: 30, source: 'user' })
  })

  it('are not asked for in a project of one period', () => {
    form(cable, { cables: { feeder: {} } })
    expect(screen.queryByLabelText(YEAR)).toBeNull()
  })

  it('say where a branch stands from the first period', () => {
    form(cable, { cables: { feeder: { build_year: { value: 0, source: 'project' } } } })
    expect(screen.getByTestId('campus-years-NEW').textContent).toContain('In the project it is in service from the first period.')
  })
})
