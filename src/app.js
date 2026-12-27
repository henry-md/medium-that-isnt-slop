import { account, api, server, session } from './config.js'
import { admin } from './admin.js'
import { startReader, openStory, syncReader } from './reader.js'
import { $, escapeText as esc, icon, loading, rows, run, toast } from './ui.js'

const welcome = $('#welcome'),
  nav = $('nav')
let user,
  active = 'welcome',
  earlyArticle

function showTab(tab) {
  active = tab
  for (const section of document.querySelectorAll('main>section')) section.hidden = section.id !== tab
  for (const button of nav.children)
    button.setAttribute('aria-current', button.dataset.tab === tab ? 'page' : 'false')
  syncReader()
}
function navigate(tab, id) {
  $('#error').hidden = true
  if (active === 'profile' && $('#profile output')) $('#profile output').textContent = ''
  showTab(tab)
  if (tab !== 'read') $('#' + tab).scrollTop = 0
  if (tab === 'read')
    return run(id ? () => openStory(id) : () => startReader(earlyArticle))
  run({ profile, recent, admin, find }[tab])
}
nav.onclick = (e) => {
  const button = e.target.closest('[data-tab]')
  if (button) navigate(button.dataset.tab)
}
$('main').addEventListener('click', (e) => {
  const button = e.target.closest('button[data-id]')
  if (button) navigate('read', Number(button.dataset.id))
})
$('#search').innerHTML = icon('search')
$('#search').onclick = () => navigate(active === 'find' ? 'read' : 'find')

