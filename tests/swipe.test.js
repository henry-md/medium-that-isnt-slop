import test from 'node:test'
import assert from 'node:assert/strict'
import {
  classifyAxis,
  shouldAdvance,
  prefetchAfterOpen,
  resolveForwardPick,
  transitionDirection,
} from '../src/swipe.js'

test('vertical scroll wins over a weak diagonal so reading is not interrupted', () => {
  assert.equal(classifyAxis(8, 20, false), 'y')
  assert.equal(classifyAxis(40, 10, false), 'x')
  assert.equal(classifyAxis(5, 5, false), null)
  assert.equal(classifyAxis(3, 40, true), 'x')
})

test('left swipe advances; right swipe only restores when history exists', () => {
  assert.equal(shouldAdvance(-90, 200, false), true)
  assert.equal(shouldAdvance(90, 200, false), false)
  assert.equal(shouldAdvance(90, 200, true), true)
  assert.equal(shouldAdvance(-40, 40, false), true) // fast flick
  assert.equal(shouldAdvance(-40, 400, false), false)
  assert.equal(shouldAdvance(20, 10, false), false)
})

test('opening a different story drops a stale prefetch; opening the next pick consumes it', () => {
  assert.deepEqual(prefetchAfterOpen(7, { id: 7, reason: 'Picked by Grok: math' }), {
    prefetch: null,
    queued: null,
    consumed: true,
  })
  assert.deepEqual(prefetchAfterOpen(9, { id: 7, reason: 'Similar to things you liked' }), {
    prefetch: null,
    queued: null,
    consumed: false,
  })
  assert.deepEqual(prefetchAfterOpen(3, null), {
    prefetch: null,
    queued: null,
    consumed: false,
  })
})

test('forward pick never reuses the article already on screen', () => {
  assert.deepEqual(resolveForwardPick(1, { id: 1 }, { id: 2 }), { id: 2 })
  assert.deepEqual(resolveForwardPick(1, { id: 3 }, { id: 4 }), { id: 3 })
  assert.equal(resolveForwardPick(1, { id: 1 }, { id: 1 }), null)
  assert.equal(resolveForwardPick(1, null, null), null)
})

test('transition direction matches Medium-style stack motion', () => {
  assert.equal(transitionDirection(false), -1)
  assert.equal(transitionDirection(true), 1)
})
