// template-e2e 09 (b) (owner decision TE0912-HORIZON-1): a template's recommended study size
// (`budget_solves` in eh_template.json, 6 on the staged concentrator) reaches both forms the study is
// started from: Guided reads `formFromTemplate` (useTemplateForm), Expert applies the same function to
// its pack settings. A template without one leaves the field blank (the server default).
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { resultsApi, type EhTemplateMeta } from '../../api/simulation'
import { useUIStore } from '../../store/uiStore'
import { buildGoalFreeStudyBody, EhReferenceDesignPanel, formFromTemplate } from './EhReferenceDesignPanel'

vi.mock('../../api/simulation', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/simulation')>()
  const none = () => vi.fn().mockResolvedValue(null)
  return {
    ...actual,
    resultsApi: {
      ...actual.resultsApi,
      getEhStudy: none(), getEhReferenceDesign: none(), getEhRedundancy: none(),
      getEhLevers: none(), getEhDtc: none(), getEhDtcPlanning: none(),
      getEhReadiness: none(), getEhTemplate: vi.fn(), startEhStudy: vi.fn(),
    },
  }
})

const CONCENTRATOR: EhTemplateMeta = {
  id: 'eh_concentrator_staged', name: 'Mining Concentrator (staged growth)',
  recommended_archetype: 'weak_flexible', pack_overrides: {}, stages: null, dtc_attribution: null,
  budget_solves: 6,
}

beforeEach(() => {
  useUIStore.setState({ currentProject: 'Demo', ehReportRequest: false, resultsSectionRequest: null })
})
afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('the template study size', () => {
  it('Guided: the form and the study body carry the template\'s 6 steps', () => {
    expect(formFromTemplate(CONCENTRATOR).budget).toBe('6')
    expect(buildGoalFreeStudyBody('weak_flexible', formFromTemplate(CONCENTRATOR)).body)
      .toMatchObject({ budget_solves: 6 })
  })

  it('a template without one leaves the field blank and the body without it', () => {
    const plain = { ...CONCENTRATOR, budget_solves: undefined }
    expect(formFromTemplate(plain).budget).toBe('')
    expect(buildGoalFreeStudyBody('weak_flexible', formFromTemplate(plain)).body)
      .not.toHaveProperty('budget_solves')
  })

  it('Expert: the pack settings show the template\'s 6 steps', async () => {
    vi.mocked(resultsApi.getEhTemplate).mockResolvedValue(CONCENTRATOR as never)
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={client}><EhReferenceDesignPanel /></QueryClientProvider>)
    fireEvent.click(screen.getByTestId('eh-reference-design-toggle'))
    fireEvent.click(await screen.findByTestId('eh-pack-settings-toggle'))
    await waitFor(() => expect((screen.getByTestId('eh-pack-budget') as HTMLInputElement).value).toBe('6'))
  })
})
