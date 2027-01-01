import { design } from './read-design.js'
import { account, api, server, session } from './config.js'
import { addControls, refreshAddStats } from './admin.js'
import { browseLibrary } from './library-list.js'
import { googleAccount } from './google.js'
import { chatAccount } from './chat-account.js'
import { showChat } from './chat.js'
import { startReader, openStory, setReaderTag, syncReader } from './reader.js'
import { $, escapeText as esc, icon, loading, rows, run, toast } from './ui.js'

const preferredMode = () => localStorage.readViewModeV2 === 'swipe' ? 'swipe' : 'list'
const tagBar = $('#read-tags')
let tags = [], tag = '', showAllTags = false, tagRequest = 0
let collectionCount, countRequest = 0

const welcome = $('#welcome'),
  nav = $('nav')
let user,
  active = 'welcome',
  earlyArticle,
  mode = preferredMode(),
  expanded = false,
  searchScope = 'read'

function showTab(tab) {
  active = tab
  const sectionId = tab === 'read' && mode === 'list' ? 'library-list' : tab
  for (const section of document.querySelectorAll('main>section')) section.hidden = section.id !== sectionId
  $('#search').hidden = !['read', 'recent', 'find'].includes(tab)
  $('#search').setAttribute('aria-label', tab === 'find' ? 'Close search' : 'Search')
  $('#search').innerHTML = icon(tab === 'find' ? 'back' : 'search')
  $('#read-controls').hidden = tab !== 'read'
  if (tab === 'read') renderTags()
  else tagBar.hidden = true
  $('#add-controls').hidden = tab !== 'read' || !expanded
  showChat(tab === 'chat')
  for (const button of nav.children)
    button.setAttribute('aria-current', button.dataset.tab === tab ? 'page' : 'false')
  syncReader()
}
function navigate(tab, id) {
  $('#error').hidden = true
  if (active === 'profile' && $('#profile output')) $('#profile output').textContent = ''
  const enteringRead = active !== 'read'
  const wasReading = !enteringRead && mode === 'swipe'
  if (tab === 'read') {
    if (id && enteringRead) selectTag('')
    mode = id ? 'swipe' : preferredMode()
  }
  showTab(tab)
  if (!['read', 'chat'].includes(tab)) $('#' + tab).scrollTop = 0
  if (tab === 'read') {
    for (const button of $('#read-mode').children)
      button.setAttribute('aria-pressed', button.dataset.mode === mode)
    if (enteringRead) {
      run(refreshCount)
      run(refreshTags)
    }
    if (mode === 'list') return run(() => browseLibrary(tag, wasReading))
    const saved = earlyArticle
    earlyArticle = null
    return run(id ? () => openStory(id) : () => startReader(saved, !wasReading))
  }
  if (tab !== 'chat') run({ profile, recent, find }[tab])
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
$('#search').onclick = () => {
  if (active === 'find') return navigate(searchScope)
  if (!['read', 'recent'].includes(active)) return
  searchScope = active
  navigate('find')
}

function renderCount() {
  const count = tags.find(t => t.slug === tag)?.article_count ?? collectionCount
  if (count === undefined) return
  $('#article-count').textContent = count + (count === 1 ? ' article' : ' articles')
}
async function refreshCount(total) {
  const request = ++countRequest
  const count = total ?? (await api('/collection')).article_count
  if (request !== countRequest) return
  collectionCount = count
  renderCount()
}
function renderTags() {
  renderCount()
  tagBar.hidden = active !== 'read' || !tags.length
  const rail = mode === 'swipe' || !!design
  tagBar.classList.toggle('swipe', rail)
  const visible = rail || showAllTags ? tags : tags.slice(0, 10)
  // Keep a lower-ranked selection tappable after collapsing the bar.
  const selected = tags.find(t => t.slug === tag)
  if (selected && !visible.includes(selected)) visible[9] = selected
  tagBar.innerHTML = visible.map(({ slug, name, article_count }) =>
    `<button data-tag="${esc(slug)}" aria-pressed="${slug === tag}">${esc(name)}<span>${article_count}</span></button>`
  ).join('') + (!rail && tags.length > 10 ?
    `<button class="more-tags" aria-expanded="${showAllTags}">${showAllTags ? 'See less' : 'See more'}</button>` : '')
  if (rail && tag && !tagBar.hidden)
    $('[aria-pressed="true"]', tagBar)?.scrollIntoView({ block: 'nearest', inline: 'nearest' })
}
async function refreshTags() {
  const request = ++tagRequest
  const result = await api('/tags')
  if (request !== tagRequest) return
  tags = result.sort((a, b) => b.article_count - a.article_count || a.name.localeCompare(b.name))
  if (tag && !tags.some(t => t.slug === tag)) return filterRead('')
  renderTags()
}
function selectTag(slug) {
  tag = slug
  setReaderTag(tag)
  renderTags()
}
function filterRead(slug) {
  selectTag(slug)
  if (active !== 'read') return
  if (mode === 'list') run(() => browseLibrary(tag))
  else run(() => startReader())
}
tagBar.onclick = (event) => {
  const button = event.target.closest('button')
  if (!button) return
  if (button.classList.contains('more-tags')) {
    showAllTags = !showAllTags
    renderTags()
    tagBar.scrollTop = 0
    return
  }
  filterRead(tag === button.dataset.tag ? '' : button.dataset.tag)
}

function readingControls() {
  $('#read-controls').innerHTML = `<span id="article-count" role="status"></span>
    <div id="read-mode" role="group" aria-label="Read view">
      <button data-mode="list" aria-label="Title list">${icon('list')}</button>
      <button data-mode="swipe" aria-label="Swipe view">${icon('cards')}</button>
    </div>
    <button id="add-toggle" aria-label="Add article controls" aria-controls="add-controls" aria-expanded="false">+</button>`
  $('#read-mode').onclick = (event) => {
    const button = event.target.closest('button')
    if (!button) return
    localStorage.readViewModeV2 = button.dataset.mode
    if (button.dataset.mode !== mode) navigate('read')
  }
  $('#add-toggle').onclick = () => {
    expanded = !expanded
    $('#add-toggle').setAttribute('aria-expanded', expanded)
    $('#add-toggle').textContent = expanded ? '−' : '+'
    $('#add-controls').hidden = !expanded
    if (expanded) run(() => addControls(user.is_admin))
  }
}
document.addEventListener('collectionchange', (event) => {
  run(refreshTags)
  run(() => refreshCount(event.detail.count))
  if (event.detail.added && active === 'read' && mode === 'swipe') run(() => startReader())
  if (!event.detail.added && expanded) run(refreshAddStats)
})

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
  void googleAccount(welcome)
  settings(welcome)
}
async function boot(code) {
  try {
    if (!session.token || code) {
      const result = await api('/auth/register', 'POST', code ? { pairing_code: code } : {})
      session.token = result.device_token
    }
    // Overlap profile fetch with the saved article so cold start reaches first paint sooner.
    const saved = mode === 'swipe' && localStorage.getItem(account + 'current')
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
  nav.innerHTML = ['Read', 'Recent', 'Chat', 'Profile']
    .map(
      (name) =>
        `<button aria-label="${name}" data-tab="${name.toLowerCase()}">${icon(name)}${name}</button>`,
    )
    .join('')
  nav.hidden = false
  readingControls()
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
  void googleAccount(page)
  void chatAccount(page)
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
        list.innerHTML = '<p>Articles you read will appear here.</p>'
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
  page.innerHTML = `<h1>${searchScope === 'recent' ? 'Search Recent' : 'Search Read'}</h1>
    <form class="lookup"><label>Search mode<select name="mode">
      <option value="fuzzy">Fuzzy</option><option value="semantic">Semantic</option></select></label>
      <label>Search term<input type="search" name="term" placeholder="Title, author or topic"
        autocomplete="off" enterkeyhint="search"></label><button class="primary">Search</button></form>
    <div aria-live="polite"></div>`
  const form = $('form', page), results = $('div', page)
  const scope = searchScope
  let request = 0, debounce
  const search = async () => {
    const call = ++request
    const q = form.term.value.trim()
    if (!q) {
      results.innerHTML = ''
      return
    }
    results.innerHTML = loading
    try {
      const items = await api('/search?' + new URLSearchParams({ q, mode: form.mode.value, scope }))
      if (request === call && form.isConnected) results.innerHTML = rows(items) || '<p>No matching articles.</p>'
    } catch (error) {
      if (request === call && form.isConnected) results.textContent = error.message
    }
  }
  form.onsubmit = (e) => { e.preventDefault(); clearTimeout(debounce); void search() }
  form.mode.onchange = () => { clearTimeout(debounce); void search() }
  form.term.oninput = () => {
    request++
    clearTimeout(debounce)
    debounce = setTimeout(search, 200)
  }
  form.term.focus()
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
