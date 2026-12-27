import test from 'node:test'
import assert from 'node:assert/strict'
import { locate, selectionData } from '../src/anchors.js'
import { visibleRange, rowHeight } from '../src/window.js'

test('browser selection offsets and Python offsets agree across emoji', () => {
  const text = '🌝  the moon  🌑'
  const mark = selectionData(text, 2, 14)
  assert.deepEqual(mark, { quote: 'the moon', start_offset: 3, end_offset: 11 })
  assert.equal(locate(text, mark), 4)
})
test('a shifted selection uses context to find the correct repeated quote', () => {
  const text = 'Added title.\nIt was cold. It was sunny.'
  const mark = { quote: 'It was', start_offset: 0, prefix: 'cold. ', suffix: ' sunny.' }
  assert.equal(locate(text, mark), text.lastIndexOf('It was'))
  assert.equal(locate('gone', mark), -1)
})
test('trimmed selections map to exclusive Unicode offsets for the server', () => {
  const text = 'alpha  beta  gamma'
  const mark = selectionData(text, 5, 13)
  assert.deepEqual(mark, { quote: 'beta', start_offset: 7, end_offset: 11 })
  assert.equal(locate(text, { ...mark, prefix: 'a  ', suffix: '  g' }), 7)
})
test('10,000 rows stay within a fixed window and include the last item', () => {
  const height = 473
  let end
  for (let y = 0; y < 10000 * rowHeight - height; y += 39) {
    const [lo, hi] = visibleRange(y, height, 10000)
    assert.ok(lo >= 0 && lo <= Math.floor(y / rowHeight))
    assert.ok(hi >= Math.ceil((y + height) / rowHeight) && hi <= 10000)
    assert.ok(hi - lo <= Math.ceil(height / rowHeight) + 11)
    end = hi
  }
  assert.equal(end, 10000)
})
