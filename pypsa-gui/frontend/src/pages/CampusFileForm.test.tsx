import { afterEach, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import CampusFileForm from './CampusFileForm'
import { campusLabel, itemLabel, parseEdit } from './campusFileForm'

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
  expect([...select.options].map(o => o.text)).toEqual(['Unrecognised source', 'Measured', 'Datasheet', 'Assumed'])
  expect(document.body.textContent).not.toMatch(/guess/)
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
  expect(onSet).toHaveBeenCalledWith(['campus', 'pcc', 'sk_max_mva', 'value'], 2500)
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
