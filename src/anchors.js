// Python offsets count Unicode code points. Browser ranges count UTF-16 code units.
export function locate(text, mark) {
  const { quote, prefix, suffix, start_offset } = mark
  const expected = Array.from(text).slice(0, start_offset).join('').length
  if (text.startsWith(quote, expected)) return expected
  let winner = -1,
    score = -Infinity
  for (let i = text.indexOf(quote); i >= 0; i = text.indexOf(quote, i + 1)) {
    let value = -Math.abs(i - expected) / (text.length + 1)
    if (text.slice(0, i).endsWith(prefix)) value++
    if (text.startsWith(suffix, i + quote.length)) value++
    if (value > score) {
      winner = i
      score = value
    }
  }
  return winner
}

export function selectionData(text, from, to) {
  const raw = text.slice(from, to)
  const quote = raw.trim()
  if (!quote) return null
  const start = from + raw.indexOf(quote)
  const start_offset = Array.from(text.slice(0, start)).length
  return { quote, start_offset, end_offset: start_offset + Array.from(quote).length }
}

export function paint(root, marks) {
  const text = root.textContent
  const ranges = marks
    .map((m) => ({ start: locate(text, m), mark: m }))
    .filter((r) => r.start >= 0)
    // Paint from the end so earlier wraps do not shift later UTF-16 offsets.
    .sort((a, b) => b.start - a.start || b.mark.id - a.mark.id)
  if (!ranges.length) return
  for (const { start, mark } of ranges) {
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT)
    const nodes = []
    let node,
      offset = 0
    while ((node = walker.nextNode())) {
      nodes.push({ node, offset })
      offset += node.length
    }
    const end = start + mark.quote.length
    for (const { node, offset } of nodes) {
      if (offset >= end) break
      if (offset + node.length <= start) continue
      const r = document.createRange()
      r.setStart(node, Math.max(0, start - offset))
      r.setEnd(node, Math.min(node.length, end - offset))
      const el = document.createElement('mark')
      el.dataset.id = mark.id
      try {
        r.surroundContents(el)
      } catch {
        // Overlapping or odd DOM boundaries skip this node; other marks still render.
      }
    }
  }
}
