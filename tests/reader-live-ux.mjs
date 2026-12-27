import assert from 'node:assert/strict'
import { readFile, stat } from 'node:fs/promises'
import { homedir } from 'node:os'
import { pathToFileURL } from 'node:url'

const { webkit, devices } = await import(process.env.PLAYWRIGHT_MODULE ?
  pathToFileURL(process.env.PLAYWRIGHT_MODULE).href : 'playwright')
const [evidencePath, screenshot] = process.argv.slice(2)
if (!evidencePath || !screenshot) {
  throw new Error('Usage: node tests/reader-live-ux.mjs EVAL_EVIDENCE.json SCREENSHOT.png')
}
const row = JSON.parse(await readFile(evidencePath, 'utf8')).find((turn) => turn.case === 'c')
assert.ok(row?.cards?.length, 'Run the author eval before inspecting its cards')
const base = process.env.READER_API_URL || 'https://backend-production-cbc05716.up.railway.app'
const app = process.env.READER_WEB_URL || 'http://127.0.0.1:4173'
const tokenPath = process.env.EVAL_TOKEN_FILE || homedir() + '/.config/medium-that-isnt-slop/eval-user-token'
assert.equal((await stat(tokenPath)).mode & 0o077, 0, 'Eval credential must be owner-only')
const token = (await readFile(tokenPath, 'utf8')).trim()
const profile = await fetch(base + '/api/me', { headers: { Authorization: 'Bearer ' + token } })
assert.equal(profile.status, 200)
const { display_name, is_admin } = await profile.json()
assert.equal(display_name, 'Eval Test User')
assert.equal(is_admin, false)

const browser = await webkit.launch({ headless: true })
try {
  const page = await browser.newPage({ ...devices['iPhone 13'] })
  await page.addInitScript(({ base, token }) => {
    localStorage.server = base
    localStorage.setItem('reader:' + base + ':token', token)
  }, { base, token })
  await page.goto(app)
  await page.getByText(row.after_ids.length + ' articles', { exact: true }).waitFor()
  await page.getByRole('button', { name: 'Chat', exact: true }).click()
  const turn = page.locator('[data-message-id=' + JSON.stringify(row.message_id) + ']')
  const cards = turn.locator('.chat-card')
  await cards.first().waitFor()
  const rendered = await cards.evaluateAll((items) => items.map((link) => ({
    url: link.href, title: link.querySelector('strong').textContent,
  })))
  assert.deepEqual(rendered, row.cards.map((card) => ({
    url: card.url, title: card.title && card.title !== card.url ? card.title : 'Open original article',
  })))
  await cards.first().scrollIntoViewIfNeeded()
  await page.screenshot({ path: screenshot })
  console.log('Headless WebKit verified titles and links for all ' + row.cards.length + ' author eval cards.')
} finally {
  await browser.close()
}
