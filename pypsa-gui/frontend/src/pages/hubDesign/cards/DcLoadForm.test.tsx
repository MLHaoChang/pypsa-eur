// The data-centre create form (DC 22, trimmed by DC COH 05): template, site location and the create-only
// helpers; the facility inputs live in the Data centre card. The create body, the after-create note, and a
// refusal that opens with the field label.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { dcFieldOf, dcRefusalText } from '../dcLoadForm'
import { DcLoadForm } from './DcLoadForm'

afterEach(cleanup)

function mount(templateId = 'eh_datacenter') {
  const create = { mutate: vi.fn(), isPending: false }
  render(<DcLoadForm templateId={templateId} templateName="Data Center Energy Hub" create={create}
    disabledReason={null} onCancel={() => {}} />)
  return create
}

describe('DcLoadForm', () => {
  it('no longer asks the facility inputs', () => {
    for (const id of ['eh_datacenter', 'eh_datacenter_staged']) {
      mount(id)
      for (const t of ['dc-form-it', 'dc-form-pue', 'dc-form-arch-hints', 'dc-form-backup-hint', 'dc-form-phases', 'dc-form-large-campus'])
        expect(screen.queryByTestId(t)).toBeNull()
      for (const l of ['PUE at design', 'IT load', 'Workload', 'Ambient mean', 'Backup mode', 'Power architecture'])
        expect(screen.queryByLabelText(l)).toBeNull()
      cleanup()
    }
  })

  it('shows the after-create note, and neither "build plan" nor "fixed when the project is created" anywhere', () => {
    mount()
    expect(screen.getByTestId('dc-form-after-create')).toBeTruthy()
    const text = document.body.textContent ?? ''
    expect(text).not.toContain('build plan')
    expect(text).not.toContain('fixed when the project is created')
  })

  it.each(['eh_datacenter', 'eh_datacenter_staged'])('creates unedited with no dc fields (%s)', async (id) => {
    const create = mount(id)
    await userEvent.click(screen.getByTestId('dc-form-create'))
    expect(create.mutate).toHaveBeenCalledTimes(1)
    const arg = create.mutate.mock.calls[0][0]
    expect(arg.templateId).toBe(id)
    // te 20 S2: the defaults are left to the template, which marks them assumed.
    expect(arg.params).toEqual({ dc_load: {} })
  })

  it('shows a server refusal beside a remaining field, opening with the label', async () => {
    const create = mount()
    create.mutate.mockImplementation((_a, opts) => opts?.onError?.({ response: { status: 422, data: { detail: {
      code: 'dc_load_invalid', field: 'dc_load.layout.du_count',
      message: 'dc_load.layout.du_count: 120 units do not fit the campus. Use fewer.' } } } }))
    await userEvent.click(screen.getByTestId('dc-form-create'))
    const e = screen.getByTestId('dc-form-error-layout').textContent ?? ''
    expect(e.startsWith('Campus layout: 120 units do not fit')).toBe(true)
    expect(e).not.toContain('dc_load')
  })

  it('shows a refusal with no field in the general slot', async () => {
    const create = mount()
    create.mutate.mockImplementation((_a, opts) => opts?.onError?.({ response: { status: 422, data: { detail: {
      code: 'dc_load_invalid', field: 'dc_load', message: 'dc_load: must be an object' } } } }))
    await userEvent.click(screen.getByTestId('dc-form-create'))
    expect(screen.getByTestId('dc-form-error-other').textContent).toBe('must be an object')
  })

  it('maps backend field keys to form fields', () => {
    expect(dcFieldOf('dc_load.phases.0.it_mw')).toBe('it_load')
    expect(dcFieldOf('dc_load.architecture')).toBe('architecture')
    expect(dcFieldOf('dc_load.backup.mode')).toBe('backup')
    expect(dcFieldOf('dc_load')).toBeNull()
    expect(dcRefusalText(null, 'dc_load: must be an object')).toBe('must be an object')
  })
})
