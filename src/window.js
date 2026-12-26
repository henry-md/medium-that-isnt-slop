export const rowHeight = 76
export function visibleRange(scroll, height, count) {
  return [
    Math.max(0, Math.floor(scroll / rowHeight) - 5),
    Math.min(count, Math.ceil((scroll + height) / rowHeight) + 5),
  ]
}
