import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'
import { buildManualRow, connectionNotes, dataOfText, mergeWorksheet, modeName, oncePerConnection, unpricedRankingWarning, WORKSHEET_CSV_HEADER, worksheetCsvRows, ZERO_REASON_TEXT, CRITICALITY_PER_YEAR_LABEL, unpricedModeCount, setVollText, SOLVER_VOLL_LABEL, unpricedNote } from './fmea'
import { GOAL_CARD_TITLE, GOAL_VOLL_LABEL } from '../hubDesign/cards/goalCardWords'
import type { CoptPayload } from './adequacy'
import { STUDY_REPRICE } from './fmeaSourceWords'

const copt: CoptPayload = {
  engine: 'copt', fidelity: 'analytic_convolution',
  metrics: { lole_hours: 1, eue_mwh: 2, lolp_max: 0.1, time_basis: 'hours_per_year' },
  fleet: { units: 2, must_take: 0, delta_mw: 1 },
  voll_eur_per_mwh: 3000,
  per_mode: [
    { mode_id: 'generator:g1:forced_outage', component_class: 'Generator',
      name: 'g1', failure_class: 'A', occurrence_per_year: 8, occurrence_basis: 'EFORd',
      severity_eur: 1000, criticality_eur_per_year: 8000, delta_eue_mwh: 2.6,
      in_metric_scope: true, engine: 'copt', fidelity: 'analytic_convolution' },
    { mode_id: 'generator:g2:forced_outage', component_class: 'Generator',
      name: 'g2', failure_class: 'A', occurrence_per_year: 4, occurrence_basis: 'EFORd',
      severity_eur: 500, criticality_eur_per_year: 2000, delta_eue_mwh: 0.6,
      in_metric_scope: true, engine: 'copt', fidelity: 'analytic_convolution' },
  ],
}

const sidecar = {
  version: 3,
  manual_rows: [{
    mode_id: 'manual:cyber', component_class: 'Network', name: 'cyber',
    failure_class: 'D', occurrence_per_year: 0.5, occurrence_basis: 'expert',
    severity_eur: 10000, criticality_eur_per_year: 5000, in_metric_scope: false,
    mitigability: 'segmentation', engine: 'expert', fidelity: 'expert_judgement',
  }],
  overlays: { 'generator:g1:forced_outage': { mitigability: 'N-1 reserve' } },
}

describe('mergeWorksheet', () => {
  it('interleaves computed and manual rows on one criticality ranking', () => {
    const rows = mergeWorksheet(copt, sidecar)
    expect(rows.map(r => r.name)).toEqual(['g1', 'cyber', 'g2'])
    expect(rows.map(r => r.editable)).toEqual([false, true, false])
  })
  it('re-attaches overlays to computed rows by mode_id', () => {
    const rows = mergeWorksheet(copt, sidecar)
    expect(rows.find(r => r.name === 'g1')?.mitigability).toBe('N-1 reserve')
    expect(rows.find(r => r.name === 'g2')?.mitigability).toBe('')
  })
  it('is empty-safe on 204s from either side', () => {
    expect(mergeWorksheet(null, null)).toEqual([])
    expect(mergeWorksheet(copt, null)).toHaveLength(2)
    expect(mergeWorksheet(null, sidecar)).toHaveLength(1)
  })
})

