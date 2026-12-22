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

const PLANT = { generating_plant: true, why: 'calculated: no electrical load in the campus file', stated: null }

it('shows the calculated site class with its reason and writes only the user\'s own answer', () => {
  const onSet = vi.fn()
  const onRemove = vi.fn()
  render(<CampusFileForm tree={SAMPLE} siteClass={PLANT} onSet={onSet} onRemove={onRemove} />)
  const select = screen.getByLabelText('Site class') as HTMLSelectElement
  expect(screen.getByTestId('campus-form-campus.pcc').contains(select)).toBe(true)
  expect([...select.options].map(o => o.text)).toEqual(['Calculated: generating plant', 'Generating plant', 'Demand site'])
  expect(select.value).toBe('')
  expect(screen.getByTestId('campus-site-class').textContent).toContain(
    'Calculated as a generating plant: no electrical load in the campus file.')
  expect(document.body.textContent).not.toContain('Save the file to calculate it again.')
  fireEvent.change(select, { target: { value: 'false' } })
  expect(onSet).toHaveBeenLastCalledWith(['campus', 'pcc', 'generating_plant'], false)
  fireEvent.change(select, { target: { value: 'true' } })
  expect(onSet).toHaveBeenLastCalledWith(['campus', 'pcc', 'generating_plant'], true)
  expect(onRemove).not.toHaveBeenCalled()
})

it('shows a stated site class beside the calculated one; "Calculated" takes it out of the file', () => {
  const onRemove = vi.fn()
  const tree = { campus: { pcc: { bus: 'PCC', generating_plant: true } } }
  render(<CampusFileForm tree={tree} unsaved onSet={() => {}} onRemove={onRemove}
    siteClass={{ generating_plant: false, why: 'calculated: electrical load in the campus file (HALL)', stated: true }} />)
  const select = screen.getByLabelText('Site class') as HTMLSelectElement
  expect(select.value).toBe('true')
  expect(screen.queryByRole('checkbox')).toBeNull()
  expect(screen.getByTestId('campus-site-class').textContent).toContain(
    'Calculated as a demand site: electrical load in the campus file (HALL). Save the file to calculate it again.')
  fireEvent.change(select, { target: { value: '' } })
  expect(onRemove).toHaveBeenCalledWith(['campus', 'pcc', 'generating_plant'])
})
