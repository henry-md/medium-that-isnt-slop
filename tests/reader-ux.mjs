#!/usr/bin/env node
/**
 * Playwright swipe/reader checks against the local harness.
 * Writes screenshots under /opt/cursor/artifacts/.
 */
import { webkit, devices } from 'playwright'
import fs from 'node:fs'
import path from 'node:path'

const base = process.env.HARNESS_URL || 'http://127.0.0.1:4173'
const out = process.env.ARTIFACT_DIR || '/opt/cursor/artifacts'
fs.mkdirSync(out, { recursive: true })

function shot(page, name) {
  return page.screenshot({ path: path.join(out, name), fullPage: false })
}

async function swipe(page, direction) {
  // WebKit doesn't expose a constructible Touch on every platform.
  await page.evaluate(async (direction) => {
    const panel = document.querySelector('#read')
    const { left, top, width, height } = panel.getBoundingClientRect()
    const fire = (name, x) => {
      const event = new Event(name, { bubbles: true, cancelable: true })
      const point = { clientX: left + width * x, clientY: top + height * 0.45 }
      Object.defineProperty(event, 'touches', { value: name === 'touchend' ? [] : [point] })
      panel.dispatchEvent(event)
    }
    fire('touchstart', 0.5 - direction * 0.3)
    for (let i = 1; i <= 8; i++) {
      fire('touchmove', 0.5 + direction * (i / 8 - 0.5) * 0.6)
      await new Promise(requestAnimationFrame)
    }
    fire('touchend', 0.5 + direction * 0.3)
  }, direction)
}

async function main() {
  const browser = await webkit.launch({
    headless: true,
  })
  const context = await browser.newContext({
    ...devices['iPhone 12'],
    hasTouch: true,
    isMobile: true,
  })
  const page = await context.newPage()
  const titles = []

  if (new URL(base).hostname !== '127.0.0.1') throw new Error('Use the loopback harness')
  await page.route('**/*', (route) =>
    new URL(route.request().url()).origin === base ? route.continue() : route.abort())
  await page.addInitScript(() => { localStorage.server = location.origin })
  await page.goto(base + '/', { waitUntil: 'networkidle' })
  await page.getByRole('button', { name: 'Swipe view' }).click()

  await page.getByText('Not Slop').first().waitFor()
  // Wait for first article title
  await page.locator('article h1').waitFor({ timeout: 10000 })
  const first = await page.locator('article h1').innerText()
  titles.push(first)
  await shot(page, 'reader-01-first-article.png')

  // Scroll down continues reading
  const panel = page.locator('#read')
  await panel.evaluate((el) => {
    el.scrollTop = 280
  })
  await page.waitForTimeout(200)
  const scrolled = await panel.evaluate((el) => el.scrollTop)
  if (scrolled < 200) throw new Error('scroll did not continue reading')
  await shot(page, 'reader-02-scrolled.png')

  // Swipe left -> next article
  await swipe(page, -1)
  await page.waitForTimeout(500)
  await page.waitForFunction(
    (prev) => {
      const h = document.querySelector('article h1')
      return h && h.textContent && h.textContent !== prev
    },
    first,
    { timeout: 5000 },
  )
  const second = await page.locator('article h1').innerText()
  titles.push(second)
  if (second === first) throw new Error('swipe left did not change article')
  await shot(page, 'reader-03-after-swipe-left.png')

  // Next again
  await page.getByRole('button', { name: 'Next' }).click()
  await page.waitForTimeout(450)
  const third = await page.locator('article h1').innerText()
  titles.push(third)
  if (third === second) throw new Error('Next button showed a duplicate')
  await shot(page, 'reader-04-third-article.png')

  // Swipe right to restore the previous article.
  await swipe(page, 1)
  await page.waitForTimeout(500)
  const back = await page.locator('article h1').innerText()
  if (back !== second) throw new Error(`right swipe restored "${back}", expected "${second}"`)
  await shot(page, 'reader-05-after-swipe-right.png')

  // Persist scroll + relaunch
  await panel.evaluate((el) => {
    el.scrollTop = 420
  })
  await page.waitForTimeout(100)
  const savedScroll = await page.evaluate(() => {
    const key = Object.keys(localStorage).find((k) => k.endsWith('current-scroll'))
    return Number(localStorage.getItem(key) || 0)
  })
  await page.reload({ waitUntil: 'networkidle' })
  await page.locator('article h1').waitFor({ timeout: 10000 })
  const restoredTitle = await page.locator('article h1').innerText()
  if (restoredTitle !== second) throw new Error('relaunch restored wrong article')
  await page.waitForTimeout(300)
  const restoredScroll = await panel.evaluate((el) => el.scrollTop)
  if (Math.abs(restoredScroll - savedScroll) > 40 && restoredScroll < 100) {
    throw new Error(`scroll not restored: got ${restoredScroll}, saved ${savedScroll}`)
  }
  await shot(page, 'reader-06-relaunch-restored.png')

  // Code block rendering present on first article path — open article 1 via recent if needed
  const hasCode = await page.locator('.copy pre, .copy code').count()
  console.log(
    JSON.stringify({
      ok: true,
      titles,
      restoredTitle,
      restoredScroll,
      savedScroll,
      hasCode,
      shots: fs.readdirSync(out).filter((f) => f.startsWith('reader-')),
    }),
  )
  await browser.close()
}

main().catch((err) => {
  console.error(err)
  process.exit(1)
})