describe('mergeWorksheet — unpriced modes (no VOLL)', () => {
  // Since #1645 /fmea_modes with no VOLL sends null € fields: never €0.
  const unpriced: CoptPayload = {
    ...copt,
    voll_eur_per_mwh: 0,
    per_mode: [
      { ...copt.per_mode![0], name: 'zeta', severity_eur: null, criticality_eur_per_year: null },
      { ...copt.per_mode![1], name: 'alpha', severity_eur: null, criticality_eur_per_year: null },
    ],
  } as unknown as CoptPayload
  it('keeps a null severity and criticality as null, not 0', () => {
    const rows = mergeWorksheet(unpriced, null)
    expect(rows.map(r => r.severity_eur)).toEqual([null, null])
    expect(rows.map(r => r.criticality_eur_per_year)).toEqual([null, null])
  })
  it('keeps a manual row with no € as null, not 0', () => {
    const rows = mergeWorksheet(null, { ...sidecar, manual_rows: [{ ...sidecar.manual_rows[0],
      severity_eur: null, criticality_eur_per_year: undefined }] })
    expect(rows[0].severity_eur).toBeNull()
    expect(rows[0].criticality_eur_per_year).toBeNull()
  })
  it('sorts unpriced modes after every priced one, by name', () => {
    const rows = mergeWorksheet(unpriced, sidecar)
    expect(rows.map(r => r.name)).toEqual(['cyber', 'alpha', 'zeta'])
  })
  it('counts the unpriced modes for the visible line', () => {
    expect(unpricedModeCount(mergeWorksheet(unpriced, sidecar))).toBe(2)
    expect(unpricedModeCount(mergeWorksheet(copt, sidecar))).toBe(0)
  })
  it('writes an empty CSV cell for an unpriced €', () => {
    const [row] = worksheetCsvRows(mergeWorksheet(unpriced, null))
    expect(row[WORKSHEET_CSV_HEADER.indexOf('severity_eur')]).toBe('')
    expect(row[WORKSHEET_CSV_HEADER.indexOf('criticality_eur_per_year')]).toBe('')
  })
  it('closes the CSV with a note row saying why, only when a mode is unpriced', () => {
    const csv = worksheetCsvRows(mergeWorksheet(unpriced, null))
    expect(csv).toHaveLength(3)
    expect(csv[2]).toEqual(['Not priced: 2 modes are listed last and left out of the ranking. ' +
      'Set the Value of Lost Load (VOLL) in Solver settings.'])
    expect(worksheetCsvRows(mergeWorksheet(copt, sidecar))).toHaveLength(3)
    expect(worksheetCsvRows(mergeWorksheet(unpriced, null), true)[2][0])
      .toContain('Set the price of undelivered energy on the Goal card.')
  })
})

describe('worksheetCsvRows', () => {
  it('matches the IEC 60812-shaped header column for column', () => {
    const rows = worksheetCsvRows(mergeWorksheet(copt, sidecar))
    expect(rows[0]).toHaveLength(WORKSHEET_CSV_HEADER.length)
    const g1 = rows[0]
    expect(g1[WORKSHEET_CSV_HEADER.indexOf('criticality_eur_per_year')]).toBe(8000)
    expect(g1[WORKSHEET_CSV_HEADER.indexOf('mitigability')]).toBe('N-1 reserve')
    expect(g1[WORKSHEET_CSV_HEADER.indexOf('engine')]).toBe('copt')
  })
  it('has no RPN and no Action Priority column', () => {
    expect(WORKSHEET_CSV_HEADER.join(',')).not.toMatch(/rpn|action_priority/i)
  })
})

describe('buildManualRow', () => {
  it('computes criticality as occurrence × severity and labels provenance', () => {
    const r = buildManualRow({ name: 'Fuel supply loss', occurrencePerYear: 0.2, severityEur: 5000 })
    expect(r.criticality_eur_per_year).toBe(1000)
    expect(r.engine).toBe('expert')
    expect(r.fidelity).toBe('expert_judgement')
    expect(r.failure_class).toBe('D')
    expect(r.mode_id).toBe('manual:fuel_supply_loss')
  })
  it('clamps negatives to zero (the contract forbids negative criticality)', () => {
    const r = buildManualRow({ name: 'x', occurrencePerYear: -1, severityEur: 100 })
    expect(r.occurrence_per_year).toBe(0)
    expect(r.criticality_eur_per_year).toBe(0)
  })
})


describe('mergeWorksheet across computed classes (Phase 4)', () => {
  it('interleaves A, B and parametric C rows on one ranking', () => {
    const modes = {
      per_mode: [
        { mode_id: 'generator:g1:forced_outage', component_class: 'Generator',
          name: 'g1', failure_class: 'A', occurrence_per_year: 8,
          occurrence_basis: 'EFORd', severity_eur: 100,
          criticality_eur_per_year: 800, in_metric_scope: true,
          engine: 'copt', fidelity: 'analytic_convolution' },
        { mode_id: 'link:tie:forced_outage', component_class: 'Link',
          name: 'tie', failure_class: 'B', occurrence_per_year: 7.3,
          occurrence_basis: 'FOR', severity_eur: 500,
          criticality_eur_per_year: 3650, in_metric_scope: true,
          engine: 'lp_proxy', fidelity: 'deterministic_scenario' },
        { mode_id: 'scenario:cold_snap', component_class: 'Network',
          name: '1-in-20 cold snap', failure_class: 'C',
          occurrence_per_year: 0.05, occurrence_basis: 'scenario:parametric',
          severity_eur: 40000, criticality_eur_per_year: 2000,
          in_metric_scope: true,
          engine: 'lp_proxy', fidelity: 'deterministic_scenario' },
      ],
      sweep_status: 'done',
    }
    const rows = mergeWorksheet(modes, null)
    expect(rows.map(r => r.failure_class)).toEqual(['B', 'C', 'A'])
    // The parametric label rides in the occurrence basis for the UI.
    expect(rows[1].occurrence_basis).toContain('parametric')
  })
})

