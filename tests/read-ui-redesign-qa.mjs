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
  assert.equal(await page.locator('#read-tags [data-tag]').count(), 10)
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
  async function state(n, text) {
    assert.deepEqual(await pills.evaluateAll(els => els.map(el => el.dataset.tag)), expected.slice(0, n))
    assert.deepEqual((await pills.locator('span').allTextContents()).map(Number), counts.slice(0, n))
    assert.equal(await more.innerText(), text)
    assert.equal(await more.getAttribute('aria-expanded'), String(n === 14))
    assert.ok(await more.isVisible())
  }
  await state(10, 'See more')
  await more.click()
  await state(14, 'See less')
  await shot(page, '02-read-tags-expanded')
  await more.click()
  await state(10, 'See more')
  await withFixture(8, 20, async (small, { origin }) => {
    await small.goto(origin)
    await listReady(small, 20)
    assert.equal(await small.locator('#read-tags button').count(), 8)
    assert.equal(await small.locator('.more-tags').count(), 0)
  })
}

async function checkImages(page, articles) {
  for (const item of articles.slice(5, 8)) {
    const button = row(page, item.id)
    await button.locator('img').waitFor({ state: 'detached' })
    const widths = await button.evaluate(el => [el.clientWidth, el.querySelector('.summary-text').clientWidth])
    assert.ok(widths[0] > 300 && widths[0] === widths[1], `Empty image slot on ${item.title}`)
  }
  assert.equal(await row(page, articles[6].id).locator('.snippet').innerText(), articles[6].excerpt)
  const img = row(page, articles[8].id).locator('img')
  await page.waitForFunction(() => document.querySelector('.title-row img')?.naturalWidth > 0)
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
    assert.equal(info.clamp, '2')
    assert.ok(Math.abs(info.lines - 2) < 0.05, `${selector} did not clamp at two lines`)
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
    assert.equal(await page.locator('#read-tags [data-tag]').count(), 10)
    assert.equal(await pill(page, 'film').getAttribute('aria-pressed'), 'true')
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

async function preview(page, { origin, articles }, design) {
  // Fixture IDs 19 and 11 hash to the same slot. Removing the middle
  // row must shift the broken photo's fallback and its matching hero.
  const first = articles.find(a => a.id === 19)
  const broken = articles.find(a => a.id === 11)
  first.image_url = '/page/favicon.png'
  broken.image_url = '/illustrations/missing.svg'
  articles.splice(0, articles.length, first, articles[0], broken)
  await page.goto(origin + '?design=' + design)
  await listReady(page, 3)
  const loaded = selector => page.waitForFunction(s => document.querySelector(s)?.naturalWidth > 0, selector)
  await loaded('[data-id="11"] img')
  const src = id => row(page, id).locator('img').getAttribute('src')
  assert.equal(await src(20), '/illustrations/lake.svg')
  assert.equal(await src(19), 'fallbacks/17.svg')
  assert.equal(await src(11), await src(19))
  await page.locator('[data-remove="20"]').click()
  await listReady(page, 2)
  assert.equal(await src(11), 'fallbacks/18.svg')
  await row(page, 11).click()
  await loaded('.hero img')
  assert.equal(await page.locator('.hero img').getAttribute('src'), await src(11))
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
  await check('Filtered cursor paging', () => withFixture(14, 220, paging))
  for (const design of ['A', 'B', 'C'])
    await check('Preview ' + design, () => withFixture(14, 20, (page, mock) => preview(page, mock, design)))
  await check('No page errors or off-origin requests', () => assert.deepEqual(errors, []))
} catch (error) {
  console.error('FAIL WebKit harness', error.message.split('\n')[0])
  for (const label of ['H1', 'H2', 'H3', 'H4', 'H5', 'H6', 'Space'])
    if (!results.has(label)) console.error('FAIL', label, '(blocked by harness)')
  process.exitCode = 1
} finally {
  await browser?.close()
}
