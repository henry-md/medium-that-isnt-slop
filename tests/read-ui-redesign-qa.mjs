// Run from the project root with node tests/read-ui-redesign-qa.mjs.
import assert from 'node:assert/strict'
import { copyFile, mkdir, readFile } from 'node:fs/promises'
import { homedir } from 'node:os'
import { join } from 'node:path'
import { devices, webkit } from 'playwright'
import { fixture } from './read-fixtures.mjs'

const out = process.env.ARTIFACT_DIR || join(homedir(), '.gbtmp/nsr-ui-redesign/screenshots')
const options = {
  ...devices['iPhone 12'], viewport: { width: 390, height: 844 }, deviceScaleFactor: 2,
  isMobile: true, hasTouch: true, colorScheme: 'light', reducedMotion: 'reduce',
  serviceWorkers: 'block',
}
const results = new Set()
const errors = []
let browser
async function check(name, test) {
  results.add(name)
  try {
    await test()
    console.log('PASS', name)
  } catch (e) {
    console.error('FAIL', name, e.message)
    process.exitCode = 1
  }
}

async function withFixture(tagCount, size, test) {
  const mock = await fixture(tagCount, size)
  let page
  try {
    page = await browser.newPage(options)
    page.setDefaultTimeout(6000)
    page.on('pageerror', error => errors.push(error.message))
    await page.route('**/*', route => {
      if (new URL(route.request().url()).origin === mock.origin) return route.continue()
      errors.push('Unexpected non-fixture request')
      return route.abort()
    })
    await test(page, mock)
    if (await page.locator('#error').isVisible()) errors.push('App error banner visible')
  } finally {
    await page?.close()
    mock.server.closeAllConnections()
    await new Promise(resolve => mock.server.close(resolve))
  }
}

const mode = (page, name) => page.locator(`#read-mode [data-mode="${name}"]`)
const pill = (page, slug) => page.locator(`#read-tags [data-tag="${slug}"]`)
const row = (page, id) => page.locator(`.title-row [data-id="${id}"]`)
const rowIds = page => page.locator('.title-row [data-id]').evaluateAll(els => els.map(el => +el.dataset.id))
async function checkCount(page, count) {
  const label = count === 1 ? '1 article' : count + ' articles'
  assert.equal(await page.locator('#article-count').innerText(), label)
}
async function listReady(page, count) {
  await page.locator('#library-list').waitFor()
  await page.waitForFunction(n => document.querySelectorAll('.title-row').length === n, count)
  await page.locator('#read-tags [data-tag]').first().waitFor()
}
async function shot(page, name) {
  await page.evaluate(() => document.fonts.ready.then(() => true))
  await page.waitForFunction(() => [...document.images].every(img => {
    const box = img.getBoundingClientRect()
    return !box.width || box.top >= innerHeight || box.bottom <= 0 || img.naturalWidth > 0
  }))
  const png = await page.screenshot({ path: join(out, name + '.png'), scale: 'device' })
  assert.equal(png.readUInt32BE(16), 780)
  assert.equal(png.readUInt32BE(20), 1688)
}

async function checkMode(page, selected) {
  const buttons = page.locator('#read-mode button')
  assert.equal(await buttons.count(), 2)
  const colors = []
  for (const [value, label] of [['list', 'Title list'], ['swipe', 'Swipe view']]) {
    const button = mode(page, value)
    assert.ok(await button.isVisible() && await button.locator('svg').isVisible())
    assert.equal((await button.innerText()).trim(), '')
    assert.equal(await button.getAttribute('aria-label'), label)
    assert.equal(await button.getAttribute('aria-pressed'), String(value === selected))
    colors.push(await button.evaluate(el => getComputedStyle(el).backgroundColor))
  }
  assert.notEqual(colors[0], colors[1])
}

async function metrics(page) {
  const m = await page.evaluate(() => {
    const rows = [...document.querySelectorAll('.title-row')].map(el => el.getBoundingClientRect())
    const tabTop = document.querySelector('nav').getBoundingClientRect().top
    const listTop = document.querySelector('#library-list').getBoundingClientRect().top
    const full = limit => rows.filter(r => r.top >= listTop && r.bottom <= limit).length
    return { firstRowY: rows[0].top, tabTop, above844: full(844), aboveTabs: full(tabTop) }
  })
  console.log('Space metrics (CSS px)', JSON.stringify(m))
  assert.equal(await page.locator('#read-tags [data-tag]').count(), 14)
  assert.ok(m.aboveTabs >= 5, 'Expected five full rows above the tab bar')
}

