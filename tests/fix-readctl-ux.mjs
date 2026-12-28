import assert from 'node:assert/strict'
import { pathToFileURL } from 'node:url'

const { webkit, devices } = await import(process.env.PLAYWRIGHT_MODULE ?
  pathToFileURL(process.env.PLAYWRIGHT_MODULE).href : 'playwright')

// qa2-01: Exercise the Read form and the banner's Retry action without a live API.
const browser = await webkit.launch({ headless: true })
try {
  const page = await browser.newPage({ ...devices['iPhone 13'] })
  page.setDefaultTimeout(5000)
  const origin = 'http://127.0.0.1'
  await page.addInitScript(() => { localStorage.server = location.origin })
  const pending = Promise.withResolvers()
  const submitted = []
  let statsRequests = 0
  await page.route('**/*', async (route) => {
    const request = route.request()
    const { origin: requestOrigin, pathname } = new URL(request.url())
    if (requestOrigin !== origin) return route.abort()
    switch (pathname) {
      case '/api/auth/register': return route.fulfill({ json: { device_token: 'mock' } })
      case '/api/me': return route.fulfill({ json: { is_admin: true } })
      case '/api/collection': return route.fulfill({ json: { article_count: 0 } })
      case '/api/tags': return route.fulfill({ json: [] })
      case '/api/next': return route.fulfill({ json: null })
      case '/api/admin/stats':
        if (++statsRequests === 2) return route.fulfill({ status: 503, json: { detail: 'Stats unavailable' } })
        return route.fulfill({ json: { article_count: statsRequests === 1 ? 0 : 1, target_count: 0 } })
      case '/api/articles':
        if (request.method() === 'GET') return route.fulfill({ json: { items: [], next_cursor: null } })
        submitted.push(request.postDataJSON())
        if (submitted.length === 1) return route.fulfill(await pending.promise)
        if (submitted.length === 2) return route.abort()
        return route.fulfill({ json: { added_to_collection: true, title: 'New story' } })
      default:
        return route.fulfill({ path: 'src' + (pathname === '/' ? '/index.html' : pathname) })
    }
  })

  await page.goto(origin)
  await page.getByRole('button', { name: 'Add article controls' }).click()
  const input = page.getByLabel('Article URL')
  const add = page.getByRole('button', { name: 'Add article', exact: true })
  const output = page.locator('#import output')
  const banner = page.getByRole('alert')
  const url = 'https://example.invalid/nothing-here'
  await input.fill(url)
  await add.click()
  assert.equal(await output.textContent(), 'Adding…')
  assert.ok(await add.isDisabled())

  const detail = 'Could not resolve article host'
  pending.resolve({ status: 422, json: { detail } })
  await banner.getByText(detail).waitFor()
  assert.equal(await output.textContent(), detail)
  assert.ok(await add.isEnabled())
  assert.equal(await input.inputValue(), url)

  await banner.getByRole('button', { name: 'Retry' }).click()
  await banner.getByText(/Check your connection/).waitFor()
  assert.match(await output.textContent(), /Check your connection/)
  assert.ok(await add.isEnabled())
  assert.equal(await input.inputValue(), url)

  // Retrying a stats refresh should preserve the successful add.
  const validUrl = 'https://example.org/story'
  await input.fill(validUrl)
  await add.click()
  await banner.getByText('Stats unavailable').waitFor()
  assert.equal(await output.textContent(), 'Added New story')
  assert.equal(await input.inputValue(), '')
  assert.ok(await add.isEnabled())
  await banner.getByRole('button', { name: 'Retry' }).click()
  const total = page.getByRole('heading', { name: 'Total articles: 1', includeHidden: true })
  await total.waitFor({ state: 'attached' })
  assert.deepEqual(submitted, [{ url }, { url }, { url: validUrl }])
  assert.equal(await output.textContent(), 'Added New story')
  console.log('qa2-01 passed in WebKit')
} finally {
  await browser.close()
}
