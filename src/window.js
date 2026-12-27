export const rowHeight = 76
export function visibleRange(scroll, height, count, heightPerRow = rowHeight) {
  return [
    Math.max(0, Math.floor(scroll / heightPerRow) - 5),
    Math.min(count, Math.ceil((scroll + height) / heightPerRow) + 5),
  ]
}