async function swipeMetrics(page) {
  const m = await page.evaluate(() => {
    const box = selector => document.querySelector(selector).getBoundingClientRect()
    const bar = document.querySelector('#read-tags')
    const paragraph = document.querySelector('#read .copy p')
    return {
      titleTop: box('#read h1').top,
      bodyTop: paragraph.getBoundingClientRect().top,
      lineHeight: parseFloat(getComputedStyle(paragraph).lineHeight),
      toolsTop: box('#tools').top,
      tabTop: box('nav').top,
      heroHeight: box('#read .hero').height,
      scrollTop: document.querySelector('#read').scrollTop,
      tagRows: new Set([...bar.children].map(el => el.offsetTop)).size,
      scrollable: bar.scrollWidth > bar.clientWidth && getComputedStyle(bar).overflowX === 'auto',
    }
  })
  console.log('Swipe metrics (CSS px)', JSON.stringify(m))
  assert.equal(m.scrollTop, 0)
  assert.equal(m.tagRows, 1)
  assert.ok(m.scrollable, 'Expected a horizontally scrollable tag row')
  assert.equal(await page.locator('#read-tags [data-tag]').count(), 14)
  assert.equal(await page.locator('#read-tags .more-tags').count(), 0)
  assert.ok(m.heroHeight <= 180)
  assert.ok(m.titleTop > 0 && m.titleTop < 420, 'Title is too far down the screen')
  assert.ok(m.bodyTop > m.titleTop && m.bodyTop < m.tabTop, 'Opening paragraph starts below the fold')
  assert.ok(m.bodyTop + 2 * m.lineHeight <= m.toolsTop, 'Opening two lines must clear the toolbar')
}

async function checkTags(page) {
  const pills = page.locator('#read-tags [data-tag]')
  const more = page.locator('#read-tags .more-tags')
  const expected = ['science', 'culture', 'nature', 'cities', 'art', 'travel', 'books',
    'design', 'history', 'music', 'food', 'tech', 'space', 'film']
  const counts = [13, 12, 11, 10, 9, 8, 7, 6, 5, 5, 4, 3, 2, 1]
  const bar = page.locator('#read-tags')
  async function state(expanded) {
    assert.deepEqual(await pills.evaluateAll(els => els.map(el => el.dataset.tag)), expected)
    assert.deepEqual((await pills.locator('span').allTextContents()).map(Number), counts)
    assert.equal(await more.innerText(), expanded ? 'See less' : 'See more')
    assert.equal(await more.getAttribute('aria-expanded'), String(expanded))
    const bounds = await bar.evaluate(el => {
      const button = el.lastElementChild
      const rect = button.getBoundingClientRect()
      return {
        reachable: document.elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2) === button,
        rows: new Set([...el.children].map(b => b.offsetTop)).size,
        overflow: el.scrollWidth > el.clientWidth,
        scrollable: getComputedStyle(el).overflowX === 'auto',
      }
    })
    assert.ok(bounds.reachable)
    assert.equal(bounds.rows > 1, expanded)
    assert.equal(bounds.overflow, !expanded)
    assert.equal(bounds.scrollable, !expanded)
  }
  await state(false)
  await bar.evaluate(el => { el.scrollLeft = el.scrollWidth })
  assert.ok(await bar.evaluate(el => el.scrollLeft > 0))
  await state(false)
  assert.ok(await pill(page, 'film').evaluate(el =>
    el.getBoundingClientRect().right <= el.parentNode.lastElementChild.getBoundingClientRect().left))
  await more.click()
  await state(true)
  await shot(page, '02-read-tags-expanded')
  await more.click()
  await state(false)
  await withFixture(8, 20, async (small, { origin }) => {
    await small.goto(origin)
    await listReady(small, 20)
    assert.equal(await small.locator('#read-tags [data-tag]').count(), 8)
    await small.getByRole('button', { name: 'See more' }).click()
    assert.ok(await small.getByRole('button', { name: 'See less' }).isVisible())
  })
}

