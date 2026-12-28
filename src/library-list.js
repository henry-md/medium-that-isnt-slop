import { api } from './config.js'
import { $, escapeText as esc, loading, run } from './ui.js'
import { removeStory } from './reader.js'

const page = $('#library-list')
let activeTag, loadMore

function row(item) {
  const snippet = item.snippet || item.excerpt || ''
  const image = item.image_url?.trim()
  const meta = [
    item.author && `<strong>${esc(item.author.replaceAll('; ', ' & '))}</strong>`,
    esc(item.source_domain),
    item.reading_minutes && `${item.reading_minutes} min`,
  ].filter(Boolean).join(' · ')
  return `<div class="title-row">
    <button data-id="${item.id}" aria-label="${esc(item.title)}">
      <span class="summary-text">
        <b>${esc(item.title)}</b>
        ${snippet ? `<span class="snippet">${esc(snippet)}</span>` : ''}
      </span>
      ${image ? `<img alt="" loading="lazy" decoding="async" src="${esc(image)}">` : ''}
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
  list.innerHTML = loading
  page.replaceChildren(list)
  page.scrollTop = 0
  let cursor, busy = false
  const fetchPage = async () => {
    if (busy || cursor === null || !list.isConnected || page.hidden) return
    busy = true
    const params = new URLSearchParams({ limit: 100 })
    if (cursor) params.set('cursor', cursor)
    if (tag) params.set('tag', tag)
    try {
      const data = await api('/articles?' + params)
      if (!list.isConnected) return
      if (!cursor) list.replaceChildren()
      list.insertAdjacentHTML('beforeend', data.items.map(row).join(''))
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
  if (event.target instanceof HTMLImageElement) event.target.remove()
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
    $(`[data-remove="${detail.id}"]`, page)?.closest('.title-row').remove()
    loadMore?.()
  }
})
