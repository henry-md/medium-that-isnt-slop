import { watchTurn } from './chat-stream.js'
import { api } from './config.js'
import { $, escapeText as esc, run } from './ui.js'

const page = $('#chat')
const turns = new Map()
const streams = new Map()
const acknowledged = new Set()
let running = false, timer, request, currentDraft, before
const requestId = () => {
  const bytes = crypto.getRandomValues(new Uint8Array(16))
  bytes[6] = (bytes[6] & 15) | 64
  bytes[8] = (bytes[8] & 63) | 128
  const hex = Array.from(bytes, (value) => value.toString(16).padStart(2, '0')).join('')
  return hex.replace(/^(.{8})(.{4})(.{4})(.{4})(.*)$/, '$1-$2-$3-$4-$5')
}

function cardTitle(card) {
  if (card.title && card.title !== card.url) return card.title
  return 'Open original article'
}

function turnHTML(m) {
  const failed = m.stage === 'error' && !m.superseded_at
  const pending = !m.superseded_at && !failed && m.stage !== 'replied' && !m.reply
  const draft = pending && m.partial?.trim() ? m.partial : ''
  return `<div class="chat-question">${esc(m.text)}</div>
    <div class="chat-response">
      ${failed ? `<div class="chat-error" role="alert"><span>${esc(m.error || 'Couldn’t get a reply.')}</span>
        <button class="chat-retry">Retry</button></div>` : ''}
      ${pending && !draft ? '<span class="typing" role="status" aria-label="Waiting for a reply"><i></i><i></i><i></i></span>' : ''}
      ${draft ? `<div class="chat-reply partial">${esc(draft)}</div>` : ''}
      ${m.reply ? `<div class="chat-reply">${esc(m.reply)}</div>` : ''}
      ${(m.cards || []).map((card) => `<a class="chat-card" href="${esc(card.url)}" target="_blank" rel="noopener noreferrer">
        <span>${[card.site_name || card.source_domain, card.author].filter(Boolean).map(esc).join(' · ')}</span>
        <strong>${esc(cardTitle(card))}</strong>
        ${card.excerpt ? `<small>${esc(card.excerpt)}</small>` : ''}
        ${card.note ? `<small>${esc(card.note)}</small>` : ''}</a>`).join('')}
    </div>`
}

function acknowledge(m) {
  if (!m.reply || m.reply_visible_at || acknowledged.has(m.message_id)) return
  requestAnimationFrame(() => requestAnimationFrame(() => {
    if (page.hidden || document.hidden || acknowledged.has(m.message_id)) return
    const node = turns.get(m.message_id)?.node
    if (!node?.querySelector('.chat-reply')) return
    const bounds = node.querySelector('.chat-reply').getBoundingClientRect()
    const viewport = $('#chat-log').getBoundingClientRect()
    if (bounds.bottom <= viewport.top || bounds.top >= viewport.bottom) return
    acknowledged.add(m.message_id)
    api('/chat/visible', 'POST', { chat_id: m.chat_id, message_id: m.message_id })
      .catch(() => acknowledged.delete(m.message_id))
  }))
}

function render(messages, prepend = false, forceScroll = false) {
  const log = $('#chat-log')
  const pinned = log.scrollHeight - log.clientHeight - log.scrollTop < 100
  const previousHeight = log.scrollHeight
  const first = $('.chat-turn', log)
  for (let m of messages) {
    let entry = turns.get(m.message_id)
    const stream = streams.get(m.message_id)
    if (m.stage === 'error' || m.stage === 'replied') stream?.controller.abort()
    // A poll can arrive between the last delta and the persisted reply.
    else if (m.partial == null && entry?.message.partial) m = { ...m, partial: entry.message.partial }
    if (!entry) {
      const node = document.createElement('div')
      node.className = 'chat-turn'
      node.dataset.messageId = m.message_id
      log.insertBefore(node, prepend ? first : null)
      entry = { node }
      turns.set(m.message_id, entry)
    }
    const html = turnHTML(m)
    if (entry.html !== html) {
      entry.html = html
      entry.node.innerHTML = html
      const retry = $('.chat-retry', entry.node)
      if (retry) retry.onclick = () => submit(m.text, m.message_id, retry)
    }
    entry.message = m
  }
  $('.chat-empty', log).hidden = turns.size > 0
  if (prepend) log.scrollTop += log.scrollHeight - previousHeight
  else if (pinned || forceScroll) log.scrollTop = log.scrollHeight
  for (const m of messages) acknowledge(m)
}

