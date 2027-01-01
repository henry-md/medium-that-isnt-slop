// Run with node scripts/gen-fallbacks.mjs. Keep the subject inside the central
// 400px square so a thumbnail and a full-width cover tell the same story.
import { mkdirSync, writeFileSync } from 'node:fs'
import { fallbackCount } from '../src/artwork.js'

const output = new URL('../src/fallbacks/', import.meta.url)
mkdirSync(output, { recursive: true })

// Sky, horizon, light, distant ridge, middle distance, foreground
const palettes = [
  '93c2bc f8e9ba ff7847 78aaa0 307975 103f43',
  'ffad86 fce2b7 fff3c6 d77156 934051 402844',
  '334474 c6879b ffe4a1 8b7098 4c497b 1b274b',
  '85b8dd ffe1b1 fff5ce 649cb1 27648a 17395a',
  'd9c9ac ffe9bd ea5b38 b3b266 608063 21483f',
  'dc9995 ffd6b1 fffacd a6767f 70506a 382e4e',
  '166478 75baa8 fce7aa 448c91 1f586b 102f47',
  'efbe66 fceac2 fff9d9 db8240 9a4939 4a2f39',
  'ada3c9 ffd4ad fd6d4d 8684aa 485181 262e54',
  '86b7ab ffdfae fff7d2 7d9984 386761 183c41',
]

