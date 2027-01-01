import assert from 'node:assert/strict'
import { createServer } from 'node:http'
import { readFile } from 'node:fs/promises'
import { extname, resolve } from 'node:path'
import { pathToFileURL } from 'node:url'

const { webkit, devices } = await import(process.env.PLAYWRIGHT_MODULE ?
  pathToFileURL(process.env.PLAYWRIGHT_MODULE).href : 'playwright')
const types = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css' }
const host = createServer(async (req, res) => {
  const path = new URL(req.url, 'http://localhost').pathname
  const file = resolve('src', '.' + (path === '/' ? '/index.html' : path))
  if (!file.startsWith(resolve('src') + '/')) return res.writeHead(404).end()
  try {
    res.writeHead(200, { 'Content-Type': types[extname(file)] || 'application/octet-stream' })
    res.end(await readFile(file))
  } catch {
    res.end()
  }
})
await new Promise((done) => host.listen(0, '127.0.0.1', done))
const origin = 'http://127.0.0.1:' + host.address().port
let browser
try {
  browser = await webkit.launch({ headless: true })
  const page = await browser.newPage({ ...devices['iPhone 13'] })
  const articles = [
    { id: 1, title: 'First story', url: 'https://example.org/one', source_domain: 'example.org' },
    { id: 2, title: 'Second story', url: 'https://example.org/two', source_domain: 'example.org', paywalled: true },
    { id: 3, title: 'Third story', url: 'https://example.org/three', source_domain: 'example.org' },
  ].map((a) => ({ ...a, tags: [], highlights: [], reading_minutes: 2,
                  content_html: '<p>Paragraph for a scroll check.</p>'.repeat(35) }))
  let chat = null, markedVisible = false
  const sends = []
  const calls = []
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  await page.addInitScript((base) => { localStorage.server = base }, origin)
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url())
    const path = url.pathname.slice(4)
    const method = route.request().method()
    calls.push([method, path, Object.fromEntries(url.searchParams)])
    let json
    switch (path) {
      case '/auth/register': json = { device_token: 'mock', user_id: 7 }; break
      case '/me': json = { is_admin: false }; break
      case '/collection': json = { article_count: articles.length }; break
      case '/tags': json = []; break
      case '/next': json = articles.find((a) => a.id > Number(url.searchParams.get('after_article_id'))) || articles[0]; break
      case '/articles': json = { items: articles, next_cursor: null }; break
      case '/search': json = articles; break
      case '/recently-viewed': json = []; break
      case '/chat/messages':
        if (method === 'POST') {
          sends.push(route.request().postDataJSON())
          if (sends.length === 1) return route.abort()
          chat = { message_id: 'test-turn', chat_id: 'test-thread', text: 'Any suggestions?', stage: 'sent', working_events: [] }
          json = chat
        } else json = { messages: chat ? [chat] : [], next_before: null }
        break
      case '/chat/visible': markedVisible = true; json = { reply_visible_at: 'now' }; break
      default: {
        const id = Number(path.split('/').at(-1))
        const index = articles.findIndex((a) => a.id === id)
        if (path.startsWith('/articles/') && index !== -1) {
          if (method === 'DELETE') {
            articles.splice(index, 1)
            json = { article_count: articles.length }
          } else json = articles[index]
        } else return route.fulfill({ status: 404, json: { detail: 'Missing' } })
      }
    }
    await route.fulfill({ json })
  })
  await page.route('https://**', (route) => route.abort())
  await page.goto(origin)
  await page.getByRole('button', { name: 'Swipe view' }).click()
  await page.getByRole('heading', { name: 'First story' }).waitFor()
  assert.equal(await page.getByRole('button', { name: 'Admin', exact: true }).count(), 0)
  const plus = page.getByRole('button', { name: 'Add article controls' })
  assert.equal(await page.locator('#add-controls').isVisible(), false)
  await plus.click()
  await page.getByRole('textbox', { name: 'Article URL' }).waitFor()
  assert.equal(await plus.getAttribute('aria-expanded'), 'true')
  await plus.click()
  assert.equal(await page.locator('#add-controls').isVisible(), false)

  await page.evaluate(() => {
    window.slideFrames = []
    const animate = Element.prototype.animate
    Element.prototype.animate = function (frames, options) {
      if (this.tagName === 'ARTICLE') window.slideFrames.push(frames)
      return animate.call(this, frames, options)
    }
  })
  async function swipe(dx) {
    await page.evaluate((dx) => {
      const element = document.querySelector('article h1')
      for (const [name, touches] of [
        ['touchstart', [{ clientX: 170, clientY: 200 }]],
        ['touchmove', [{ clientX: 170 + dx, clientY: 200 }]],
        ['touchend', []],
      ]) {
        const event = new Event(name, { bubbles: true, cancelable: true })
        Object.defineProperty(event, 'touches', { value: touches })
        element.dispatchEvent(event)
      }
    }, dx)
  }
  await swipe(-120)
  await page.getByRole('heading', { name: 'Second story' }).waitFor()
  await page.waitForFunction(() => window.slideFrames.some((frames) => frames[0].transform === 'translateX(100%)'))
  await page.getByRole('link', { name: /Member-only on Medium/ }).waitFor()
  await page.waitForTimeout(460)
  await swipe(120)
  await page.getByRole('heading', { name: 'First story' }).waitFor()
  assert.equal(calls.some(([, path]) => path.endsWith('/view')), false)

  await page.getByRole('button', { name: 'Title list' }).click()
  await page.getByRole('button', { name: 'Remove First story' }).click()
  await page.getByText('2 articles', { exact: true }).waitFor()
  assert.equal(await page.getByRole('button', { name: 'First story', exact: true }).count(), 0)
  await page.getByRole('button', { name: 'Second story', exact: true }).click()
  await page.getByRole('heading', { name: 'Second story' }).waitFor()
  await page.getByRole('button', { name: 'Remove article', exact: true }).click()
  await page.getByText('1 article', { exact: true }).waitFor()
  await page.getByRole('heading', { name: 'Third story' }).waitFor()

  await page.locator('#search').click()
  await page.getByRole('searchbox').fill('t')
  await page.waitForFunction(() => document.querySelector('#find .story'))
  assert.ok(calls.some(([, path, query]) => path === '/search' && query.scope === 'read' && query.mode === 'fuzzy'))
  await page.getByRole('button', { name: 'Recent', exact: true }).click()
  await page.locator('#search').click()
  await page.getByRole('searchbox').fill('topic')
  await page.locator('select[name=mode]').selectOption('semantic')
  await page.waitForFunction(() => document.querySelector('#find .story'))
  assert.ok(calls.some(([, path, query]) => path === '/search' && query.scope === 'recent' && query.mode === 'semantic'))

  await page.getByRole('button', { name: 'Chat', exact: true }).click()
  assert.equal(await page.locator('#search').isVisible(), false)
  await page.getByRole('textbox', { name: 'Message', exact: true }).fill('Any suggestions?')
  await page.getByRole('button', { name: 'Send', exact: true }).click()
  const failedSend = page.locator('#chat-send-error')
  await failedSend.waitFor()
  assert.match(await failedSend.innerText(), /Check your connection/)
  await failedSend.getByRole('button', { name: 'Retry' }).click()
  const dots = page.locator('.typing')
  await dots.waitFor()
  assert.equal(await failedSend.isVisible(), false)
  assert.equal(sends[0].request_id, sends[1].request_id)
  assert.equal(await dots.locator('i').count(), 3)
  assert.equal(await dots.locator('i').first().evaluate(el => getComputedStyle(el).animationName), 'chat-dot')
  const response = page.locator('.chat-response')
  assert.equal((await response.innerText()).trim(), '')
  for (const stage of ['received', 'awake', 'working', 'replied']) {
    const states = {
      received: { received_at: 'now' }, awake: { awake_at: 'now' },
      working: { working_events: [{ text: 'Reading your likes' }] },
      replied: { reply: 'Try this article', replied_at: 'now',
                 cards: [{ id: null, title: "DNS doesn't propagate", url: 'https://example.org/unrelated-slug',
                           source_domain: 'example.org', author: 'Julia Evans', site_name: 'Julia Evans’ blog',
                           image_url: 'https://example.org/dns.png', excerpt: 'How DNS records change.' }] },
    }
    chat = { ...chat, ...states[stage], stage }
    await page.waitForResponse(r => r.url().endsWith('/chat/messages') && r.request().method() === 'GET')
    if (stage !== 'replied') {
      assert.ok(await dots.isVisible())
      assert.equal((await response.innerText()).trim(), '')
    }
  }
  const preview = page.getByRole('link', { name: /DNS doesn't propagate/ })
  await preview.waitFor()
  assert.equal(await dots.count(), 0)
  assert.doesNotMatch(await response.innerText(), /Replied|Working|Reading your likes/)
  assert.equal(await preview.getAttribute('href'), 'https://example.org/unrelated-slug')
  assert.equal(await preview.locator('strong').textContent(), "DNS doesn't propagate")
  assert.match(await preview.textContent(), /Julia Evans’ blog · Julia Evans/)
  assert.match(await preview.textContent(), /How DNS records change/)
  await page.waitForTimeout(120)
  assert.equal(markedVisible, true)
  chat = { ...chat, stage: 'error', reply: null, cards: [], error: 'The agent did not reply in time' }
  await page.getByRole('button', { name: 'Retry', exact: true }).waitFor()
  assert.match(await response.innerText(), /did not reply in time/)
  assert.equal(await dots.count(), 0)
  assert.equal(await page.locator('.chat-stage, .chat-progress').count(), 0)
  await page.locator('.chat-retry').click()
  await dots.waitFor()
  assert.equal(sends.at(-1).retry_message_id, 'test-turn')
  assert.notEqual(sends.at(-1).request_id, sends[0].request_id)
  assert.deepEqual(errors, [])
  console.log('WebKit passed: left/right swipes and incoming direction, add toggle, both removal controls, search scopes and modes, typing dots, inline retry, cards and visibility acknowledgement')
} finally {
  await browser?.close()
  host.close()
}
