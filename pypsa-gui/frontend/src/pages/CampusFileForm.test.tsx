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

const RELAYS = {
  campus: {
    cables: { F1: { from_bus: 'A', to_bus: 'B' } },
    transformers: { T1: { hv_bus: 'B', lv_bus: 'LV' } },
    relays: [
      { name: 'R1', branch: 'T1', fault_bus: 'LV', timing: 'time_delayed', i_pickup_ka: { value: 1, source: 'datasheet' } },
      { name: 'R2', branch: 'F1', fault_bus: 'B', timing: 'time_delayed', i_pickup_ka: { value: 1, source: 'datasheet' } },
      { name: 'R3', branch: 'T1', fault_bus: 'LV', timing: 'time_delayed', i_pickup_ka: { value: 1, source: 'datasheet' }, side: 'lv' },
    ],
  },
}
const SIDE = 'Side of the transformer where the relay measures'

it('asks a relay on a transformer for its side, and only that one', () => {
  render(<CampusFileForm tree={RELAYS} onSet={() => {}} onRemove={() => {}} />)
  const sides = screen.getAllByLabelText(SIDE) as HTMLSelectElement[]
  expect(sides.map(s => s.value)).toEqual(['', 'lv'])
  expect([...sides[0].options].map(o => o.text)).toEqual(['Not stated', 'High voltage', 'Low voltage'])
  expect(screen.getAllByText('Not stated: the relay is not judged.').length).toBe(1)
  expect(screen.getAllByText('The pickup is the current on this side.').length).toBe(1)
  expect(screen.getAllByLabelText('Pickup, phase current (kA)').length).toBe(3)
})

it('writes the side as the file spells it, and takes it out again', () => {
  const onSet = vi.fn()
  const onRemove = vi.fn()
  render(<CampusFileForm tree={RELAYS} onSet={onSet} onRemove={onRemove} />)
  const sides = screen.getAllByLabelText(SIDE)
  fireEvent.change(sides[0], { target: { value: 'hv' } })
  expect(onSet).toHaveBeenLastCalledWith(['campus', 'relays', 0, 'side'], 'hv')
  fireEvent.change(sides[1], { target: { value: '' } })
  expect(onRemove).toHaveBeenLastCalledWith(['campus', 'relays', 2, 'side'])
})

it('a side the file spells wrongly stays visible, so it can be corrected', () => {
  const relay = { ...RELAYS.campus.relays[2], side: 'top' }
  render(<CampusFileForm tree={{ campus: { ...RELAYS.campus, relays: [relay] } }} onSet={() => {}} onRemove={() => {}} />)
  const side = screen.getByLabelText(SIDE) as HTMLSelectElement
  expect(side.options[side.selectedIndex].text).toBe('Unrecognised side')
  screen.getByText('Choose high voltage or low voltage: the file cannot be saved with this side.')
})

it.each(['hv', 'top'])('a side %s on a relay on a cable says how to remove it', chosen => {
  const relay = { ...RELAYS.campus.relays[1], side: chosen }
  render(<CampusFileForm tree={{ campus: { ...RELAYS.campus, relays: [relay] } }} onSet={() => {}} onRemove={() => {}} />)
  screen.getByText('This relay is on a cable, which has no sides. Choose “Not stated” to remove it.')
  expect(screen.queryByText('The pickup is the current on this side.')).toBeNull()
})

it('an empty side in the file reads as not stated', () => {
  const relay = { ...RELAYS.campus.relays[2], side: null }
  render(<CampusFileForm tree={{ campus: { ...RELAYS.campus, relays: [relay] } }} onSet={() => {}} onRemove={() => {}} />)
  expect((screen.getByLabelText(SIDE) as HTMLSelectElement).value).toBe('')
  screen.getByText('Not stated: the relay is not judged.')
})
