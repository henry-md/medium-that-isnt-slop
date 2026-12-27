#!/usr/bin/env node
/**
 * Playwright swipe/reader checks against the local harness.
 * Writes screenshots under /opt/cursor/artifacts/.
 */
import { chromium, devices } from 'playwright'
import fs from 'node:fs'
import path from 'node:path'

const base = process.env.HARNESS_URL || 'http://127.0.0.1:4173'
const out = process.env.ARTIFACT_DIR || '/opt/cursor/artifacts'
fs.mkdirSync(out, { recursive: true })

function shot(page, name) {
  return page.screenshot({ path: path.join(out, name), fullPage: false })
}

async function swipeRight(page, panel) {
  const box = await panel.boundingBox()
  const y = box.y + box.height * 0.45
  const x0 = box.x + box.width * 0.22
  const x1 = box.x + box.width * 0.82
  await page.touchscreen.tap(x0, y) // warm
  await page.mouse.move(x0, y)
  // Playwright touchscreen has no drag; use CDP touch events via dispatch
  await page.evaluate(
    async ({ x0, x1, y }) => {
      const target = document.querySelector('#read')
      const fire = (type, x, props = {}) => {
        const e = new TouchEvent(type, {
          bubbles: true,
          cancelable: true,
          touches: type === 'touchend' ? [] : [new Touch({ identifier: 1, target, clientX: x, clientY: y })],
          changedTouches: [new Touch({ identifier: 1, target, clientX: x, clientY: y })],
          ...props,
        })
        target.dispatchEvent(e)
      }
      fire('touchstart', x0)
      for (let i = 1; i <= 8; i++) {
        fire('touchmove', x0 + ((x1 - x0) * i) / 8)
        await new Promise((r) => requestAnimationFrame(r))
      }
      fire('touchend', x1)
    },
    { x0, x1, y },
  )
}

async function main() {
  const browser = await chromium.launch({
    headless: true,
    args: ['--no-sandbox'],
  })
  const context = await browser.newContext({
    ...devices['iPhone 12'],
    hasTouch: true,
    isMobile: true,
  })
  const page = await context.newPage()
  const titles = []

  await page.goto(base + '/', { waitUntil: 'networkidle' })
  // Clear any prior harness state and force this origin.
  await page.evaluate((origin) => {
    localStorage.clear()
    localStorage.server = origin
  }, base)
  await page.reload({ waitUntil: 'networkidle' })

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

  // Swipe right -> next article
  await swipeRight(page, panel)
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
  if (second === first) throw new Error('swipe right did not change article')
  await shot(page, 'reader-03-after-swipe-right.png')

  // Next again
  await page.getByRole('button', { name: 'Next' }).click()
  await page.waitForTimeout(450)
  const third = await page.locator('article h1').innerText()
  titles.push(third)
  if (third === second) throw new Error('Next button showed a duplicate')
  await shot(page, 'reader-04-third-article.png')

  // Left swipe / back via stack: use Next history by clicking then... stack from prior advances.
  // Swipe left to restore previous
  await page.evaluate(async () => {
    const target = document.querySelector('#read')
    const box = target.getBoundingClientRect()
    const y = box.top + box.height * 0.45
    const x0 = box.left + box.width * 0.78
    const x1 = box.left + box.width * 0.18
    const fire = (type, x) => {
      target.dispatchEvent(
        new TouchEvent(type, {
          bubbles: true,
          cancelable: true,
          touches: type === 'touchend' ? [] : [new Touch({ identifier: 1, target, clientX: x, clientY: y })],
          changedTouches: [new Touch({ identifier: 1, target, clientX: x, clientY: y })],
        }),
      )
    }
    fire('touchstart', x0)
    for (let i = 1; i <= 8; i++) {
      fire('touchmove', x0 + ((x1 - x0) * i) / 8)
      await new Promise((r) => requestAnimationFrame(r))
    }
    fire('touchend', x1)
  })
  await page.waitForTimeout(500)
  const back = await page.locator('article h1').innerText()
  if (back !== second) throw new Error(`left swipe restored "${back}", expected "${second}"`)
  await shot(page, 'reader-05-after-swipe-left.png')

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
