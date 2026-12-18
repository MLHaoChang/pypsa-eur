// UX shots for accounts-onboarding 02 (invite link without email).
// S=<dir holding appdata/dev-admin-password> OUT=<dir> node shots.cjs
// Needs the API on :8000 (auth on, no SMTP) and Vite on :5173.
const { chromium } = require('playwright')
const fs = require('fs')
const B = 'http://127.0.0.1:5173'
const pw = fs.readFileSync(process.env.S + '/appdata/dev-admin-password', 'utf8').trim()
const OUT = process.env.OUT
const stamp = Date.now()

async function login(ctx, email, password) {
  const page = await ctx.newPage()
  await page.goto(B + '/login')
  await page.getByLabel('Email', { exact: true }).fill(email)
  await page.getByLabel('Password', { exact: true }).fill(password)
  await page.getByRole('button', { name: /sign in/i }).click()
  await page.waitForURL(u => !u.pathname.startsWith('/login')).catch(async e => { await page.screenshot({ path: process.env.OUT + '/login-fail.png' }); throw new Error('login ' + email + ': ' + e.message.slice(0, 80)) })
  return page
}

async function theme(page, t) {
  const toggle = page.getByRole('button', { name: /^Switch to (light|dark) theme$/ }).first()
  if (await toggle.count()) {
    if ((await toggle.getAttribute('aria-label')) === `Switch to ${t} theme`) await toggle.click()
  } else {
    await page.evaluate(x => { document.documentElement.dataset.theme = x }, t)
  }
}

async function invite(page, email) {
  await page.getByPlaceholder('new.user@example.com').fill(email)
  await page.getByRole('button', { name: 'Invite user' }).click()
}

;(async () => {
  const browser = await chromium.launch()
  const opts = { viewport: { width: 1280, height: 760 }, deviceScaleFactor: 1, permissions: ['clipboard-read', 'clipboard-write'] }
  // One org admin to show the no-link note.
  const setup = await browser.newContext(opts)
  const sp = await login(setup, 'admin@example.com', pw)
  await sp.goto(B + '/admin/users')
  const orgAdmin = `orgadmin-${stamp}@example.com`
  await sp.getByPlaceholder('new.user@example.com').fill(orgAdmin)
  await sp.getByRole('combobox').first().selectOption('admin')
  await sp.getByRole('button', { name: 'Invite user' }).click()
  const link = await sp.getByLabel('Set-password link', { exact: true }).inputValue()
  const token = new URL(link).searchParams.get('token')
  const anon = await browser.newContext()
  const r = await anon.request.post(B + '/api/auth/set-password', { data: { token, password: 'org-admin-pass-1', confirm_password: 'org-admin-pass-1' } })
  if (!r.ok()) throw new Error('org admin set-password ' + r.status() + (await r.text()))
  await setup.close()

  for (const t of ['light', 'dark']) {
    const ctx = await browser.newContext(opts)
    const page = await login(ctx, 'admin@example.com', pw)
    await page.goto(B + '/admin/users')
    await theme(page, t)
    const who = `colleague-${t}-${stamp}@example.com`
    await invite(page, who)
    await page.getByLabel('Set-password link', { exact: true }).waitFor()
    await page.screenshot({ path: `${OUT}/1-panel-${t}.png` })
    await page.getByRole('button', { name: 'Copy set-password link' }).click()
    await page.getByText('Copied', { exact: true }).waitFor()
    await page.screenshot({ path: `${OUT}/2-copied-${t}.png` })
    await page.getByRole('button', { name: 'Revoke link' }).click()
    await page.getByText('Link revoked. Resend to make a new one.').waitFor()
    await page.screenshot({ path: `${OUT}/3-revoked-${t}.png` })
    const row = page.getByRole('row').filter({ hasText: who })
    await row.getByRole('button', { name: 'Resend set-password' }).click()
    await page.getByText('A new link was made. The previous one no longer works.').waitFor()
    await page.waitForTimeout(300)
    await page.screenshot({ path: `${OUT}/4-resend-${t}.png` })
    await ctx.close()

    const octx = await browser.newContext(opts)
    const op = await login(octx, orgAdmin, 'org-admin-pass-1')
    await op.goto(B + '/admin/users')
    await theme(op, t)
    await invite(op, `member-${t}-${stamp}@example.com`)
    await op.getByText(/Ask a super-admin to share a set-password link/).waitFor()
    await op.screenshot({ path: `${OUT}/5-org-admin-${t}.png` })
    await octx.close()
  }
  await browser.close()
  console.log('shots ok')
})().catch(e => { console.error('SHOTS FAIL', e.message.slice(0, 400)); process.exit(1) })