async function checkImages(page, articles) {
  for (const item of articles.slice(5, 8)) {
    const image = row(page, item.id).locator('img')
    await page.waitForFunction(id => {
      const img = document.querySelector(`[data-id="${id}"] img`)
      return img?.naturalWidth && img.getAttribute('src') === img.dataset.fallback
    }, item.id)
    assert.match(await image.getAttribute('src'), /^fallbacks\/\d+\.svg$/)
  }
  assert.equal(await row(page, articles[6].id).locator('.snippet').innerText(), articles[6].excerpt)
  const img = row(page, articles[8].id).locator('img')
  await page.waitForFunction(() => document.querySelector('.title-row img')?.naturalWidth > 0)
  assert.equal(await img.getAttribute('src'), articles[8].image_url)
  assert.deepEqual(await img.evaluate(el => [el.width, el.height]), [76, 88])
  assert.deepEqual(await img.evaluate(el => [el.loading, el.decoding, getComputedStyle(el).objectFit]),
    ['lazy', 'async', 'cover'])
}

async function checkLayout(page, long) {
  assert.ok(long.title.length >= 120 && long.snippet.length > 220)
  for (const selector of ['b', '.snippet']) {
    const info = await row(page, long.id).locator(selector).evaluate(el => {
      const css = getComputedStyle(el)
      return { clamp: css.webkitLineClamp, lines: el.getBoundingClientRect().height / parseFloat(css.lineHeight) }
    })
    const lines = selector === 'b' ? 2 : 1
    assert.equal(info.clamp, String(lines))
    assert.ok(Math.abs(info.lines - lines) < 0.05, `${selector} did not clamp at ${lines} lines`)
  }
  const layout = await page.evaluate(() => {
    const collisions = []
    for (const el of document.querySelectorAll('.title-row')) {
      const parts = [...el.querySelectorAll('.summary-text, .metadata, img, [data-remove]')]
      for (const [i, part] of parts.entries()) {
        const a = part.getBoundingClientRect()
        for (const other of parts.slice(i + 1)) {
          const b = other.getBoundingClientRect()
          if (a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom)
            collisions.push([el.querySelector('b').textContent, part.outerHTML.slice(0, 36), other.outerHTML.slice(0, 36)])
        }
      }
    }
    return { width: document.scrollingElement.scrollWidth, collisions }
  })
  assert.ok(layout.width <= 390)
  assert.deepEqual(layout.collisions, [])
}

