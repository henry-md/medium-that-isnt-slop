// Horizontal article swipes must not steal short taps (highlight mode) or text selection.
export const SWIPE_ARM_PX = 40
export const SWIPE_COMMIT_PX = 80
export const SWIPE_FLICK_PX = 35
export const SWIPE_FLICK_VELOCITY = 0.5

export function touchAxis(dx, dy) {
  if (Math.abs(dy) > 9 && Math.abs(dy) >= Math.abs(dx) * 0.75) return 'vertical'
  if (Math.abs(dx) > Math.abs(dy) * 1.4) return 'horizontal'
  return 'ambiguous'
}

export function shouldArmSwipe(dx, dy, armed) {
  if (armed) return true
  return Math.abs(dx) > SWIPE_ARM_PX && touchAxis(dx, dy) === 'horizontal'
}

export function shouldCommitSwipe(dx, elapsedMs, canGoBack) {
  if (!(dx < 0 || canGoBack)) return false
  const speed = Math.abs(dx) / Math.max(1, elapsedMs)
  return (
    Math.abs(dx) > SWIPE_COMMIT_PX ||
    (Math.abs(dx) > SWIPE_FLICK_PX && speed > SWIPE_FLICK_VELOCITY)
  )
}
