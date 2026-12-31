import { afterEach, expect, it, vi } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expectAllFieldsNamed } from '../../test-utils/accessibleName'
import { StepMode } from './StepMode'
import { StepYears } from './StepYears'
import { StepWindow } from './StepWindow'
import { StepSampling } from './StepSampling'
import { StepWeights, StepWeightsAdvanced } from './StepWeights'
import { StepPeriodEconomics } from './StepPeriodEconomics'

afterEach(cleanup)
const noop = vi.fn()
const timestamp = '2024-01-01T00:00:00'

it.each([{ periods: [2030] }, { periods: [2030, 2040] }])(
  'distinguishes fields in each step for $periods', async ({ periods }) => {
    const multi = periods.length > 1
    const { container } = render(<>
      <StepMode isMultiPeriod={multi} disabled={false} onToggle={noop} />
      <StepYears periods={periods} onRemovePeriod={noop} newPeriod="" onNewPeriodChange={noop}
        onAddPeriod={noop} addPeriodPending={false} />
      <StepSampling canSampleWeeks sampleNWeeks="2" sampleSeed="" sampledWeeks={[]}
        onSampleNWeeksChange={noop} onSampleSeedChange={noop} onSampleWeeks={noop} sampleWeeksPending={false} />
      <StepWindow isMultiPeriod={multi} periods={periods} noPeriodsFallback={null}
        start="" end="" freq="h" onStartChange={noop} onEndChange={noop} onFreqChange={noop}
        resetRangeLabel={null} onResetToUploadedRange={noop} onApplySnapshots={noop} applySnapshotsPending={false}
        mpMode="per_period" onMpModeChange={noop} mpStart="" mpEnd="" mpFreq="h"
        onMpStartChange={noop} onMpEndChange={noop} onMpFreqChange={noop}
        onApplyMultiPeriod={noop} applyMultiPeriodPending={false} mpPerPeriod={[]} onMpPerPeriodChange={noop} />
      <StepWeights bulkWeight="" onBulkWeightChange={noop} onApplyBulkWeight={noop} applyBulkWeightPending={false} />
      <StepWeightsAdvanced weightings={periods.map(period => ({ period, timestep: timestamp, snapshot: timestamp }))}
        snapshots={[]} snapshotsAreMulti={multi} onWeightChange={noop} updateOneWeightPending={false}
        onDownloadCsv={noop} onUploadCsv={noop} />
      <StepPeriodEconomics periods={periods} periodWeightings={periods.map(period => ({ period }))}
        noPeriodsFallback={null} refPeriod={2030} autoDiscountOn={false} discountRate={0} inflationRate={0}
        bulkYears="" onBulkYearsChange={noop} onApplyBulkYears={noop} applyBulkYearsPending={false}
        bulkObjective="" onBulkObjectiveChange={noop} onApplyBulkObjective={noop} applyBulkObjectivePending={false}
        autoDiscountChecked={false} onAutoDiscountChange={noop} onPeriodColChange={noop} updatePeriodColPending={false}
        loadCarriers={[{ key: 'ac', label: 'Electricity' }]} loadScalersByCarrier={{}} legacyLoadScalers={{}}
        onLoadScalerChange={noop} loadScalerPending={false} loadGrowthPctPerYear={{}} loadGrowthBaseYear={null}
        loadScalersDerived={{}} onLoadGrowthChange={noop} onLoadGrowthBaseYearChange={noop}
        loadGrowthPending={false} loadGrowthError={null} capexBudgetPerPeriod={{}}
        onCapexBudgetChange={noop} capexBudgetPending={false} />
    </>)
    await userEvent.click(screen.getByText('Advanced'))
    expect(await screen.findAllByTitle(/CAPEX budget for this period/)).toHaveLength(periods.length)
    expectAllFieldsNamed(container)
    const names = [...container.querySelectorAll('td [aria-label]')].map(field => field.getAttribute('aria-label'))
    expect(new Set(names).size).toBe(names.length)
    for (const year of periods) {
      for (const head of ['Years', 'Objective weight', 'Budget M€', ...(multi ? ['Start', 'End', 'Freq'] : [])]) {
        expect(screen.getByLabelText(head + ', ' + year)).toBeTruthy()
      }
      expect(screen.getByLabelText('Objective weight, ' + (multi ? year + ', ' : '') + timestamp)).toBeTruthy()
    }
  },
)
