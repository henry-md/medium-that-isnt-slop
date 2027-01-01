import test from 'node:test'
import assert from 'node:assert/strict'
import { readdirSync } from 'node:fs'
import { fallbackCount, fallbackFor, orderedCovers, extractedImage, recoverImage } from '../src/artwork.js'

test('an ID has the same cover across renders and string/number conversions', () => {
  assert.equal(fallbackFor(93), 'fallbacks/16.svg')
  assert.equal(fallbackFor('93'), fallbackFor(93))
  assert.equal(fallbackFor(93, fallbackFor(92)), fallbackFor(93))
})

test('ordered assignments stay distinct across page boundaries and repeated collisions', () => {
  assert.equal(fallbackFor(11), fallbackFor(19))
  const assign = (ids, previous) => ids.map(id => (previous = fallbackFor(id, previous)))
  const first = assign([1, 11])
  const second = assign([19, 11, 19], first.at(-1))
  assert.deepEqual([...first, ...second], assign([1, 11, 19, 11, 19]))
  assert.equal(second[0], 'fallbacks/18.svg')
  const sequence = assign(Array.from({ length: 10000 }, (_, i) => i))
  assert.ok(sequence.every((path, i) => path !== sequence[i - 1]))
  assert.equal(new Set(sequence).size, fallbackCount)
  const files = readdirSync(new URL('../src/fallbacks/', import.meta.url))
  assert.deepEqual(new Set(sequence), new Set(files.map(file => 'fallbacks/' + file)))
})

test('direct swipes share ordered pages and resolve collisions without rendering rows', async () => {
  const calls = []
  const cover = orderedCovers(async cursor => {
    calls.push(cursor)
    return cursor === undefined
      ? { items: [{ id: 19 }], next_cursor: 19 }
      : { items: [{ id: 11 }, { id: 7 }], next_cursor: null }
  })
  assert.deepEqual(await Promise.all([cover(11), cover(19)]), ['fallbacks/18.svg', 'fallbacks/17.svg'])
  assert.equal(await cover(11), 'fallbacks/18.svg')
  assert.equal(await cover(5), fallbackFor(5))
  assert.deepEqual(calls, [undefined, 19])
  const filtered = orderedCovers(async () => ({ items: [{ id: 11 }], next_cursor: null }))
  assert.equal(await filtered(11), 'fallbacks/17.svg')
})

test('real image URLs survive trimming, query strings and incidental icon text', () => {
  for (const url of ['https://site.org/icons/cover.jpg?icon=32', '/icon-design.jpg', '/silicon.png', '/cover.svg'])
    assert.equal(extractedImage(' ' + url + ' '), url)
})

test('absent images and site icons use the reserved cover', () => {
  for (const value of [null, undefined, '', '   ', 'https://qntm.org/page/favicon.png',
    '/FAVICON.ico?v=4', '/apple-touch-icon-180x180.png#home', '/favicon-32x32.webp',
    '/icon.svg', '/icon-192x192.png', '/android-chrome-512x512.png', '/site-icon.png'])
    assert.equal(extractedImage(value), null)
})

test('a failed real image swaps once to its reserved cover without an error loop', () => {
  const img = {
    dataset: { fallback: fallbackFor(19, fallbackFor(11)) },
    src: 'https://example.org/missing.jpg',
    getAttribute(name) { return this[name] },
    remove() { this.removed = true },
  }
  recoverImage(img)
  assert.equal(img.src, 'fallbacks/18.svg')
  assert.ok(!img.removed)
  recoverImage(img)
  assert.ok(img.removed)
})
