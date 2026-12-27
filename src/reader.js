import { account, api } from './config.js'
import { $, escapeText as esc, icon, loading, toast, confirmAction, run } from './ui.js'
import { paint, selectionData } from './anchors.js'

const panel = $('#read'),
  article = $('article'),
  bar = $('#tools'),
  floating = $('#selection')
let current,
  pen = false,
  prefetch,
  changing = false,
  selection,
  scrollTimer,
  lastSent = 0
const stack = []
const key = account + 'current'
const path = (id) => '/articles/' + id
const depth = () =>
  Math.round((100 * panel.scrollTop) / Math.max(1, panel.scrollHeight - panel.clientHeight))
const progress = () => ($('#progress').style.width = (panel.hidden ? 0 : depth()) + '%')

function saveView(a, opened = false) {
  const scroll_pct = Math.min(100, Math.max(0, depth()))
  if (!opened && scroll_pct <= lastSent) return
  lastSent = scroll_pct
  return run(() => api(path(a.id) + '/view', 'POST', { opened, scroll_pct }))
}

panel.addEventListener(
  'scroll',
  () => {
    progress()
    if (!current || panel.hidden) return
    const item = current
    localStorage.setItem(key + '-scroll', panel.scrollTop)
    clearTimeout(scrollTimer)
    scrollTimer = setTimeout(() => {
      if (current === item) saveView(item)
    }, 550)
  },
  { passive: true },
)

function actions() {
  if (!current) {
    bar.hidden = true
    return
  }
  bar.hidden = panel.hidden
  bar.innerHTML = `
    <button aria-label="Like" aria-pressed="${current.reaction === 1}">${icon('Like')}</button>
    <button aria-label="Dislike" aria-pressed="${current.reaction === -1}">${icon('Like')}</button>
    <button aria-label="Highlight mode" aria-pressed="${pen}">${icon('pen')}</button>
    <button aria-label="Next" class="primary">${current.reaction === -1 ? 'Skip to next' : 'Next'} ${icon('arrow')}</button>`
}

bar.onclick = (event) => {
  const button = event.target.closest('button')
  if (!button) return
  const label = button.ariaLabel
  if (label === 'Next') return run(advance)
  if (label === 'Highlight mode') {
    pen = !pen
    panel.classList.toggle('marking', pen)
    if (pen) toast('Tap a sentence to highlight it.', 2000)
    actions()
    return
  }
  const item = current
  const value = label === 'Like' ? 1 : -1
  const remove = item.reaction === value
  button.disabled = true
  run(async () => {
    try {
      const updated = await api(
        path(item.id) + '/reaction',
        remove ? 'DELETE' : 'PUT',
        remove ? undefined : { value },
      )
      item.reaction = updated.value
    } finally {
      actions()
    }
  })
}

function renderMarks() {
  const root = $('.copy')
  root.innerHTML = current.content_html
  root.classList.toggle('plain', root.textContent !== current.content_text)
  if (root.classList.contains('plain')) root.textContent = current.content_text
  paint(root, current.highlights)
  root.querySelectorAll('img').forEach((image) => {
    image.loading = 'lazy'
    image.onerror = () => (image.hidden = true)
  })
}
function render(item) {
  const byline = item.author ? esc(item.author.replaceAll('; ', ' & ')) : esc(item.source_domain)
  const reason = item.reason || 'From the library'
  article.innerHTML = `
    <div class="hero">${item.image_url ? `<img alt="" src="${esc(item.image_url)}">` : ''}
      <div class="cover"><i></i><i></i><i></i><span>${esc(item.source_domain)}</span></div></div>
    <div class="paper">
      <div class="source"><span>${esc(item.source_domain)}</span> · ${item.reading_minutes} min read</div>
      <h1>${esc(item.title)}</h1>
      <div class="byline">${byline}</div>
      <div class="chips">${item.tags.map((tag) => `<span>${esc(tag.replaceAll('-', ' '))}</span>`).join('')}</div>
      <div class="reason">${esc(reason)}</div>
      <div class="copy"></div>
      <a class="original" href="${esc(item.url)}" target="_blank" rel="noopener noreferrer">Read at ${esc(item.source_domain)} ↗</a>
    </div>`
  const img = $('.hero img')
  if (img) img.onerror = () => (img.hidden = true)
  renderMarks()
}

