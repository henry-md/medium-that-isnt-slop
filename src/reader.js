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
