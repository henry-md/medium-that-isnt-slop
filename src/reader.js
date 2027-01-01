import { extractedImage, fallbackFor, orderedCovers, recoverImage } from './artwork.js'
import { readingClock } from './view-clock.js'
import { account, api, articlePage } from './config.js'
import { $, escapeText as esc, icon, loading, toast, confirmAction, run } from './ui.js'
import { paint, selectionData } from './anchors.js'
import {
  resolveForwardPick,
  transitionDirection,
} from './swipe.js'
import { shouldArmSwipe, shouldCommitSwipe, touchAxis } from './gestures.js'

const panel = $('#read'),
  article = $('article'),
  bar = $('#tools'),
  floating = $('#selection')
let tag = '', revision = 0
let current,
  pen = false,
  prefetch,
  changing = false,
  selection,
  scrollTimer,
  lastSent = 0
const stack = []
let blockClick
function suppressClick() {
  clearTimeout(blockClick)
  const block = (e) => {
    e.preventDefault()
    e.stopPropagation()
  }
  panel.addEventListener('click', block, true)
  blockClick = setTimeout(() => panel.removeEventListener('click', block, true), 450)
}
const key = account + 'current'
const path = (id) => '/articles/' + id
const depth = () =>
  Math.round((100 * panel.scrollTop) / Math.max(1, panel.scrollHeight - panel.clientHeight))
const progress = () => ($('#progress').style.width = (panel.hidden ? 0 : depth()) + '%')
const reduced = () => matchMedia('(prefers-reduced-motion: reduce)').matches
async function slide(from, to, duration, easing = 'ease-in-out') {
  if (!duration) {
    article.style.transform = to === 'none' ? '' : to
    return
  }
  await article.animate([{ transform: from }, { transform: to }], {
    duration,
    easing,
    fill: 'forwards',
  }).finished
  article.style.transform = to === 'none' ? '' : to
  article.getAnimations().forEach((a) => a.cancel())
}

let clock, viewTimer, viewed, restoredAt = 0, appPaused = false
let focused = document.hasFocus()

function visibleStory() {
  return Boolean(current && !panel.hidden && !changing && !document.hidden && focused && !appPaused)
}

function updateViewClock() {
  clearTimeout(viewTimer)
  if (!clock) return
  clock.activate(visibleStory())
  if (clock.claim()) {
    const item = current
    const scroll_pct = Math.max(0, Math.min(100, depth()))
    run(async () => {
      await api(path(item.id) + '/view', 'POST', { opened: true, scroll_pct })
      if (current === item) {
        viewed = true
        lastSent = scroll_pct
      }
    })
  }
  const delay = clock.delay()
  if (delay !== null) viewTimer = setTimeout(updateViewClock, delay)
}

panel.addEventListener('scroll', () => {
  progress()
  if (!visibleStory()) return
  localStorage.setItem(key + '-scroll', panel.scrollTop)
  if (panel.scrollTop > 0 && panel.scrollTop !== restoredAt) clock?.scroll()
  updateViewClock()
  const item = current
  const scroll_pct = Math.max(0, Math.min(100, depth()))
  if (!viewed || scroll_pct <= lastSent) return
  clearTimeout(scrollTimer)
  scrollTimer = setTimeout(async () => {
    if (current !== item || !viewed) return
    try {
      await api(path(item.id) + '/view', 'POST', { opened: false, scroll_pct })
      if (current === item) lastSent = Math.max(lastSent, scroll_pct)
    } catch {
      // A later scroll can retry depth. The qualified view has already been saved.
    }
  }, 550)
}, { passive: true })

window.addEventListener('blur', () => { focused = false; updateViewClock() })
window.addEventListener('focus', () => { focused = true; updateViewClock() })
document.addEventListener('visibilitychange', () => {
  if (!document.hidden) focused = document.hasFocus()
  updateViewClock()
})
for (const [name, paused] of [['pause', true], ['resume', false]])
  document.addEventListener(name, () => { appPaused = paused; updateViewClock() })
for (const [name, paused] of [['pagehide', true], ['pageshow', false]])
  window.addEventListener(name, () => { appPaused = paused; updateViewClock() })