async function primary(page, { origin, articles, requests }) {
  await check('H1', async () => {
    await page.goto(origin)
    await listReady(page, 20)
    assert.ok(await page.locator('#read').isHidden())
    assert.ok(!requests.some(r => r.path === '/api/next'))
    await shot(page, '01-read-default-title-list')
    await page.evaluate(() => {
      localStorage.clear()
      for (const key of ['readViewMode', 'readViewModeV1', 'readMode', 'viewMode']) localStorage[key] = 'swipe'
    })
    await page.reload()
    await listReady(page, 20)
    assert.equal(await mode(page, 'list').getAttribute('aria-pressed'), 'true')
  })
  await check('Space', () => metrics(page))
  await check('H4', () => checkTags(page))
  await check('H6', async () => {
    await checkMode(page, 'list')
    await mode(page, 'swipe').click()
    await page.locator('#read h1').waitFor()
    await checkMode(page, 'swipe')
    await shot(page, '03-read-swipe-view')
    await check('Swipe space', () => swipeMetrics(page))
    await page.reload()
    await page.locator('#read h1').waitFor()
    await checkMode(page, 'swipe')
    await mode(page, 'list').click()
    await listReady(page, 20)
  })

  const design = pill(page, 'design')
  const filtered = articles.filter(a => a.tags.includes('design'))
  await design.click()
  await listReady(page, filtered.length)
  await check('H2', () => checkImages(page, articles))
  await check('H3', () => checkLayout(page, articles[8]))
  await shot(page, '04-read-edge-cases')
  await check('H5', async () => {
    const expected = filtered.map(a => a.id)
    assert.deepEqual(await rowIds(page), expected)
    await checkCount(page, 6)
    const before = requests.length
    await mode(page, 'swipe').click()
    await page.locator('#read h1').waitFor()
    const heading = page.locator('#read h1')
    const first = await heading.innerText()
    assert.ok(filtered.some(a => a.title === first))
    assert.equal(await design.getAttribute('aria-pressed'), 'true')
    await checkCount(page, 6)
    const chips = await page.locator('#read .chips span').allTextContents()
    assert.deepEqual(chips, filtered.find(a => a.title === first).tag_names.filter(name => name !== 'Design'))
    await page.locator('#tools [aria-label="Next"]').click()
    await page.waitForFunction(old => document.querySelector('#read h1')?.textContent !== old, first)
    const second = await heading.innerText()
    assert.ok(filtered.some(a => a.title === second))
    const picks = requests.slice(before).filter(r => r.path === '/api/next')
    assert.ok(picks.length >= 2 && picks.every(r => r.params.get('tag') === 'design'))
    await mode(page, 'list').click()
    await listReady(page, filtered.length)
    assert.deepEqual(await rowIds(page), expected)
    assert.equal(await design.getAttribute('aria-pressed'), 'true')
    await checkCount(page, 6)
    await design.click()
    await listReady(page, 20)
    await checkCount(page, 20)
    assert.deepEqual(await rowIds(page), articles.map(a => a.id))
    assert.equal(await design.getAttribute('aria-pressed'), 'false')
    await page.locator('.more-tags').click()
    await pill(page, 'film').click()
    await listReady(page, 1)
    await checkCount(page, 1)
    await page.locator('.more-tags').click()
    assert.equal(await page.locator('#read-tags [data-tag]').count(), 14)
    assert.equal(await pill(page, 'film').getAttribute('aria-pressed'), 'true')
    assert.ok(await pill(page, 'film').evaluate(el => {
      const bounds = el.getBoundingClientRect()
      return bounds.left >= 0 && bounds.right <= el.parentNode.lastElementChild.getBoundingClientRect().left
    }))
    await pill(page, 'film').click()
    await listReady(page, 20)
    await checkCount(page, 20)
  })
  await check('Row navigation and removal', async () => {
    const { id, title } = articles[0]
    await row(page, id).click()
    await page.getByRole('heading', { name: title }).waitFor()
    await page.locator('nav [data-tab="read"]').click()
    await listReady(page, 20)
    await page.locator(`[data-remove="${id}"]`).click()
    await listReady(page, 19)
    assert.equal(await row(page, id).count(), 0)
    await page.locator('nav [data-tab="recent"]').click()
    assert.ok(await page.locator('#read-tags').isHidden())
  })
}

async function covers(page, { origin, articles, requests }) {
  // Fixture IDs 19 and 11 hash to the same slot. Removing the middle
  // row must shift the broken photo's fallback and its matching hero.
  const first = articles.find(a => a.id === 19)
  const broken = articles.find(a => a.id === 11)
  const middle = articles.find(a => a.id === 15)
  middle.image_url = '/illustrations/lake.svg'
  first.image_url = '/illustrations/favicon.png'
  broken.image_url = '/illustrations/missing.svg'
  articles.splice(0, articles.length, first, middle, broken)
  await page.goto(origin)
  await listReady(page, 3)
  const loaded = selector => page.waitForFunction(s => document.querySelector(s)?.naturalWidth > 0, selector)
  await loaded('[data-id="11"] img')
  const src = id => row(page, id).locator('img').getAttribute('src')
  assert.equal(await src(15), '/illustrations/lake.svg')
  assert.equal(await src(19), 'fallbacks/17.svg')
  assert.equal(await src(11), await src(19))
  await page.locator('[data-remove="15"]').click()
  await listReady(page, 2)
  assert.equal(await src(11), 'fallbacks/18.svg')
  await row(page, 11).click()
  await loaded('.hero img')
  assert.equal(await page.locator('.hero img').getAttribute('src'), await src(11))

  // Restore the broken image without a rendered list.
  await page.evaluate(() => { localStorage.readViewModeV2 = 'swipe' })
  await page.reload()
  await loaded('.hero img[src="fallbacks/18.svg"]')
  assert.equal(await page.locator('.title-row').count(), 0)
  await mode(page, 'list').click()
  await listReady(page, 2)
  await loaded('[data-id="11"] img')
  assert.equal(await src(11), 'fallbacks/18.svg')

  // Only article 11 has Design. The unfiltered row must not override its new slot.
  await mode(page, 'swipe').click()
  await pill(page, 'design').click()
  await loaded('.hero img[src="fallbacks/17.svg"]')
  await mode(page, 'list').click()
  await listReady(page, 1)
  await loaded('[data-id="11"] img')
  assert.equal(await src(11), 'fallbacks/17.svg')
  assert.ok(!requests.some(r => r.path.includes('favicon')))
}