const isGrokPick = (item) => String(item?.reason || '').startsWith('Picked by Grok')
// When the app returns to the foreground, refresh a prefetched fallback pick so a queue the
// agent pushed in the meantime is used for the next swipe.
document.addEventListener('visibilitychange', async () => {
  if (document.visibilityState !== 'visible' || !prefetch || changing) return
  const pending = prefetch
  const item = await pending.catch(() => null)
  if (prefetch === pending && item && !isGrokPick(item)) {
    prefetch = null
    localStorage.removeItem(key + '-next')
    prime()
  }
})
async function requestNext(after) {
  const a = await api('/next' + (after ? '?after_article_id=' + after : ''))
  if (a?.image_url) new Image().src = a.image_url
  return a
}
function prime() {
  if (prefetch || !current) return
  const id = current.id
  prefetch = requestNext(id)
    .then((item) => {
      if (item)
        localStorage.setItem(key + '-next', JSON.stringify({ id: item.id, reason: item.reason }))
      return item
    })
    .catch(() => null)
}
async function show(item, scroll = 0) {
  pen = false
  panel.classList.remove('marking')
  floating.hidden = true
  clearTimeout(scrollTimer)
  if (!item) {
    current = null
    actions()
    article.innerHTML =
      '<div class="empty">You’ve read the whole library. Revisit a story in Recent.</div>'
    return
  }
  current = item
  lastSent = 0
  localStorage.setItem(key, item.id)
  localStorage.setItem(key + '-scroll', scroll)
  localStorage.setItem(key + '-reason', item.reason || '')
  actions()
  render(item)
  panel.scrollTop = scroll
  progress()
  await saveView(item, true)
  prime()
}
export async function startReader() {
  if (current) return
  article.innerHTML = loading
  const saved = localStorage.getItem(key)
  if (!saved) return show(await requestNext())
  try {
    const item = await api(path(saved))
    item.reason = localStorage.getItem(key + '-reason')
    let queued = JSON.parse(localStorage.getItem(key + '-next') || 'null')
    // Only a Grok pick was consumed server-side; a fallback pick may be stale after an agent
    // pushed a new queue, so drop it and ask /api/next again.
    if (queued && !isGrokPick(queued)) {
      localStorage.removeItem(key + '-next')
      queued = null
    }
    if (queued && queued.id !== item.id)
      prefetch = api(path(queued.id))
        .then((a) => ({ ...a, reason: queued.reason }))
        .catch(() => null)
    await show(item, Number(localStorage.getItem(key + '-scroll')))
  } catch (e) {
    if (e.status !== 404) throw e
    await show(await requestNext())
  }
}

export function syncReader() {
  actions()
  progress()
  if (panel.hidden) floating.hidden = true
}
export async function openStory(id) {
  const item = await api(path(id))
  if (current && current.id !== id) stack.push({ item: current, scroll: panel.scrollTop })
  const next = JSON.parse(localStorage.getItem(key + '-next') || 'null')
  if (next?.id === id) {
    prefetch = null
    localStorage.removeItem(key + '-next')
  }
  await show(item)
}
async function advance(back = false) {
  if (changing || !current) return
  if (back && !stack.length) {
    toast('This is your first article.')
    return
  }
  changing = true
  try {
    let next
    if (back) {
      next = stack.pop()
    } else {
      let item = (await prefetch) || null
      // A heuristic fallback may have been prefetched before the agent pushed a new
      // queue. Prefer a fresh /next so Grok picks win without requiring a background/foreground cycle.
      if (!item || !isGrokPick(item)) {
        const fresh = await requestNext(current.id)
        if (fresh) item = fresh
      }
      next = { item, scroll: 0 }
    }
    if (!next.item) {
      prefetch = null
      toast('You’re all caught up.')
      return
    }
    if (!back) {
      stack.push({ item: current, scroll: panel.scrollTop })
      prefetch = null
      localStorage.removeItem(key + '-next')
    }
    const direction = back ? -1 : 1
    const duration = matchMedia('(prefers-reduced-motion: reduce)').matches ? 0 : 170
    await article.animate(
      [
        { transform: article.style.transform || 'none' },
        { transform: `translateX(${direction * 100}%)` },
      ],
      { duration, easing: 'ease-in' },
    ).finished
    article.style.transform = ''
    const shown = show(next.item, next.scroll)
    article.animate([{ transform: `translateX(${-direction * 100}%)` }, { transform: 'none' }], {
      duration,
      easing: 'ease-out',
    })
    await shown
  } finally {
    changing = false
    article.style.transform = ''
  }
}