function actions() {
  if (!current) {
    bar.hidden = true
    return
  }
  bar.hidden = panel.hidden
  bar.innerHTML = `
    <button aria-label="Like" aria-pressed="${current.reaction === 1}">${icon('Like')}</button>
    <button aria-label="Dislike" aria-pressed="${current.reaction === -1}">${icon('Like')}</button>
    <button aria-label="Why?" title="Reaction comment">${current.reaction_comment ? 'Why ✓' : 'Why?'}</button>
    <button aria-label="Remove article" title="Remove article">×</button>
    <button aria-label="Highlight mode" aria-pressed="${pen}">${icon('pen')}</button>
    <button aria-label="Next" class="primary">${current.reaction === -1 ? 'Skip to next' : 'Next'} ${icon('arrow')}</button>`
}

bar.onclick = (event) => {
  const button = event.target.closest('button')
  if (!button) return
  const label = button.ariaLabel
  if (label === 'Next') return run(advance)
  if (label === 'Remove article') return run(() => removeStory(current.id))
  if (label === 'Why?') {
    if (!current.reaction) return toast('Like or dislike the article first.')
    const item = current
    const dialog = $('#comment-dialog')
    const form = $('form', dialog)
    form.comment.value = item.reaction_comment || ''
    form.onsubmit = (event) => {
      if (event.submitter?.value !== 'save') return
      event.preventDefault()
      const comment = form.comment.value
      const save = form.querySelector('[value=save]')
      run(async () => {
        save.disabled = true
        try {
          const updated = await api(path(item.id) + '/reaction', 'PUT', { value: item.reaction, comment })
          item.reaction_comment = updated.comment
          dialog.close()
          if (current === item) actions()
        } finally {
          save.disabled = false
        }
      })
    }
    dialog.showModal()
    return
  }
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
      item.reaction_comment = updated.comment || null
    } finally {
      actions()
    }
  })
}

function restoreScroll(y) {
  panel.scrollTop = y
  restoredAt = panel.scrollTop
  progress()
  const imgs = [...article.querySelectorAll('img')].filter((img) => !img.complete)
  if (!imgs.length) return
  const itemId = current.id
  let left = imgs.length
  const settle = () => {
    if (--left > 0) return
    // Images can grow the page after the first paint; keep the saved reading spot.
    if (current?.id !== itemId || panel.scrollTop !== restoredAt) return
    if (Math.abs(panel.scrollTop - y) > 2) panel.scrollTop = y
    restoredAt = panel.scrollTop
    progress()
  }
  for (const img of imgs) {
    img.addEventListener('load', settle, { once: true })
    img.addEventListener('error', settle, { once: true })
  }
}
function renderMarks() {
  const root = $('.copy')
  root.innerHTML = current.content_html
  // Reader payloads omit content_text (~half the JSON). Fall back only when HTML is empty.
  if (!root.textContent.trim() && current.content_text) {
    root.classList.add('plain')
    root.textContent = current.content_text
  }
  // Drop empty scraped shells that survive sanitation but add vertical junk.
  root.querySelectorAll('p,figure,blockquote').forEach((el) => {
    if (!el.textContent.trim() && !el.querySelector('img')) el.remove()
  })
  paint(root, current.highlights)
  root.querySelectorAll('img').forEach((image) => {
    image.loading = 'lazy'
    image.draggable = false
    image.onerror = () => (image.hidden = true)
  })
}
let swipeCover
document.addEventListener('collectionchange', () => { swipeCover = null })

function showCover(item) {
  const img = $('.hero img')
  const list = $('#library-list .title-list')
  const thumb = list?.dataset.filter === tag ? $(`[data-id="${item.id}"] img`, list) : null
  const fallback = thumb?.dataset.fallback || fallbackFor(item.id)
  const image = extractedImage(item.image_url)
  img.dataset.fallback = fallback
  function useFallback() {
    if (!img.isConnected) return
    img.onerror = () => recoverImage(img)
    img.src = fallback
    if (thumb) return

    // Keep the ID-based cover while the list loads or if it is offline.
    const filter = tag
    swipeCover ??= orderedCovers(cursor => articlePage(filter, cursor))
    swipeCover(item.id).then(path => {
      if (img.isConnected && path !== fallback) {
        img.dataset.fallback = path
        img.src = path
      }
    }).catch(() => {})
  }
  if (image) {
    img.onerror = useFallback
    img.src = image
  } else useFallback()
}
function render(item) {
  const byline = item.author ? esc(item.author.replaceAll('; ', ' & ')) : esc(item.source_domain)
  const reason = item.reason || 'From the library'
  const chips = item.tags.map((slug, i) => slug === tag ? '' :
    `<span>${esc(item.tag_names?.[i] || slug.replaceAll('-', ' '))}</span>`).join('')
  article.innerHTML = `
    <a class="original" href="${esc(item.url)}" target="_blank" rel="noopener noreferrer">${item.paywalled ?
      'Member-only on Medium · Read the full story ↗' : 'Read at ' + esc(item.source_domain) + ' ↗'}</a>
    <div class="hero"><img alt="" draggable="false"></div>
    <div class="paper">
      <div class="source"><span>${esc(item.source_domain)}</span> · ${item.reading_minutes} min read</div>
      <h1>${esc(item.title)}</h1>
      <div class="byline">${byline}</div>
      <div class="chips">${chips}</div>
      <div class="reason">${esc(reason)}</div>
      <div class="copy"></div>
    </div>`
  showCover(item)
  renderMarks()
}

