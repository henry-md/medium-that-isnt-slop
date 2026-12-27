import test from 'node:test'
import assert from 'node:assert/strict'
import { readingClock } from '../src/view-clock.js'

for (const [ms, scroll, expected] of [
  [29000, true, false], [30000, true, false], [31000, false, false], [31000, true, true],
]) {
  test(ms + ' ms, scroll ' + scroll + ', viewed ' + expected, () => {
    let now = 0
    const clock = readingClock(() => now)
    clock.activate(true)
    if (scroll) clock.scroll()
    now = ms
    assert.equal(clock.claim(), expected)
    assert.equal(clock.claim(), false)
  })
}

test('background time and background scroll do not qualify', () => {
  let now = 0
  const clock = readingClock(() => now)
  clock.activate(true)
  now = 21000
  clock.activate(false)
  clock.scroll()
  now = 421000
  clock.activate(true)
  assert.equal(clock.claim(), false)
  now += 8000
  clock.scroll()
  assert.equal(clock.claim(), false)
  now += 2000
  assert.equal(clock.claim(), true)
})
