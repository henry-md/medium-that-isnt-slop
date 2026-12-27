/** Pure swipe helpers — kept free of DOM so Node tests can cover them. */

export function classifyAxis(dx, dy, engaged) {
  if (engaged) return 'x'
  if (Math.abs(dy) > 9 && Math.abs(dy) >= Math.abs(dx) * 0.75) return 'y'
  if (Math.abs(dx) > 12 && Math.abs(dx) > Math.abs(dy) * 1.4) return 'x'
  return null
}

export function shouldAdvance(dx, elapsedMs, canGoBack) {
  const distance = Math.abs(dx)
  const flick = distance > 35 && distance / Math.max(1, elapsedMs) > 0.5
  if (!(distance > 80 || flick)) return false
  // Right swipe (finger left→right, dx > 0) advances; left restores history.
  return dx > 0 || canGoBack
}

/** Drop a stale prefetch unless the opened story is that prefetched next pick. */
export function prefetchAfterOpen(openedId, queued) {
  if (queued && queued.id === openedId) return { prefetch: null, queued: null, consumed: true }
  return { prefetch: null, queued: null, consumed: false }
}

/** Skip a next pick that would re-show the article already on screen. */
export function resolveForwardPick(currentId, candidate, fallback) {
  if (candidate && candidate.id !== currentId) return candidate
  if (fallback && fallback.id !== currentId) return fallback
  return null
}

export function transitionDirection(goingBack) {
  return goingBack ? -1 : 1
}
