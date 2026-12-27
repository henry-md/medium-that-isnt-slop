export function readingClock(now = () => performance.now()) {
  let elapsed = 0
  let since = null
  let scrolled = false
  let recorded = false
  const time = () => elapsed + (since === null ? 0 : now() - since)
  return {
    activate(active) {
      if (active && since === null) since = now()
      if (!active && since !== null) {
        elapsed = time()
        since = null
      }
    },
    scroll() {
      if (since !== null) scrolled = true
    },
    delay() {
      return !recorded && scrolled && since !== null ? Math.max(0, 30001 - time()) : null
    },
    claim() {
      if (recorded || !scrolled || since === null || time() <= 30000) return false
      recorded = true
      return true
    },
  }
}