const isGrokPick = (item) => String(item?.reason || '').startsWith('Picked by Grok')
document.addEventListener('visibilitychange', () => {
  if (document.hidden || changing) return
  prefetch = null
  if (!panel.hidden) {
    run(() => startReader(null, true))
    prime()
  }
})
async function requestNext(after) {
  const query = new URLSearchParams({ peek: 'true' })
  if (tag) query.set('tag', tag)
  if (after) query.set('after_article_id', after)
  for (const { item } of stack.slice(-15)) query.append('skip_id', item.id)
  let a = await api('/next?' + query)
  if (!a && query.has('skip_id')) {
    query.delete('skip_id')
    a = await api('/next?' + query)
  }
  const image = extractedImage(a?.image_url)
  if (image) new Image().src = image
  return a
}
function prime() {
  if (!prefetch && current) prefetch = requestNext(current.id).catch(() => null)
}
async function show(item, scroll = 0) {
  pen = false
  panel.classList.remove('marking')
  floating.hidden = true
  clearTimeout(scrollTimer)
  clearTimeout(viewTimer)
  clock = readingClock()
  viewed = false
  if (!item) {
    current = null
    localStorage.removeItem(key)
    actions()
    article.innerHTML = tag
      ? '<div class="empty">No unread articles with this tag. Tap the tag to clear it.</div>'
      : '<div class="empty">You’ve read the whole library. Revisit a story in Recent.</div>'
    return
  }
  current = item
  lastSent = 0
  localStorage.setItem(key, item.id)
  localStorage.setItem(key + '-scroll', scroll)
  localStorage.setItem(key + '-reason', item.reason || '')
  actions()
  render(item)
  restoreScroll(scroll)
  prime()
  updateViewClock()
}
// A queued pick, a back swipe or a delayed response must never cross filters.
export function setReaderTag(slug) {
  if (tag === slug) return
  tag = slug
  swipeCover = null
  revision++
  prefetch = null
  stack.length = 0
  current = null
  clock = null
  clearTimeout(viewTimer)
  clearTimeout(scrollTimer)
  floating.hidden = true
  actions()
  article.replaceChildren()
}

export async function startReader(prefetched, refresh = false) {
  const request = ++revision
  if (current) {
    if (!refresh) return
    const item = current
    try {
      await api(path(item.id))
      return
    } catch (error) {
      if (error.status !== 404) throw error
      if (request !== revision || current !== item) return
      prefetch = null
      await show(null)
    }
  }
  article.innerHTML = loading
  const saved = !tag && localStorage.getItem(key)
  if (saved) {
    try {
      const item = prefetched?.id === Number(saved) ? prefetched : await api(path(saved))
      if (request !== revision) return
      item.reason = localStorage.getItem(key + '-reason')
      return show(item, Number(localStorage.getItem(key + '-scroll')))
    } catch (e) {
      if (request !== revision) return
      if (e.status !== 404) throw e
    }
  }
  const item = await requestNext()
  if (request === revision) await show(item)
}

export function syncReader() {
  actions()
  progress()
  if (panel.hidden) floating.hidden = true
  updateViewClock()
}
export async function openStory(id) {
  const request = ++revision
  const item = await api(path(id))
  if (request !== revision) return
  if (current && current.id !== id) stack.push({ item: current, scroll: panel.scrollTop })
  prefetch = null
  await show(item)
}
export async function removeStory(id) {
  const result = await api(path(id), 'DELETE')
  for (let i = stack.length - 1; i >= 0; i--)
    if (stack[i].item.id === id) stack.splice(i, 1)
  prefetch = null
  document.dispatchEvent(new CustomEvent('collectionchange', { detail: { id, count: result.article_count } }))
  if (current?.id === id) {
    await show(null)
    if (!panel.hidden) await startReader()
  }
  toast('Article removed.')
}

