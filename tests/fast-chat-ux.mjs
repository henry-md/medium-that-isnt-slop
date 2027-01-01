// Run with node tests/fast-chat-ux.mjs. Use a real streaming HTTP response in WebKit.
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { createServer } from 'node:http'
import { resolve, extname } from 'node:path'
import { webkit, devices } from 'playwright'

const types = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css' }
let account = false, message, visible = 0, streamed = 0, finish
let startText
const ready = new Promise((done) => { startText = done })
const completed = new Promise((done) => { finish = done })
const host = createServer(async (req, res) => {
  const path = new URL(req.url, 'http://localhost').pathname
  const json = (data) => res.writeHead(200, { 'Content-Type': 'application/json' }).end(JSON.stringify(data))
  if (path.startsWith('/api/')) {
    if (path === '/api/auth/register') return json({ device_token: 'fixture', user_id: 2 })
    assert.equal(req.headers.authorization, 'Bearer fixture')
    switch (path) {
      case '/api/me': return json({ id: 2, display_name: 'Eval Test User' })
      case '/api/tags': case '/api/me/liked-tags': return json([])
      case '/api/collection': return json({ article_count: 0 })
      case '/api/articles': return json({ items: [], next_cursor: null })
      case '/api/chat/account': return json({ enabled: true, signed_in: account, pending: !account })
      case '/api/chat/account/login':
        return json({ verification_url: 'https://auth.openai.com/codex/device', user_code: 'TEST-ONLY' })
      case '/api/chat/account/logout':
        account = false
        return json({ enabled: true, signed_in: false })
      case '/api/chat/messages':
        if (req.method === 'POST') {
          message = { chat_id: '2', message_id: '1', stage: 'sent', text: 'Hello', stream: true }
          return json(message)
        }
        return json({ messages: message ? [message] : [] })
      case '/api/chat/messages/1/stream': {
        streamed++
        res.writeHead(200, { 'Content-Type': 'text/event-stream', 'Cache-Control': 'no-store' })
        const event = (delta) => 'data: ' + JSON.stringify({ stage: 'working', delta }) + '\n\n'
        res.write('data: {"stage":"working","progress":"Reading your likes","delta":""}\n\n')
        await ready
        const bytes = Buffer.from(event('Hello 🌞'))
        const split = bytes.indexOf(Buffer.from('🌞')) + 1
        res.write(bytes.subarray(0, split))
        setTimeout(() => res.write(bytes.subarray(split)), 50)
        setTimeout(() => res.write(event(' <b>reader</b>')), 450)
        await completed
        message = { ...message, stream: false, stage: 'replied', reply: 'Hello 🌞 reader', replied_at: 'now' }
        return res.end('data: {"done":true}\n\n')
      }
      case '/api/chat/visible': visible++; return json({})
      default: return res.writeHead(404).end()
    }
  }
  const file = resolve('src', '.' + (path === '/' ? '/index.html' : path))
  if (!file.startsWith(resolve('src') + '/')) return res.writeHead(404).end()
  try {
    const bytes = await readFile(file)
    res.writeHead(200, { 'Content-Type': types[extname(file)] || 'application/octet-stream' }).end(bytes)
  } catch {
    res.writeHead(404).end()
  }
})
await new Promise((done) => host.listen(0, '127.0.0.1', done))
const origin = 'http://127.0.0.1:' + host.address().port
const browser = await webkit.launch()
try {
  const page = await browser.newPage({ ...devices['iPhone 13'] })
  page.setDefaultTimeout(8000)
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  await page.addInitScript((url) => { localStorage.server = url }, origin)
  await page.goto(origin)
  const click = (name) => page.getByRole('button', { name, exact: true }).click()
  await click('Profile')
  await click('Sign in with ChatGPT')
  await page.getByText('TEST-ONLY').waitFor()
  assert.equal(await page.locator('.chat-account a').getAttribute('href'), 'https://auth.openai.com/codex/device')
  account = true
  await page.getByText('Disconnect ChatGPT').waitFor()
  assert.equal(await page.locator('.device-code').count(), 0)
  await click('Chat')
  await page.locator('#chat-text').fill('Hello')
  await click('Send')
  await page.locator('.typing').waitFor()
  assert.equal(await page.locator('.typing i').count(), 3)
  assert.equal((await page.locator('.chat-response').innerText()).trim(), '')
  startText()
  await page.getByText('Hello 🌞', { exact: true }).waitFor()
  assert.equal(await page.locator('.typing').count(), 0)
  await page.getByText('Hello 🌞 <b>reader</b>', { exact: true }).waitFor()
  await page.waitForTimeout(950)
  assert.equal(await page.locator('.partial').textContent(), 'Hello 🌞 <b>reader</b>')
  assert.equal(await page.locator('.partial b').count(), 0)
  assert.equal(visible, 0)
  finish()
  await page.locator('.chat-reply:not(.partial)').waitFor()
  assert.equal((await page.locator('.chat-response').innerText()).trim(), 'Hello 🌞 reader')
  await page.waitForTimeout(300)
  assert.equal(visible, 1)
  assert.equal(streamed, 1)
  assert.equal(await page.locator('.chat-reply').textContent(), 'Hello 🌞 reader')
  await click('Profile')
  await click('Disconnect ChatGPT')
  await page.getByText('Sign in with ChatGPT').waitFor()
  assert.deepEqual(errors, [])
  console.log('WebKit passed device login, split UTF-8 deltas, escaping, concurrent polling, final visibility and logout.')
} finally {
  startText()
  finish()
  await browser.close()
  host.close()
}
