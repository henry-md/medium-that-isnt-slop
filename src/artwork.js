export const fallbackCount = 40

// Reserve a slot even for a real photo. If it fails, the result won't depend
// on which image finished loading first or which page the row was on.
export function fallbackFor(id, previous) {
  let hash = 2166136261
  for (const char of String(id)) hash = Math.imul(hash ^ char.charCodeAt(0), 16777619)
  const index = ((hash ^ (hash >>> 15)) >>> 0) % fallbackCount
  const path = n => `fallbacks/${n}.svg`
  return path(index) === previous ? path((index + 1) % fallbackCount) : path(index)
}

export function extractedImage(value) {
  const url = value?.trim()
  if (!url) return null
  let name
  try {
    name = decodeURIComponent(new URL(url, 'https://localhost').pathname).split('/').pop()
  } catch {
    return null
  }
  if (/\.ico$|^(favicon|apple-touch-icon|android-chrome|apple-touch-startup-image|safari-pinned-tab)(?:[._-]|\d|$)/i.test(name)) return null
  if (/^(?:(?:android|app|site|maskable|pwa)[-_]?)?icon(?:[._-]?\d+(?:x\d+)?)?(?:\.\w+)?$/i.test(name)) return null
  return url
}

export function recoverImage(img) {
  const fallback = img.dataset.fallback
  if (fallback && img.getAttribute('src') !== fallback) img.src = fallback
  else img.remove()
}