describe('unpricedRankingWarning', () => {
  const rows = [{ mode_id: 'g:a:forced_outage', criticality_eur_per_year: 0 }]

  it('warns when VoLL is unset, because every criticality is then zero', () => {
    const w = unpricedRankingWarning({ per_mode: rows, voll_eur_per_mwh: 0 })
    expect(w).toContain('Value of Lost Load')
  })

  it('stays silent once the ranking is actually priced', () => {
    expect(unpricedRankingWarning({ per_mode: rows, voll_eur_per_mwh: 3000 })).toBeNull()
  })

  it('says nothing when there are no rows to rank', () => {
    expect(unpricedRankingWarning({ per_mode: [], voll_eur_per_mwh: 0 })).toBeNull()
  })

  it('stays silent when the payload omits VoLL, rather than guessing', () => {
    expect(unpricedRankingWarning({ per_mode: rows })).toBeNull()
    expect(unpricedRankingWarning(null)).toBeNull()
  })
})

// P29 (B3): `zero_reason` rides from per_mode onto the row; manual rows carry
// null; an unknown value is dropped. The CSV is byte-stable: same header,
// same columns, no reason column.
describe('zero_reason', () => {
  const withReasons: CoptPayload = { ...copt, per_mode: [
    { ...copt.per_mode[0], severity_eur: 0, criticality_eur_per_year: 0, zero_reason: 'no_shortfall' },
    { ...copt.per_mode[1], zero_reason: 'bogus' },
  ] }
  it('is forwarded for computed rows and null for manual rows', () => {
    const rows = mergeWorksheet(withReasons, sidecar)
    expect(rows.find(r => r.name === 'g1')?.zero_reason).toBe('no_shortfall')
    expect(rows.find(r => r.name === 'g2')?.zero_reason ?? null).toBeNull()
    expect(rows.find(r => r.name === 'cyber')?.zero_reason).toBeNull()
  })
  it('has one text per reason', () => {
    expect(ZERO_REASON_TEXT).toEqual({
      no_shortfall: 'no shortfall — the site copes without it',
      no_outage_data: 'no outage frequency (outage rate or repair time missing or zero)',
      unpriced: 'no price set for undelivered energy',
      out_of_scope: 'not counted (outside the electricity metric)',
    })
  })
  it('leaves the CSV unchanged', () => {
    expect(WORKSHEET_CSV_HEADER).toEqual([
      'mode_id', 'failure_class', 'component', 'name',
      'occurrence_per_year', 'occurrence_basis',
      'severity_eur', 'criticality_eur_per_year', 'delta_eue_mwh', 'delta_eue_basis',
      'in_metric_scope', 'mitigability', 'engine', 'fidelity',
    ])
    const strip = (p: CoptPayload): CoptPayload => ({ ...p, per_mode: p.per_mode.map(m => {
      const { zero_reason: _z, ...rest } = m as Record<string, unknown>
      return rest as typeof m
    }) })
    expect(worksheetCsvRows(mergeWorksheet(withReasons, sidecar)))
      .toEqual(worksheetCsvRows(mergeWorksheet(strip(withReasons), sidecar)))
  })
})

