import test from 'node:test'
import assert from 'node:assert/strict'
import {
  SWIPE_ARM_PX,
  shouldArmSwipe,
  shouldCommitSwipe,
  touchAxis,
} from '../src/gestures.js'

test('short horizontal jitter does not arm a swipe (highlight taps stay clicks)', () => {
  assert.equal(shouldArmSwipe(18, 2, 0), false)
  assert.equal(shouldArmSwipe(SWIPE_ARM_PX, 2, 0), false)
  assert.equal(shouldArmSwipe(SWIPE_ARM_PX + 1, 2, 0), true)
})

test('vertical reading scrolls win over a slight diagonal', () => {
  assert.equal(touchAxis(8, 20), 'vertical')
  assert.equal(shouldArmSwipe(8, 20, 0), false)
})

test('once armed, further moves keep the swipe even if dx shrinks', () => {
  assert.equal(shouldArmSwipe(12, 1, 45), true)
})

test('commit requires a long drag, a flick, or a back stack for right swipes', () => {
  assert.equal(shouldCommitSwipe(-90, 400, false), true)
  assert.equal(shouldCommitSwipe(-40, 40, false), true)
  assert.equal(shouldCommitSwipe(20, 400, false), false)
  assert.equal(shouldCommitSwipe(90, 400, false), false)
  assert.equal(shouldCommitSwipe(90, 400, true), true)
})
