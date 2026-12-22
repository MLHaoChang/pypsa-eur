import { afterEach, expect, it, vi } from 'vitest'
import { appendFileSync } from 'node:fs'
const log = (...a: unknown[]) => appendFileSync('/tmp/claude-0/s/557824004393/scratchpad/rev-c/ui/out.txt', a.map(x => typeof x === 'string' ? x : x === null ? 'null' : JSON.stringify(x)).join(' ') + '\n')
import { render, screen, cleanup, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import fixture from '/home/user/pypsa-eur/pypsa-gui/frontend/src/test/fixtures/dcArchitectureCompare.json'
import DcArchitectureSection from '/home/user/pypsa-eur/pypsa-gui/frontend/src/pages/DcArchitectureSection'
import DcBackupSection from '/home/user/pypsa-eur/pypsa-gui/frontend/src/pages/DcBackupSection'
import { torsionalLine, settingRows } from '/home/user/pypsa-eur/pypsa-gui/frontend/src/pages/hubDesign/loadSmoothingWords'
const campus = vi.hoisted(() => ({ compareDcArchitecture: vi.fn(), assessDcBackup: vi.fn() }))
vi.mock('/home/user/pypsa-eur/pypsa-gui/frontend/src/api/campusElectrical', async () => ({ ...(await vi.importActual<object>('/home/user/pypsa-eur/pypsa-gui/frontend/src/api/campusElectrical')), campusApi: campus }))
const results = vi.hoisted(() => ({ getEhTemplate: vi.fn() }))
vi.mock('/home/user/pypsa-eur/pypsa-gui/frontend/src/api/simulation', () => ({ resultsApi: results }))
vi.mock('/home/user/pypsa-eur/pypsa-gui/frontend/src/api/reserves', async () => ({ ...(await vi.importActual<object>('/home/user/pypsa-eur/pypsa-gui/frontend/src/api/reserves')), reservesApi: { get: vi.fn().mockResolvedValue(null) } }))
afterEach(cleanup)
const show = (el: JSX.Element) => { const client = new QueryClient({ defaultOptions:{queries:{retry:false}} }); render(<QueryClientProvider client={client}>{el}</QueryClientProvider>); return client }
const proof = { verdict:'pass', reason:null, strings_in_service:7, window_unserved_mwh:0, on_grid_unserved_mwh:0 }
it('backup: IT load 36 -> 72 MW and autonomy change after Assess', async () => {
  const meta = (it: number, h: number) => ({ id:'eh_datacenter', dc_load:{ spec:{ phases:[{cod:'2030-01-01', it_mw: it}], backup:{ mode:'bess', bess:{ autonomy_h:h } } } } })
  results.getEhTemplate.mockResolvedValue(meta(36, 4))
  campus.assessDcBackup.mockResolvedValue({ mode:'bess', verdict:'pass', window:{first:'2030-01-14 18:00:00',hours:4,snapshots:4,energy_mwh:110.4},
    sizing:{strings_n:7,strings:7,string_mw:5,redundancy:'N+1',e_mwh:145.8,e_usable_mwh_per_string:16,shortfall_mw:27.6,critical_peak_mw:27.6,firm_genset_mw:0},
    proofs:{genset:proof,bess:proof}, cost:{years:20,discount_rate:.07,currency:'EUR',money_year:2025,delta:-1,npv_genset:9e6,npv_chosen:7e6,lines:[],inputs:[]}, notes:[], built:{mode:'genset',notes:[]} })
  const c = show(<DcBackupSection name="A" />)
  await userEvent.click(await screen.findByTestId('dc-backup-assess')); await screen.findByTestId('dc-backup-result')
  results.getEhTemplate.mockResolvedValue(meta(72, 8)); await c.refetchQueries()
  await new Promise(r => setTimeout(r, 200))
  log('BACKUP after IT 36->72, autonomy 4->8: data-stale=', screen.getByTestId('dc-backup-result').getAttribute('data-stale'), 'stale line:', screen.queryByTestId('dc-backup-stale'), '| proof', screen.getByTestId('dc-backup-proof-bess').textContent)
})
it('architecture: price field edited after Compare', async () => {
  results.getEhTemplate.mockResolvedValue({ dc_load:{ spec:{ architecture:'ac' } } })
  campus.compareDcArchitecture.mockResolvedValue(fixture)
  show(<DcArchitectureSection name="A" />)
  await userEvent.type(await screen.findByTestId('dc-architecture-price'), '50')
  await userEvent.click(screen.getByTestId('dc-architecture-compare')); await screen.findByTestId('dc-architecture-result')
  await userEvent.type(screen.getByTestId('dc-architecture-price'), '0')
  log('ARCH price now', (screen.getByTestId('dc-architecture-price') as HTMLInputElement).value, 'sent', campus.compareDcArchitecture.mock.calls[0], 'stale=', screen.getByTestId('dc-architecture-result').getAttribute('data-stale'), screen.getByTestId('dc-architecture-price-used').textContent)
})
it('torsional', () => {
  log('TORSIONAL', torsionalLine([{ state:'fail', reason:"Shaping is switched off, so this band's oscillation reaches the connection point.", assumed:[] } as never]))
  log('SETTINGS', JSON.stringify(settingRows({ settings:{ filter:'lowpass', recovery_s: 600 }, ramp_as_run: 2, cutoff_hz: 0.01 } as never).slice(0,8)))
})
