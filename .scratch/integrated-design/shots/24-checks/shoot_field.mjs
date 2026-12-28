import { open, OUT } from './lib.mjs'
const { b, p } = await open('expert', 'light')
try {
  await p.getByRole('button', { name: 'Skip tour' }).click({ timeout: 1500 }).catch(() => {})
  await p.evaluate(async () => { const { useUIStore } = await import('/src/store/uiStore.ts'); const s = useUIStore.getState()
    s.setSelectedComponent?.({ type: 'Link', name: 'grid_import' }); s.requestPropertiesEdit({ type: 'Link', name: 'grid_import', field: 'physical_connection' }) })
  await p.waitForTimeout(2500)
  const f = p.getByLabel(/Physical connection/).first(); await f.waitFor({ timeout: 8000 }); await f.scrollIntoViewIfNeeded(); await p.waitForTimeout(400)
  const box = await f.boundingBox(); await p.screenshot({ path: `${OUT}/field-expert-light.png`, clip: { x: Math.max(0, box.x - 160), y: Math.max(0, box.y - 260), width: 480, height: 420 } })
  console.log('ok field', JSON.stringify(box))
} catch (e) { console.log('MISS', String(e).slice(0, 300)); await p.screenshot({ path: `${OUT}/miss-field.png` }) } finally { await b.close() }
