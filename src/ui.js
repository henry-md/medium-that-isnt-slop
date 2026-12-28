export const $ = (s, parent = document) => parent.querySelector(s)
export const escapeText = (value) =>
  String(value ?? '').replace(
    /[&<>"']/g,
    (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c],
  )

const paths = {
  list: 'M3 5h1m4 0h13M3 12h1m4 0h13M3 19h1m4 0h13',
  cards: 'M8 6h12v15H8zM16 3H4v14m7-7h6m-6 4h4',
  Read: 'M12 6C9 4 5 4 2 5v14c3-1 7-1 10 1 3-2 7-2 10-1V5c-3-1-7-1-10 1Zm0 0v14',
  Recent: 'M3 11a9 9 0 1 1 2 7M3 5v6h6m3-4v6l3 2',
  Profile: 'M16 8a4 4 0 1 1-8 0 4 4 0 0 1 8 0ZM4 21a8 7 0 0 1 16 0Z',
  Chat: 'M4 4h16v12H9l-5 4V4Zm4 5h8m-8 3h6',
  search: 'M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0ZM16 16l5 5',
  Like: 'M3 10h4v11H3zM7 10c3-2 5-5 5-8 4 0 4 3 3 7h4c2 0 3 1.5 2.5 3.5l-1.7 6.2Q19 21 17 21H7Z',
  pen: 'm4 14 10-11q1-1 2 0l5 5q1 1 0 2L10 20l-6-6ZM7 17l-4 4h5l2-2M8 10l6 6',
  arrow: 'M4 12h16m-7-7 7 7-7 7',
  back: 'M20 12H4m7-7-7 7 7 7',
  check: 'm4 12 5 5L20 6',
  book: 'M5 3h14v18l-7-5-7 5z',
}
export const icon = (key) =>
  `<svg aria-hidden="true" viewBox="0 0 24 24"><path d="${paths[key]}"/></svg>`
let timeout
export function toast(message, duration = 3500) {
  clearTimeout(timeout)
  $('#notice').textContent = message
  $('#notice').hidden = false
  timeout = setTimeout(() => ($('#notice').hidden = true), duration)
}
export function failure(error, retry) {
  $('#error span').textContent = error.message
  $('#error').hidden = false
  $('#error button').onclick = () => run(retry)
}
export async function run(fn) {
  $('#error').hidden = true
  try {
    return await fn()
  } catch (e) {
    failure(e, fn)
  }
}
export function confirmAction(title, message, action, callback) {
  const el = $('#sheet')
  $('h2', el).textContent = title
  $('p', el).textContent = message
  $('.primary', el).textContent = action
  el.returnValue = ''
  el.onclose = () => {
    if (el.returnValue === 'confirm') run(callback)
  }
  el.showModal()
}
export const loading = '<div class="skeleton" aria-label="Loading"></div>'
export function rows(items) {
  return items
    .map(
      (a) => `<button class="story" data-id="${a.id}">
    <span><small>${escapeText(a.source_domain)} · ${a.reading_minutes} min</small>
    <b>${escapeText(a.title)}</b></span>${a.image_url ? `<img alt="" loading="lazy" src="${escapeText(a.image_url)}">` : icon('Read')}</button>`,
    )
    .join('')
}

// Publishers may retire an image while the article is still readable.
document.addEventListener(
  'error',
  (event) => {
    const el = event.target
    if (el instanceof HTMLImageElement && el.closest('.story')) {
      el.outerHTML = icon('Read')
    }
  },
  true,
)
