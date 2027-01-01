import test from 'node:test'
import assert from 'node:assert/strict'
import { tabIconSet, tabIcon } from '../src/tab-icons.js'

test('only known tab icon previews opt in, with the URL taking precedence', () => {
  assert.equal(tabIconSet('', {}), '')
  assert.equal(tabIconSet('', { tabIcons: '5' }), '')
  for (const invalid of ['', '0', '01', '1x', 'constructor']) {
    assert.equal(tabIconSet('?tabicons=' + invalid, { tabIcons: '2' }), '')
  }
  for (const set of ['1', '2', '3', '4']) {
    assert.equal(tabIconSet('?design=B', { tabIcons: set }), set)
    assert.equal(tabIconSet('?design=B&tabicons=' + set, { tabIcons: 'unknown' }), set)
  }
})

test('each preview has four distinct decorative icons', () => {
  for (const set of ['1', '2', '3', '4']) {
    const icons = ['Read', 'Recent', 'Chat', 'Profile'].map(name => tabIcon(set, name))
    assert.equal(new Set(icons).size, 4)
    for (const svg of icons) {
      assert.match(svg, /<svg aria-hidden="true" viewBox="0 0 24 24">/)
      assert.match(svg, /<(path|rect|circle) /)
    }
  }
})