function follow(id) {
  if (!running || document.hidden || streams.has(id)) return
  const stream = { controller: new AbortController() }
  streams.set(id, stream)
  watchTurn(id, stream.controller.signal, (event) => {
    const entry = turns.get(id)
    if (!entry || stream.controller.signal.aborted) return
    render([{ ...entry.message, partial: event.partial }])
  }).catch(() => {
    // Polling also covers older backends, lost SSE connections and backgrounded tabs.
  }).then(async (finished) => {
    streams.delete(id)
    if (!finished) return
    if (request) await request.catch(() => {})
    void poll()
  })
}

function stopStreams() {
  for (const stream of streams.values()) stream.controller.abort()
}

async function poll() {
  if (!running || document.hidden || request) return
  clearTimeout(timer)
  request = api('/chat/messages')
  try {
    const data = await request
    if (!olderLoaded) {
      before = data.next_before
      $('#chat-older').hidden = !before
    }
    $('#chat-connection').textContent = ''
    render(data.messages)
    for (const m of data.messages) if (m.stream) follow(m.message_id)
  } catch {
    $('#chat-connection').textContent = 'Connection interrupted. Reconnecting…'
  } finally {
    request = null
    if (running && !document.hidden)
      timer = setTimeout(poll, [...turns.values()].some(({ message: m }) =>
        m && ['sent', 'received', 'awake', 'working'].includes(m.stage)) ? 850 : 3000)
  }
}

async function submit(text, retry, button) {
  if (!text.trim() || button.disabled) return
  button.disabled = true
  const failure = $('#chat-send-error')
  failure.hidden = true
  if (currentDraft?.text !== text || currentDraft?.retry !== retry)
    currentDraft = { text, retry, request_id: requestId() }
  try {
    const row = await api('/chat/messages', 'POST', {
      text, request_id: currentDraft.request_id, retry_message_id: retry || null,
    })
    currentDraft = null
    if (!retry && $('#chat-text').value === text) $('#chat-text').value = ''
    if (!turns.has(row.message_id)) render([{ ...row, text }], false, true)
    if (row.stream) follow(row.message_id)
    if (request) await request.catch(() => {})
    void poll()
  } catch (error) {
    $('span', failure).textContent = error.message
    $('button', failure).onclick = () => submit(text, retry, button)
    failure.hidden = false
  } finally {
    button.disabled = false
  }
}

let olderLoaded = false
export function showChat(active) {
  running = active
  clearTimeout(timer)
  if (!active) return stopStreams()
  if (!page.children.length) {
    page.innerHTML = `<div id="chat-log" aria-label="Conversation">
      <button id="chat-older" hidden>Load earlier messages</button>
      <p class="chat-empty">Ask for reading suggestions or help organizing your library.</p></div>
      <div id="chat-connection" role="status"></div>
      <div id="chat-send-error" class="chat-error" role="alert" hidden><span></span><button>Retry</button></div>
      <form id="chat-compose"><textarea rows="2" id="chat-text" maxlength="12000"
        aria-label="Message" placeholder="Message the reading agent" required></textarea>
        <button class="primary" type="submit">Send</button></form>`
    $('#chat-compose').onsubmit = (e) => {
      e.preventDefault()
      void submit($('#chat-text').value, null, $('button', e.target))
    }
    $('#chat-older').onclick = () => run(async () => {
      if (!before) return
      const data = await api('/chat/messages?before=' + before)
      olderLoaded = true
      before = data.next_before
      $('#chat-older').hidden = !before
      render(data.messages.filter((m) => !turns.has(m.message_id)), true)
    })
    $('#chat-log').onscroll = () => {
      for (const { message } of turns.values()) if (message) acknowledge(message)
    }
  }
  void poll()
}
document.addEventListener('visibilitychange', () => {
  clearTimeout(timer)
  if (document.hidden) stopStreams()
  else if (running) void poll()
})