async function advance(back = false) {
  if (changing || !current) return
  if (back && !stack.length) {
    toast('This is your first article.')
    return
  }
  const request = ++revision
  changing = true
  updateViewClock()
  const duration = reduced() ? 0 : 170
  const direction = transitionDirection(back)
  const from = article.style.transform || 'none'
  try {
    let next
    if (back) {
      while (!next && stack.length) {
        const entry = stack.pop()
        try {
          const item = await api(path(entry.item.id))
          if (request !== revision) return
          if (!tag || item.tags.includes(tag)) next = { ...entry, item: { ...item, reason: entry.item.reason } }
        } catch (error) {
          if (request !== revision) return
          if (error.status !== 404) {
            stack.push(entry)
            throw error
          }
        }
      }
      if (!next) return
    } else {
      // Finish the exit while the next pick resolves so a slow /next never leaves a
      // half-swiped article on screen.
      const pending = prefetch || requestNext(current.id)
      const exit = slide(from, `translateX(${direction * 100}%)`, duration, 'ease-in')
      const first = await pending.catch(() => null)
      let item = null
      if (request === revision && isGrokPick(first)) {
        const active = await api(path(first.id)).catch(() => null)
        if (active && (!tag || active.tags.includes(tag))) item = { ...active, reason: first.reason }
      }
      if (request === revision && !item) {
        // Refresh the selection to pick up new recommendations and collection changes.
        const fresh = await requestNext(current.id).catch(() => undefined)
        if (request === revision) item = resolveForwardPick(current.id, fresh, fresh === undefined ? first : null)
      }
      await exit
      if (request !== revision) return
      if (!item) {
        prefetch = null
        toast('You’re all caught up.')
        await slide(
          article.style.transform || `translateX(${direction * 100}%)`,
          'none',
          duration,
          'ease-out',
        )
        return
      }
      next = { item, scroll: 0 }
      stack.push({ item: current, scroll: panel.scrollTop })
      prefetch = null
    }
    if (back) {
      await slide(from, `translateX(${direction * 100}%)`, duration, 'ease-in')
      if (request !== revision) return
      // History restore needs a fresh /next for this article, not the abandoned forward pick.
      prefetch = null
    }
    // Park the incoming article off-screen before swapping HTML to avoid a center flash.
    article.style.transform = `translateX(${-direction * 100}%)`
    const shown = show(next.item, next.scroll)
    await slide(`translateX(${-direction * 100}%)`, 'none', duration, 'ease-out')
    await shown
  } finally {
    changing = false
    article.style.transform = ''
    updateViewClock()
  }
}

let gesture
panel.addEventListener(
  'touchstart',
  (e) => {
    if (changing || e.touches.length !== 1 || !getSelection().isCollapsed) return
    // Let native controls and text-selection handles own the gesture.
    if (e.target.closest('a,button,input,textarea,mark')) return
    const { clientX: x, clientY: y } = e.touches[0]
    gesture = { x, y, t: performance.now(), dx: 0 }
  },
  { passive: true },
)
panel.addEventListener(
  'touchmove',
  (e) => {
    if (!gesture) return
    // Let the browser keep a text selection; don't convert it into a page swipe.
    if (!getSelection().isCollapsed) {
      if (gesture.dx) article.style.transform = ''
      gesture = null
      return
    }
    const dx = e.touches[0].clientX - gesture.x,
      dy = e.touches[0].clientY - gesture.y
    // Vertical reading scrolls win until a swipe is armed.
    if (!gesture.dx && touchAxis(dx, dy) === 'vertical') {
      gesture = null
      return
    }
    // Arm only after a clear horizontal drag so highlight taps and selections still click.
    if (shouldArmSwipe(dx, dy, gesture.dx)) {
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
  suppressClick()
  if (e.type === 'touchend' && shouldCommitSwipe(dx, performance.now() - t, stack.length > 0)) {
    run(() => advance(dx > 0))
  } else {
    const duration = reduced() ? 0 : 170
    run(() => slide(article.style.transform || 'none', 'none', duration, 'ease-out'))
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
  if (gesture && !s.isCollapsed) {
    gesture = null
    article.style.transform = ''
  }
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
