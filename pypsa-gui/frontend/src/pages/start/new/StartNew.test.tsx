// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/PyPSA/pypsa-eur>
// SPDX-License-Identifier: MIT
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it, vi } from 'vitest'
import { projectsApi } from '../../../api/projects'
import siteForm from '../../hubDesign/siteFormFixture.json'
import { initialDraft, requestBody, setStage, type SiteForm } from '../../hubDesign/genericSite'
import { dcLoadBody, initialDcDraft } from '../../hubDesign/dcLoadForm'
import { TEMPLATES } from '../../../layout/NewProjectWizard'
import { StartNew } from './StartNew'

const start = vi.hoisted(() => vi.fn())
vi.mock('./useStartCreation', () => ({ useStartCreation: () => ({
  start, back: vi.fn(), retry: vi.fn(), confirm: vi.fn(), cancel: vi.fn(), confirming: false, clearNameConflict: vi.fn(),
}) }))

function show(props: Partial<React.ComponentProps<typeof StartNew>> = {}) {
  start.mockReset()
  return render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <StartNew projects={[]} onOpened={vi.fn()} {...props} />
  </QueryClientProvider>)
}
function heading(name: string) {
  const headings = screen.getAllByRole('heading', { level: 1 })
  expect(headings).toHaveLength(1)
  const target = screen.getByRole('heading', { name, level: 1 })
  expect(document.activeElement).toBe(target)
}

it('enters and returns from the kind choice using keyboard and retains the selected kind', async () => {
  show()
  const user = userEvent.setup()
  heading('What do you want to plan?')
  await user.tab()
  expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Data centre' }))
  await user.keyboard('{Enter}')
  heading('How do you want to begin?')
  await user.click(screen.getByRole('button', { name: 'Back' }))
  heading('What do you want to plan?')
  expect(screen.getByRole('button', { name: 'Data centre' }).closest('[aria-current]')?.getAttribute('aria-current')).toBe('true')
})

it('offers a diagram and own site for a kind without substituting an example', async () => {
  const onDiagram = vi.fn()
  show({ onDiagram })
  const user = userEvent.setup()
  await user.click(screen.getByRole('button', { name: 'Port' }))
  expect(screen.getByText('No example yet')).toBeTruthy()
  expect(screen.queryByRole('button', { name: 'Take the example' })).toBeNull()
  expect(screen.getByRole('button', { name: 'Build it myself' })).toBeTruthy()
  await user.click(screen.getByRole('button', { name: 'Read my own diagram' }))
  expect(onDiagram).toHaveBeenCalledExactlyOnceWith('port')
  expect(start).not.toHaveBeenCalled()
})

it('retains the wizard data centre request body and names the default example from the catalog', async () => {
  show()
  const user = userEvent.setup()
  await user.click(screen.getByRole('button', { name: 'Data centre' }))
  await user.click(screen.getByRole('button', { name: 'Take the example' }))
  heading('Create project')
  const template = TEMPLATES.find(row => row.id === 'eh_datacenter')!
  const input = screen.getByRole('textbox', { name: 'Project name' }) as HTMLInputElement
  expect(input.value).toBe(template.name)
  await user.clear(input)
  await user.type(input, 'Example named site{Enter}')
  expect(start).toHaveBeenCalledExactlyOnceWith({
    name: 'Example named site', templateId: template.id, params: dcLoadBody(initialDcDraft(), template.id),
  })
})

it('keeps optional import ways and classic examples separate', async () => {
  const onWorkbook = vi.fn()
  show({ onWorkbook })
  const user = userEvent.setup()
  expect(screen.queryByRole('button', { name: 'From a model or project file' })).toBeNull()
  await user.click(screen.getByRole('button', { name: 'From a filled workbook' }))
  expect(onWorkbook).toHaveBeenCalledTimes(1)
  expect(screen.queryByRole('button', { name: 'IEEE 14-Bus' })).toBeNull()
  await user.click(screen.getByRole('button', { name: /classic networks/i }))
  await user.click(screen.getByRole('button', { name: 'IEEE 14-Bus' }))
  heading('Create project')
  await user.click(screen.getByRole('button', { name: 'Create project' }))
  expect(start).toHaveBeenCalledExactlyOnceWith({ name: 'IEEE 14-Bus', templateId: 'ieee14' })
})

it('explains denied creation and omits creation actions', () => {
  show({ disabled: 'Example permission required' })
  expect(screen.getByText('Example permission required')).toBeTruthy()
  expect(screen.queryByRole('button', { name: 'Data centre' })).toBeNull()
})

