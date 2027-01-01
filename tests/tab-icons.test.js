import test from 'node:test'
import assert from 'node:assert/strict'
import { tabIcon } from '../src/tab-icons.js'

test('the tab bar has four distinct decorative icons', () => {
  const icons = ['Read', 'Recent', 'Chat', 'Profile'].map(tabIcon)
  assert.equal(new Set(icons).size, 4)
  for (const svg of icons) {
    assert.match(svg, /<svg aria-hidden="true" viewBox="0 0 24 24">/)
    assert.match(svg, /<(path|rect|circle) /)
  }
})
