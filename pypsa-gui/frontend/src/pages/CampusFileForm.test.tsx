import { afterEach, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import CampusFileForm from './CampusFileForm'
import { campusLabel, parseEdit, removeAt, setAt } from './campusFileForm'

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

it('shows plain labels, never the file keys', () => {
  render(<CampusFileForm tree={SAMPLE} onChange={() => {}} />)
  expect(screen.getByLabelText('Minimum short-circuit power (MVA)')).toBeTruthy()
  expect(screen.getAllByLabelText('Nominal voltage (kV)').length).toBe(3)
  expect(document.body.textContent).not.toMatch(/sk_min_mva|vn_kv|pypsa_name/)
})

it('editing a number keeps its source; editing the source keeps the number', () => {
  const onChange = vi.fn()
  render(<CampusFileForm tree={SAMPLE} onChange={onChange} />)
  fireEvent.change(screen.getByLabelText('Minimum short-circuit power (MVA)'), { target: { value: '1200' } })
  expect(onChange.mock.calls[0][0].campus.pcc.sk_min_mva).toEqual({ value: 1200, source: 'datasheet' })
  fireEvent.change(screen.getByLabelText('Minimum short-circuit power (MVA): source'), { target: { value: 'measured' } })
  expect(onChange.mock.calls[1][0].campus.pcc.sk_min_mva).toEqual({ value: 1500, source: 'measured' })
  expect(SAMPLE.campus.pcc.sk_min_mva.value).toBe(1500) // the input tree is not mutated
})

it('removes a list row and toggles a flag', () => {
  const onChange = vi.fn()
  render(<CampusFileForm tree={SAMPLE} onChange={onChange} />)
  fireEvent.click(screen.getByLabelText('Remove buses 1'))
  expect(onChange.mock.calls[0][0].campus.buses).toEqual([{ name: 'LV', vn_kv: 0.4 }])
  fireEvent.click(screen.getByLabelText('Connection is a normally open tie'))
  expect(onChange.mock.calls[1][0].campus.pcc.tie_normally_open).toBe(true)
})

it('a file without a campus description says so', () => {
  render(<CampusFileForm tree={{ other: 1 }} onChange={() => {}} />)
  expect(screen.getByText(/no campus description/)).toBeTruthy()
})

it('helpers: setAt copies, parseEdit keeps the old number on bad text, unknown keys read as sentence case', () => {
  expect(setAt({ a: { b: 1 } }, ['a', 'b'], 2)).toEqual({ a: { b: 2 } })
  expect(removeAt({ l: [1, 2, 3] }, ['l', 1])).toEqual({ l: [1, 3] })
  expect(parseEdit('x', 5)).toBe(5)
  expect(parseEdit('7.5', 5)).toBe(7.5)
  expect(campusLabel('earthing_transformers')).toBe('Earthing transformers')
})

it('a number can be cleared and retyped; text that is not a number is not passed up', () => {
  const onChange = vi.fn()
  render(<CampusFileForm tree={SAMPLE} onChange={onChange} />)
  const field = screen.getByLabelText('Maximum short-circuit power (MVA)') as HTMLInputElement
  fireEvent.change(field, { target: { value: '' } })
  expect(field.value).toBe('')
  expect(onChange).not.toHaveBeenCalled()
  fireEvent.change(field, { target: { value: '12x' } })
  expect(onChange).not.toHaveBeenCalled()
  fireEvent.change(field, { target: { value: '2500' } })
  expect(onChange.mock.calls[0][0].campus.pcc.sk_max_mva).toEqual({ value: 2500, source: 'assumed' })
})