it('does not offer an off-grid example for a grid-connected microgrid', async () => {
  show()
  const user = userEvent.setup()
  await user.click(screen.getByRole('button', { name: 'Island microgrid' }))
  const choice = screen.getByRole('radiogroup', { name: 'Is there a grid?' })
  expect(within(choice).getByRole('radio', { name: 'Yes' })).toBeTruthy()
  await user.click(within(choice).getByRole('radio', { name: 'Yes' }))
  expect(screen.queryByRole('button', { name: 'Take the example' })).toBeNull()
  await user.click(within(choice).getByRole('radio', { name: 'No' }))
  expect(screen.getByRole('button', { name: 'Take the example' })).toBeTruthy()
  expect(screen.queryByRole('button', { name: 'Build it myself' })).toBeNull()
  expect(screen.getByText('Not available yet for a site without a grid.')).toBeTruthy()
})

it('validates own-site input and sends the exact existing site request body', async () => {
  const form = siteForm as SiteForm
  const getForm = vi.spyOn(projectsApi, 'getSiteTemplateForm').mockResolvedValue(form)
  try {
    show()
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'Industrial plant' }))
    await user.click(screen.getByRole('button', { name: 'Build it myself' }))
    heading('Create project')
    const load = await screen.findByRole('textbox', { name: 'Peak load in stage 1' })
    await user.clear(load)
    await user.type(load, '0x10')
    await user.click(screen.getByRole('button', { name: 'Create project' }))
    expect(start).not.toHaveBeenCalled()
    expect(screen.getByRole('status').textContent).toMatch(/enter a number/i)
    await user.clear(load)
    await user.type(load, '22.5')
    await user.click(screen.getByRole('button', { name: 'Create project' }))
    expect(start).not.toHaveBeenCalled()
    expect(screen.getByRole('status').textContent).toMatch(/above the 20 MW available from the grid/)
    await user.clear(load)
    await user.type(load, '9.5')
    await user.click(screen.getByRole('button', { name: 'Create project' }))
    expect(start).toHaveBeenCalledExactlyOnceWith({
      name: 'New project', templateId: 'eh_site',
      params: requestBody(setStage(initialDraft(form), 0, 'peak_mw', 9.5)),
    })
  } finally {
    getForm.mockRestore()
  }
})

it('shows the shared loading and failure states when site settings need to be retried', async () => {
  let rejectSettings!: (error: Error) => void
  const pendingSettings = new Promise<SiteForm>((_, reject) => { rejectSettings = reject })
  const getForm = vi.spyOn(projectsApi, 'getSiteTemplateForm')
    .mockReturnValueOnce(pendingSettings)
    .mockResolvedValueOnce(siteForm as SiteForm)
  try {
    show()
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'Port' }))
    await user.click(screen.getByRole('button', { name: 'Build it myself' }))
    const pending = screen.getByRole('region', { name: 'Loading site settings', busy: true })
    expect(pending.querySelector('[data-placeholder="form"]')).toBeTruthy()
    expect(getForm).toHaveBeenCalledTimes(1)
    rejectSettings(new Error('Site settings are offline'))
    const failure = await screen.findByRole('alert')
    expect(failure.textContent).toContain('Site settings are offline')
    expect(failure.textContent).toContain('The site settings could not be read')
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('textbox', { name: 'Peak load in stage 1' })).toBeTruthy()
    expect(getForm).toHaveBeenCalledTimes(2)
  } finally {
    getForm.mockRestore()
  }
})


it.each([
  ['Industrial plant', 'industrial', '8', 'of an industrial plant'],
  ['Data centre', 'other', '5', 'for the Other site preset'],
  ['Truck charging depot', 'other', '5', 'for the Other site preset'],
  ['Mining concentrator', 'other', '5', 'for the Other site preset'],
])('uses a fitting own-site preset for %s', async (kind, type, load, preset) => {
  const getForm = vi.spyOn(projectsApi, 'getSiteTemplateForm').mockResolvedValue(siteForm as SiteForm)
  try {
    show()
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: kind }))
    await user.click(screen.getByRole('button', { name: 'Build it myself' }))
    expect((await screen.findByRole<HTMLSelectElement>('combobox', { name: 'Kind of own site' })).value).toBe(type)
    expect(screen.getByRole<HTMLInputElement>('textbox', { name: 'Peak load in stage 1' }).value).toBe(load)
    expect(screen.getByText(`These are starting values ${preset}. Change them to yours.`)).toBeTruthy()
  } finally {
    getForm.mockRestore()
  }
})