async function delayedFilters(page, { origin, articles }) {
  // Hold real fixture responses until the next filter has finished rendering.
  await page.addInitScript(() => {
    const send = window.fetch.bind(window)
    window.held = {}
    window.fetch = async (...args) => {
      const response = await send(...args)
      const { pathname, searchParams } = new URL(response.url)
      const tag = searchParams.get('tag')
      const hold = pathname === '/api/articles' && !tag ? 'list' :
        pathname === '/api/next' && tag === 'design' ? 'swipe' : null
      if (hold) await new Promise(resolve => { window.held[hold] = resolve })
      return response
    }
  })
  await page.goto(origin)
  await page.waitForFunction(() => window.held.list !== undefined)
  await pill(page, 'design').click()
  const expected = articles.filter(a => a.tags.includes('design')).map(a => a.id)
  await listReady(page, expected.length)
  await page.evaluate(() => window.held.list())
  await mode(page, 'swipe').click()
  await page.waitForFunction(() => window.held.swipe !== undefined)
  assert.deepEqual(await rowIds(page), expected)
  await pill(page, 'science').click()
  await page.locator('#read h1').waitFor()
  await page.evaluate(() => window.held.swipe())
  await page.waitForLoadState('networkidle')
  const heading = await page.locator('#read h1').innerText()
  assert.equal(heading, articles.find(a => a.tags.includes('science')).title)
  assert.equal(await pill(page, 'science').getAttribute('aria-pressed'), 'true')
  await mode(page, 'list').click()
  const science = articles.filter(a => a.tags.includes('science')).map(a => a.id)
  await listReady(page, science.length)
  assert.deepEqual(await rowIds(page), science)
}

async function paging(page, { origin, articles, requests }) {
  await page.goto(origin)
  await listReady(page, 100)
  await pill(page, 'science').click()
  const expected = articles.filter(a => a.tags.includes('science')).map(a => a.id)
  await listReady(page, 100)
  await checkCount(page, expected.length)
  await page.locator('#library-list').evaluate(el => { el.scrollTop = el.scrollHeight })
  await listReady(page, expected.length)
  assert.deepEqual(await rowIds(page), expected)
  const pages = requests.filter(r => r.path === '/api/articles' && r.params.get('tag') === 'science')
  assert.equal(pages.length, 2)
  assert.equal(pages[1].params.get('cursor'), String(expected[99]))
  assert.ok(pages.every(r => r.params.get('limit') === '100'))
}

await check('H7', async () => {
  const catalog = 'ios/App/App/Assets.xcassets/AppIcon.appiconset'
  const { images } = JSON.parse(await readFile(join(catalog, 'Contents.json'), 'utf8'))
  const entry = images.find(i => i.platform === 'ios' && i.idiom === 'universal' && i.size === '1024x1024')
  assert.ok(entry?.filename)
  const file = join(catalog, entry.filename)
  const bytes = await readFile(file)
  assert.equal(bytes.toString('hex', 0, 8), '89504e470d0a1a0a')
  assert.equal(bytes.toString('ascii', 12, 16), 'IHDR')
  assert.equal(bytes.readUInt32BE(16), 1024)
  assert.equal(bytes.readUInt32BE(20), 1024)
  assert.equal(bytes[25], 2, 'Must be RGB without alpha')
  await mkdir(out, { recursive: true })
  await copyFile(file, join(out, '05-app-icon-1024.png'))
})
try {
  browser = await webkit.launch({ headless: true })
  await withFixture(14, 20, primary)
  await check('Delayed list and swipe filters', () => withFixture(14, 20, delayedFilters))
  await check('Filtered cursor paging', () => withFixture(14, 220, paging))
  await check('Bookshelf and direct swipe covers', () => withFixture(14, 20, covers))
  await check('No page errors or off-origin requests', () => assert.deepEqual(errors, []))
} catch (error) {
  console.error('FAIL WebKit harness', error.message.split('\n')[0])
  for (const label of ['H1', 'H2', 'H3', 'H4', 'H5', 'H6', 'Space'])
    if (!results.has(label)) console.error('FAIL', label, '(blocked by harness)')
  process.exitCode = 1
} finally {
  await browser?.close()
}