let gesture
panel.addEventListener(
  'touchstart',
  (e) => {
    if (changing || e.touches.length !== 1 || !getSelection().isCollapsed) return
    const { clientX: x, clientY: y } = e.touches[0]
    gesture = { x, y, t: performance.now(), dx: 0 }
  },
  { passive: true },
)
panel.addEventListener(
  'touchmove',
  (e) => {
    if (!gesture) return
    const dx = e.touches[0].clientX - gesture.x,
      dy = e.touches[0].clientY - gesture.y
    if (!gesture.dx && Math.abs(dy) > 9 && Math.abs(dy) >= Math.abs(dx) * 0.75) {
      gesture = null
      return
    }
    if (gesture.dx || (Math.abs(dx) > 12 && Math.abs(dx) > Math.abs(dy) * 1.4)) {
      if (e.cancelable) e.preventDefault()
      gesture.dx = dx
      article.style.transform = `translate3d(${dx}px,0,0)`
    }
  },
  { passive: false },
)
function endGesture(e) {
  if (!gesture) return
  const { dx, t } = gesture
  gesture = null
  if (!dx) return
  if (
    e.type === 'touchend' &&
    (Math.abs(dx) > 80 || (Math.abs(dx) > 35 && Math.abs(dx) / (performance.now() - t) > 0.5)) &&
    (dx > 0 || stack.length)
  ) {
    run(() => advance(dx < 0))
  } else {
    article.animate([{ transform: article.style.transform }, { transform: 'none' }], { duration: 170 })
    article.style.transform = ''
  }
}
panel.addEventListener('touchend', endGesture)
panel.addEventListener('touchcancel', endGesture)

function offset(root, node, index) {
  const range = document.createRange()
  range.setStart(root, 0)
  range.setEnd(node, index)
  return range.toString().length
}
document.addEventListener('selectionchange', () => {
  const s = getSelection(),
    root = $('.copy')
  floating.hidden = true
  if (!s.rangeCount || s.isCollapsed || panel.hidden || !root) return
  const r = s.getRangeAt(0)
  if (!root.contains(r.commonAncestorContainer)) return
  selection = selectionData(
    root.textContent,
    offset(root, r.startContainer, r.startOffset),
    offset(root, r.endContainer, r.endOffset),
  )
  if (!selection) return
  const rect = r.getBoundingClientRect()
  // iOS can put its native Copy menu above or below the range.
  const bounds = panel.getBoundingClientRect()
  const below = rect.bottom + 86
  const above = rect.top - 130
  const y = below + 50 <= bounds.bottom ? below : above
  floating.style.top = Math.max(bounds.top + 6, Math.min(y, bounds.bottom - 50)) + 'px'
  floating.hidden = false
})
floating.onpointerdown = (e) => e.preventDefault()
floating.onclick = () => saveMark(selection)
function saveMark(data) {
  if (!data) return
  const item = current
  getSelection().removeAllRanges()
  run(async () => {
    const mark = await api(path(item.id) + '/highlights', 'POST', data)
    if (!item.highlights.some((m) => m.id === mark.id)) item.highlights.push(mark)
    if (current === item) renderMarks()
  })
}
article.onclick = (e) => {
  const root = e.target.closest('.copy')
  if (!root) return
  const existing = e.target.closest('mark')
  if (existing) {
    e.preventDefault()
    const item = current,
      id = Number(existing.dataset.id)
    confirmAction('Remove highlight?', existing.textContent.slice(0, 140), 'Remove', async () => {
      await api('/highlights/' + id, 'DELETE')
      item.highlights = item.highlights.filter((h) => h.id !== id)
      if (current === item) renderMarks()
    })
  } else if (pen) {
    e.preventDefault()
    const block = e.target.closest('p,li,blockquote,h1,h2,h3,h4,pre,figcaption') || root
    const r = document.caretRangeFromPoint(e.clientX, e.clientY)
    const start = offset(root, block, 0)
    const pos =
      r && block.contains(r.startContainer) ? offset(block, r.startContainer, r.startOffset) : 0
    const sentences = new Intl.Segmenter('en', { granularity: 'sentence' }).segment(block.textContent)
    const hit = sentences.containing(pos) || sentences.containing(0)
    if (hit)
      saveMark(
        selectionData(root.textContent, start + hit.index, start + hit.index + hit.segment.length),
      )
  }
}
