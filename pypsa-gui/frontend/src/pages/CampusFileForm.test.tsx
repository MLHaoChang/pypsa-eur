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
