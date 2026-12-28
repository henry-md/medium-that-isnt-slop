// qa6-05: Check the first screen before any Playwright action can scroll the link into view.
import assert from 'node:assert/strict'
import { pathToFileURL } from 'node:url'

const { webkit, devices } = await import(process.env.PLAYWRIGHT_MODULE ?
  pathToFileURL(process.env.PLAYWRIGHT_MODULE).href : 'playwright')

const story = {
  id: 1, title: 'Why is DNS still hard to learn?', author: 'Example Author',
  url: 'https://example.org/dns', source_domain: 'example.org', reading_minutes: 10,
  tags: ['networking', 'programming'], highlights: [],
  content_html: '<p>How a resolver finds the address for a domain.</p>'.repeat(20),
}
const preview = {
  ...story, id: 2, paywalled: true, source_domain: 'medium.com', url: 'https://medium.com/example',
  title: 'What happens when you look up a domain name for the very first time?',
  image_url: 'data:image/svg+xml,' +
    encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="400" height="200"/>'),
  content_html: '<p>Public preview.</p>',
}

const browser = await webkit.launch({ headless: true })
try {
  for (const [device, item] of [['iPhone 13', story], ['iPhone SE', preview]]) {
    const page = await browser.newPage(devices[device])
    await page.addInitScript(() => { localStorage.server = location.origin })
    await page.route('**/*', (route) => {
      const { pathname } = new URL(route.request().url())
      if (pathname === '/api/auth/register') return route.fulfill({ json: { device_token: 'mock' } })
      if (pathname === '/api/me') return route.fulfill({ json: { is_admin: false } })
      if (pathname === '/api/collection') return route.fulfill({ json: { article_count: 1 } })
      if (pathname === '/api/tags') return route.fulfill({ json: [] })
      if (pathname === '/api/articles') return route.fulfill({ json: { items: [item], next_cursor: null } })
      if (pathname === '/api/next') return route.fulfill({ json: item })
      if (/^\/[\w-]+\.(html|js|css)$/.test(pathname)) return route.fulfill({ path: 'src' + pathname })
      return route.abort()
    })
    await page.goto('http://reader.test/index.html')
    await page.getByRole('button', { name: 'Swipe view' }).click()
    await page.locator('#tools').waitFor()
    if (item.image_url) {
      await page.waitForFunction(() => document.querySelector('.hero img')?.naturalWidth > 0)
    }
    const link = page.locator('article a.original')
    assert.equal(await link.getAttribute('href'), item.url)
    assert.match(await link.innerText(), item.paywalled ? /Member-only on Medium/ : /Read at example\.org/)
    const layout = await link.evaluate((a) => {
      const panel = document.querySelector('#read')
      const { top, bottom, left, right } = a.getBoundingClientRect()
      return {
        top, bottom, left, right, scroll: panel.scrollTop,
        start: panel.getBoundingClientRect().top,
        tools: document.querySelector('#tools').getBoundingClientRect().top,
        title: document.querySelector('article h1').getBoundingClientRect().top,
        hit: a.contains(document.elementFromPoint((left + right) / 2, (top + bottom) / 2)),
      }
    })
    const { top, bottom, left, right, scroll, start, tools, title, hit } = layout
    assert.equal(scroll, 0)
    assert.ok(top >= start && bottom <= tools && left >= 0 && right <= page.viewportSize().width,
      `${device}: original link outside the reader ${JSON.stringify(layout)}`)
    assert.ok(bottom <= title, `${device}: original link should precede the headline`)
    assert.ok(hit, `${device}: the centre of the original link must be tappable`)
    console.log(`${device}: original link at y=${top}..${bottom}, toolbar at y=${tools}, hit test passed`)
    await page.close()
  }
} finally {
  await browser.close()
}