describe('criticality column label', () => {
  it('is one shared string in the FMEA tab and the EH panel', () => {
    expect(CRITICALITY_PER_YEAR_LABEL).toBe('Criticality €/yr')
    for (const file of ['FmeaTab.tsx', 'EhReferenceDesignPanel.tsx']) {
      const src = readFileSync(`${__dirname}/${file}`, 'utf8')
      expect(src).toContain('CRITICALITY_PER_YEAR_LABEL')
      expect(src).not.toMatch(/Criticality[ (]*€\/yr/)
    }
  })
})

// UX 2 on #1662: the VOLL link names the input as the place it lands names
// it, in each mode (EXPERT-GUIDED-1). Each label is pinned to its owner.
describe('setVollText names the VOLL input as its landing place does', () => {
  const read = (rel: string) => readFileSync(`${__dirname}/${rel}`, 'utf8')
  it('Expert: Solver settings\' own field label', () => {
    expect(read('../SolverSettings.tsx')).toContain(`label="${SOLVER_VOLL_LABEL}"`)
    expect(setVollText(false)).toBe('Set the Value of Lost Load (VOLL) in Solver settings')
  })
  it('Guided: the Goal card\'s own row label and title', () => {
    expect(read('../hubDesign/cards/GoalCard.tsx')).toContain('<Term k="voll_plain">{GOAL_VOLL_LABEL}</Term>')
    expect(read('../hubDesign/shared/CardShell.tsx')).toContain(`goal: '${GOAL_CARD_TITLE}'`)
    expect(setVollText(true)).toBe('Set the price of undelivered energy on the Goal card')
  })
})

describe('mergeWorksheet — study rows (template-e2e 24)', () => {
  const mode = (mode_id: string, failure_class: string, crit: number | null) => ({
    mode_id, name: mode_id, failure_class, component_class: 'Link',
    occurrence_per_year: 1, criticality_eur_per_year: crit, severity_eur: crit,
  })
  const per_mode = [mode('b1', 'B', 100), mode('b2', 'B', 0), mode('a1', 'A', 5000)]
  it('keeps the study order (B then A), never re-ranking across classes', () => {
    const rows = mergeWorksheet({ per_mode, source: 'eh_study' }, null)
    expect(rows.map(r => r.mode_id)).toEqual(['b1', 'b2', 'a1'])
  })
  it('still ranks live rows by criticality', () => {
    const rows = mergeWorksheet({ per_mode, source: 'live' }, null)
    expect(rows.map(r => r.mode_id)).toEqual(['a1', 'b1', 'b2'])
  })
  it('puts manual rows after the study rows', () => {
    const manual = buildManualRow({ name: 'm', occurrencePerYear: 1, severityEur: 1e9 })
    const rows = mergeWorksheet({ per_mode, source: 'eh_study' },
      { version: 1, manual_rows: [manual], overlays: {} })
    expect(rows.map(r => r.mode_id).slice(0, 3)).toEqual(['b1', 'b2', 'a1'])
    expect(rows).toHaveLength(4)
  })
})

describe('unpriced study rows (template-e2e 24)', () => {
  it('does not say they are listed last, since they keep the study order', () => {
    expect(unpricedNote(4, true)).toBe('Not priced: 4 modes have no price for undelivered energy.')
    expect(unpricedNote(1, true)).toBe('Not priced: 1 mode has no price for undelivered energy.')
    expect(unpricedNote(4)).toMatch(/listed last/)
  })
  it('closes the CSV with the re-run note for study rows', () => {
    const rows = mergeWorksheet({ per_mode: [{ mode_id: 'b1', name: 'b1', failure_class: 'B',
      criticality_eur_per_year: null, severity_eur: null }], source: 'eh_study' }, null)
    const last = worksheetCsvRows(rows, false, true).at(-1)![0] as string
    expect(last).toContain('no price for undelivered energy')
    expect(last).toContain(STUDY_REPRICE)
  })
})

describe('a connection metered by two links (OUTAGE-DATA-4)', () => {
  const connection = { links: ['grid_import', 'grid_export'], stated: true }
  const pair = { mode_id: 'link:grid_import:forced_outage', name: 'grid_import', connection }

  it('names both links, in the words of the page, and says when the app only takes them as one', () => {
    expect(modeName(pair)).toBe('grid_import and grid_export (one connection)')
    expect(modeName(pair, n => n.replace('_', ' '))).toBe('grid import and grid export (one connection)')
    expect(modeName({ ...pair, connection: { ...connection, stated: false } }))
      .toBe('grid_import and grid_export (taken as one connection)')
    expect(modeName({ mode_id: 'm', name: 'tie' })).toBe('tie')
    expect(dataOfText(pair)).toBeNull()
  })

  it('keeps it through the merge and the export, and adds nothing to other rows', () => {
    const differs = { ...connection, data_of: 'grid_import' }
    const row = { ...copt.per_mode[0], ...pair, connection: differs, connection_notes: ['They differ.'] }
    const [merged] = mergeWorksheet({ ...copt, per_mode: [row] } as CoptPayload, null)
    expect(merged).toMatchObject({ connection: differs, connection_notes: ['They differ.'] })
    expect(worksheetCsvRows([merged])[0][3])
      .toBe('grid_import and grid_export (one connection), with the outage data of grid_import')
    const [plain] = mergeWorksheet(copt, null)
    expect(plain).not.toHaveProperty('connection')
    expect(plain).not.toHaveProperty('connection_notes')
  })

  it('gives each sentence once and each connection once', () => {
    const other: Parameters<typeof modeName>[0] = { mode_id: 'tie', name: 'tie' }
    const rows = [
      { ...pair, connection_notes: ['a', 'b'] }, other,
      { ...pair, mode_id: 'link:grid_export:forced_outage', connection_notes: ['a'] },
    ]
    expect(connectionNotes(rows)).toEqual(['a', 'b'])
    expect(oncePerConnection(rows)).toEqual([rows[0], other])
  })
})