function print(index) {
  const edition = Math.floor(index / 8)
  const scene = index % 8
  const palette = (scene * 3 + edition * 2) % palettes.length
  const [sky, horizon, sun, far, mid, ink] = palettes[palette]
    .split(' ').map(c => '#' + c)
  const art = []
  const add = shape => art.push(shape)
  const path = (color, d) => add(`<path fill="${color}" d="${d}"/>`)
  const disc = (x, y, r) => {
    if (palette !== 2) {
      add(`<circle fill="${sun}" cx="${x}" cy="${y}" r="${r}"/>`)
      return
    }
    for (let n = 1; n < 34; n++) {
      const sx = (n * 137) % 800
      if (Math.abs(sx - x) > 65)
        add(`<circle fill="${sun}" cx="${sx}" cy="${12 + n * n % 133}" r="${1 + n % 3}"/>`)
    }
    add(`<path fill="${sun}" transform="translate(${x} ${Math.min(y, 104)})" d="M-19 -52A56 56 0 1 0 52 19A54 54 0 0 1 -19 -52"/>`)
  }
  const ridge = (color, d) => path(color, `M0 ${d}V400H0Z`)
  const birds = (x, y) => {
    for (let i = 0; i < 3; i++)
      path(ink, `M${x + i * 38} ${y + [15, 0, 24][i]}q11 -3 17 5q5 -9 18 -10q-11 4 -17 17q-6 -10 -18 -12`)
  }
  const pine = (x, y, h) => {
    add(`<path fill="${ink}" transform="translate(${x} ${y}) scale(${h / 100})" d="M0 -100L-12 -60L-7 -63L-18 -32L-11 -35L-22 -9L-2 -13V0H2V-13L22 -9L11 -35L18 -32L7 -63L12 -60Z"/>`)
  }
  const shift = 14 * (edition - 2)
  switch (scene) {
    case 0: // Alpine lake
      disc(447 + shift, 123, 72)
      ridge(far, '203L188 120L315 231L520 166L800 260')
      ridge(mid, '250L306 102L510 263L800 180')
      path(horizon, 'M231 138L306 102L370 153L311 132L301 147L280 126Z')
      ridge(far, '263H800')
      path(horizon, 'M321 283H554L404 288L507 301L240 306L422 300Z')
      ridge(ink, '201Q170 238 360 400Q630 309 800 293')
      pine(240, 351, 165 + shift)
      pine(279, 372, 122)
      break
    case 1: // Dunes
      disc(320 + shift, 151, 99)
      birds(452, 80)
      ridge(far, '194C253 110 307 360 800 124')
      ridge(mid, '293Q235 312 463 185Q550 143 800 290')
      path(horizon, 'M463 185Q350 271 458 400H155Q383 316 463 185')
      ridge(ink, '265Q390 458 800 240')
      break
    case 2: // Strait
      disc(457, 145 + shift, 81)
      ridge(far, '210L230 153L427 239L800 150')
      ridge(mid, '232H800')
      path(sun, 'M384 239H538L447 248L505 259L392 270L477 280L433 286L320 337L418 282L381 279L461 260L398 256L442 247Z')
      ridge(ink, '105L231 136L315 262L414 326L232 368L800 342')
      path(ink, 'M800 190L611 213L529 293L800 307Z')
      birds(275, 91)
      break
    case 3: // Cypress grove
      disc(390 + shift, 131, 61)
      ridge(far, '208Q276 121 800 260')
      ridge(mid, '325Q499 127 800 201')
      for (const [x, h] of [[254, 137], [286, 199], [326, 115], [558, 155], [583, 124]]) {
        path(ink, `M${x} 325v-50c-38 10 -7 -${h} 0 -${h}s38 ${h + 10} 5 ${h}v50Z`)
      }
      ridge(ink, '247Q355 375 800 202')
      path(horizon, 'M407 400Q610 348 443 302Q628 341 523 400')
      break
    case 4: // Headland
      disc(371 + shift, 158, 105)
      ridge(far, '260L800 225')
      ridge(mid, '265Q300 242 800 260')
      path(horizon, 'M0 280L460 274L101 288L337 299L0 303')
      path(ink, 'M468 240L479 108H503L515 240Z M470 114L491 96L513 114Z')
      path(sun, 'M482 119H500V134H482Z')
      ridge(ink, '382L309 339L430 219L589 196L800 75')
      birds(232, 86)
      break
    case 5: // River valley
      disc(320 + shift, 108, 62)
      ridge(far, '205Q200 83 414 233Q582 114 800 120')
      ridge(mid, '150Q248 270 408 240Q647 192 800 262')
      path(horizon, 'M407 240C669 265 207 301 571 400H244C213 311 632 279 407 240')
      ridge(ink, '254Q177 265 316 400H534Q492 303 800 238')
      pine(535, 351, 198 + shift)
      pine(579, 325, 123)
      birds(418, 108)
      break
    case 6: // Sail
      disc(469, 121, 74 + shift)
      ridge(far, '152L260 217L495 241L800 138')
      ridge(mid, '225H800')
      path(horizon, 'M0 269L326 274L36 279ZM437 249L800 242V250ZM318 316L590 310L418 321Z')
      path(ink, 'M289 271H450L420 293H321ZM378 260V99L294 260Z')
      path(sun, 'M386 260V139L449 260Z')
      ridge(ink, '359Q210 312 440 359T800 324')
      break
    case 7: // Foothills
      disc(414 + shift, 135, 87)
      ridge(far, '240L215 139L397 215L538 131L800 244')
      ridge(mid, '289L340 178L604 281L800 221')
      for (let n = 0; n < 19; n++) {
        const x = 18 + n * 44
        pine(x, 365 - Math.round((x - 400) ** 2 / 1250), 62 + (n * 53 + edition * 25) % 126)
      }
      ridge(ink, '205Q410 472 800 205')
  }
  return `<svg xmlns="http://www.w3.org/2000/svg" width="800" height="400" viewBox="0 0 800 400">
<linearGradient id="sky" x2="0" y2="1"><stop stop-color="${sky}"/><stop offset=".7" stop-color="${horizon}"/></linearGradient>
<rect width="800" height="400" fill="url(#sky)"/>
<g${edition % 2 ? ' transform="translate(800) scale(-1 1)"' : ''}>
${art.join('\n')}
</g>
</svg>\n`
}

for (let i = 0; i < fallbackCount; i++) writeFileSync(new URL(i + '.svg', output), print(i))