function settings(parent) {
  parent.insertAdjacentHTML(
    'beforeend',
    `<details><summary>Server</summary>
    <form class="server"><label>Server URL<input name="base" type="url" required value="${esc(server)}"></label>
    <button class="primary">Use server</button></form></details>`,
  )
  $('.server', parent).onsubmit = (e) => {
    e.preventDefault()
    try {
      const url = new URL(e.target.base.value)
      if (!/^https?:$/.test(url.protocol) || url.username || url.password) throw new Error()
      localStorage.server = url.origin
      location.reload()
    } catch {
      toast('Enter an HTTP or HTTPS server address.')
    }
  }
}
function pair() {
  welcome.className = 'page'
  welcome.innerHTML = `<h1>Pair this device</h1>
    <p>Open Profile on your other device and generate a pairing code.</p>
    <form><label>Pairing code<input name="code" autocomplete="off" autocorrect="off" autocapitalize="characters" required></label>
    <button class="primary">Pair device</button></form>`
  $('form', welcome).onsubmit = (e) => {
    e.preventDefault()
    const code = e.target.code.value
    run(() => boot(code))
  }
  settings(welcome)
}
async function boot(code) {
  try {
    if (!session.token || code) {
      const result = await api('/auth/register', 'POST', code ? { pairing_code: code } : {})
      session.token = result.device_token
    }
    // Overlap profile fetch with the saved article so cold start reaches first paint sooner.
    const saved = localStorage.getItem(account + 'current')
    const pending = saved ? api('/articles/' + saved).catch((e) => e) : null
    user = await api('/me')
    if (pending) {
      const result = await pending
      earlyArticle = result instanceof Error ? null : result
    }
  } catch (e) {
    if (e.status === 409 || e.status === 401) {
      pair()
      if (code) toast('That code was invalid or expired.')
      return
    }
    welcome.className = 'page'
    welcome.innerHTML =
      '<h1>Library offline</h1><p>Check that your server is running and both devices are on the same network.</p>'
    settings(welcome)
    throw e
  }
  welcome.innerHTML = ''
  nav.innerHTML = ['Read', 'Recent', 'Profile', ...(user.is_admin ? ['Admin'] : [])]
    .map(
      (name) =>
        `<button aria-label="${name}" data-tab="${name.toLowerCase()}">${icon(name)}${name}</button>`,
    )
    .join('')
  nav.hidden = false
  $('#search').hidden = false
  navigate('read')
}
async function profile() {
  const page = $('#profile')
  page.innerHTML = loading
  const [me, tags] = await Promise.all([api('/me'), api('/me/liked-tags')])
  page.innerHTML = `<h1>Profile</h1>
    <p class="counts">${me.likes_count} ${me.likes_count === 1 ? 'like' : 'likes'} · ${me.highlights_count} ${me.highlights_count === 1 ? 'highlight' : 'highlights'}</p>
    <form id="identity">
      <label>Display name<input id="name" maxlength="100" required value="${esc(me.display_name)}"></label>
      <label for="prefs">Preferences</label>
      <textarea id="prefs" aria-label="Preferences" rows="4" placeholder="What would you like to read?" maxlength="10000">${esc(me.preferences_text)}</textarea>
      <button aria-label="Save preferences" class="primary">Save preferences</button>
    </form>
    <h2>Tags you like</h2>
    ${
      tags.length
        ? `<ul class="liked-tags">${tags
            .map(
              (t) =>
                `<li><b>${esc(t.name)}</b>${t.weight != null ? ` <span class="weight">${Number(t.weight).toFixed(2)}</span>` : ''}<br>${esc(t.reason)}</li>`,
            )
            .join('')}</ul>`
        : '<p>Grok will suggest tags here as you read.</p>'
    }
    <details><summary>Pair another device</summary><button id="code">Generate pairing code</button><output></output></details>`
  $('#identity').oninput = () => ($('#identity button').textContent = 'Save preferences')
  $('#identity').onsubmit = (e) => {
    e.preventDefault()
    document.activeElement.blur()
    const data = { display_name: $('#name').value.trim(), preferences_text: $('#prefs').value }
    run(async () => {
      user = await api('/me', 'PATCH', data)
      $('#identity button').textContent = 'Saved ✓'
      toast('Preferences saved.')
    })
  }
  $('#code').onclick = () =>
    run(async () => {
      const value = await api('/auth/pairing-code', 'POST')
      $('output', page).textContent = value.pairing_code + ' · Expires in 10 minutes'
    })
  settings(page)
}
async function recent() {
  const page = $('#recent')
  page.innerHTML =
    '<h1>Recently viewed</h1><div id="history"></div><button id="all" aria-label="View all">View all</button>'
  let offset = 0,
    all = false,
    busy = false,
    done = false,
    expand = false
  const list = $('#history'),
    button = $('#all')
  const more = async () => {
    if (busy || done || !list.isConnected) return
    busy = true
    const limit = all ? 25 : 5
    try {
      const result = await api(`/recently-viewed?offset=${offset}&limit=${limit}`)
      list.insertAdjacentHTML('beforeend', rows(result))
      offset += result.length
      done = all && result.length < limit
      if (!offset) {
        list.innerHTML = '<p>Articles you open will appear here.</p>'
        button.hidden = true
      } else if (!all && result.length < limit) {
        // Already showing the full history — nothing left to expand.
        button.hidden = true
      }
      if (all) button.textContent = done ? 'End of history' : 'More articles below'
    } finally {
      busy = false
      if (expand && !all && list.isConnected) {
        expand = false
        all = true
        button.disabled = true
        button.textContent = 'Loading…'
        await more()
      }
    }
  }
  button.onclick = () => {
    if (all || button.hidden) return
    if (busy) {
      // Don't drop a View all tap that lands during the first page fetch.
      expand = true
      return
    }
    all = true
    button.disabled = true
    button.textContent = 'Loading…'
    run(more)
  }
  page.onscroll = () => {
    if (all && page.scrollTop + page.clientHeight + 220 > page.scrollHeight) run(more)
  }
  await more()
}
function find() {
  const page = $('#find')
  page.innerHTML = `<h1>Search</h1><form class="lookup"><input type="search" required placeholder="Search by topic" aria-label="Search by topic" enterkeyhint="search" autocomplete="off"><button class="primary">Go</button></form><div></div>`
  const form = $('form', page),
    results = $('div', page)
  form.onsubmit = (e) => {
    e.preventDefault()
    const input = $('input', form)
    input.blur()
    const term = input.value.trim()
    if (!term) {
      results.innerHTML = '<p>Enter a search term.</p>'
      input.value = ''
      input.focus()
      return
    }
    const query = encodeURIComponent(term)
    results.innerHTML = loading
    run(async () => {
      try {
        results.innerHTML =
          rows(await api('/search?q=' + query)) || '<p>No matching articles.</p>'
      } catch (err) {
        results.innerHTML = ''
        throw err
      }
    })
  }
  $('input', form).focus()
}
window.addEventListener('online', () => {
  if (!$('#error').hidden) $('#error button').click()
})
document.addEventListener('visibilitychange', () => {
  if (document.hidden) {
    const output = $('#profile output')
    if (output) output.textContent = ''
  }
})
run(() => boot())
