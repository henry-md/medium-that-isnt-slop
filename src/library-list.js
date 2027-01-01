import { extractedImage, fallbackFor, recoverImage } from './artwork.js'
import { articlePage } from './config.js'
import { $, escapeText as esc, loading, run } from './ui.js'
import { removeStory } from './reader.js'

const page = $('#library-list')
let activeTag, loadMore

function row(item, fallback) {
  const snippet = item.snippet || item.excerpt || ''
  const image = extractedImage(item.image_url) || fallback
  const credit = item.author?.replaceAll('; ', ' & ') || item.source_domain
  const meta = [
    credit && `<strong>${esc(credit)}</strong>`,
    item.reading_minutes && `${item.reading_minutes} min`,
  ].filter(Boolean).join(' · ')
  return `<div class="title-row">
    <button data-id="${item.id}" aria-label="${esc(item.title)}">
      <span class="summary-text">
        <b>${esc(item.title)}</b>
        ${snippet ? `<span class="snippet">${esc(snippet)}</span>` : ''}
      </span>
      <img alt="" loading="lazy" decoding="async" data-fallback="${fallback}" src="${esc(image)}">
      <span class="metadata">${meta}</span>
    </button>
    <button data-remove="${item.id}" aria-label="Remove ${esc(item.title)}">×</button>
  </div>`
}

// Append a page at a time. Keeping existing nodes preserves image loads and scroll position.
export function browseLibrary(tag, resume = false) {
  if (resume && tag === activeTag && $('.title-row', page)) return
  activeTag = tag
  const list = document.createElement('div')
  list.className = 'title-list'
  list.dataset.filter = tag
  list.innerHTML = loading
  page.replaceChildren(list)
  page.scrollTop = 0
  let cursor, busy = false
  const fetchPage = async () => {
    if (busy || cursor === null || !list.isConnected || page.hidden) return
    busy = true
    try {
      const data = await articlePage(tag, cursor)
      if (!list.isConnected) return
      if (!cursor) list.replaceChildren()
      let previous = list.lastElementChild?.querySelector('img')?.dataset.fallback
      const rows = data.items.map(item => {
        previous = fallbackFor(item.id, previous)
        return row(item, previous)
      })
      list.insertAdjacentHTML('beforeend', rows.join(''))
      cursor = data.next_cursor
    } finally {
      busy = false
    }
    loadMore()
  }
  loadMore = () => {
    if (busy || page.hidden) return
    if (cursor === null) {
      if (!list.children.length)
        list.innerHTML = `<p class="empty">${tag ? 'No articles with this tag.' : 'No articles saved.'}</p>`
    } else if (page.scrollHeight - page.scrollTop - page.clientHeight < 600) run(fetchPage)
  }
  page.onscroll = loadMore
  return fetchPage()
}

page.addEventListener('error', (event) => {
  if (event.target instanceof HTMLImageElement) recoverImage(event.target)
}, true)
page.onclick = (event) => {
  const button = event.target.closest('button[data-remove]')
  if (!button) return
  button.disabled = true
  run(async () => {
    try {
      await removeStory(Number(button.dataset.remove))
    } finally {
      button.disabled = false
    }
  })
}
document.addEventListener('collectionchange', ({ detail }) => {
  if (detail.added) {
    if (page.hidden) page.replaceChildren()
    else run(() => browseLibrary(activeTag))
  } else {
    const removed = $(`[data-remove="${detail.id}"]`, page)?.closest('.title-row')
    let next = removed?.nextElementSibling
    removed?.remove()
    // A removal can make two previously separate covers neighbors.
    while (next) {
      const img = $('img', next)
      if (!img) break
      const previous = next.previousElementSibling?.querySelector('img')?.dataset.fallback
      const fallback = fallbackFor($('[data-id]', next).dataset.id, previous)
      if (img.dataset.fallback === fallback) break
      if (img.getAttribute('src') === img.dataset.fallback) img.src = fallback
      img.dataset.fallback = fallback
      next = next.nextElementSibling
    }
    loadMore?.()
  }
})
