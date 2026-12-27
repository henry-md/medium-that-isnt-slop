import { api } from './config.js'
import { $, escapeText as esc, run } from './ui.js'
import { removeStory } from './reader.js'
import { visibleRange } from './window.js'

const page = $('#library-list')
const rowHeight = 54
let removeRow

export function browseLibrary() {
  const list = document.createElement('div')
  list.className = 'title-list'
  page.replaceChildren(list)
  page.scrollTop = 0
  let items = [], cursor = null, more = true, loading = false, scheduled = false
  const fetchPage = async () => {
    if (loading || !more || !list.isConnected || page.hidden) return
    loading = true
    try {
      const data = await api('/articles?limit=100' + (cursor ? '&cursor=' + cursor : ''))
      items.push(...data.items)
      cursor = data.next_cursor
      more = cursor !== null
    } finally {
      loading = false
    }
    draw()
  }
  function draw() {
    scheduled = false
    if (!list.isConnected || page.hidden) return
    list.style.height = items.length ? items.length * rowHeight + 'px' : 'auto'
    const [first, end] = visibleRange(page.scrollTop, page.clientHeight, items.length, rowHeight)
    list.innerHTML = items.length ?
      items.slice(first, end).map((item, i) => `<div class="title-row" style="top:${(first + i) * rowHeight}px">
        <button data-id="${item.id}">${esc(item.title)}</button>
        <button data-remove="${item.id}" aria-label="Remove ${esc(item.title)}">×</button></div>`).join('') :
      '<p class="empty">No articles saved.</p>'
    if (more && !loading && end + 25 >= items.length) run(fetchPage)
  }
  removeRow = (id) => {
    items = items.filter((item) => item.id !== id)
    draw()
  }
  list.onclick = (event) => {
    const button = event.target.closest('button[data-remove]')
    if (button) {
      button.disabled = true
      run(async () => {
        try {
          await removeStory(Number(button.dataset.remove))
        } finally {
          button.disabled = false
        }
      })
    }
  }
  page.onscroll = () => {
    if (!scheduled) requestAnimationFrame(draw)
    scheduled = true
  }
  return fetchPage()
}
document.addEventListener('collectionchange', (event) => {
  if (page.hidden) return
  if (event.detail.added) run(browseLibrary)
  else removeRow?.(event.detail.id)
})
