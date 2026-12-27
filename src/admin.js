import { api } from './config.js'
import { deliverySettled, raiseLabel, webhookStatus } from './admin-logic.js'
import { $, escapeText as esc, loading, run, toast } from './ui.js'
import { rowHeight, visibleRange } from './window.js'

const page = $('#admin')

function update(s) {
  $('#total').textContent = 'Total articles: ' + s.article_count
  $('#target').textContent = 'Target: ' + s.target_count
  $('#amount').value = s.target_count
  $('#stats').innerHTML = `<div>Needed <b>${s.needed}</b></div>
    <div>Untagged <b>${s.untagged_count}</b></div>
    <div>Needs review <b>${s.needs_review_count}</b></div>
    <div>Backfill pending <b>${s.backfill_pending}</b></div>
    <div>Last webhook <b>${webhookStatus(s.last_webhook_delivery)}</b></div>`
  const sync = () => ($('#raise').textContent = raiseLabel($('#amount').value, s.target_count))
  $('#amount').oninput = sync
  sync()
}

export async function admin() {
  page.innerHTML = loading
  const stats = await api('/admin/stats')
  page.innerHTML = `<h1>Admin</h1><section class="summary">
    <h2 id="total"></h2><strong id="target"></strong>
    <form id="goal"><div class="step">
      <button type="button" aria-label="Decrease target">−</button>
      <input id="amount" type="number" inputmode="numeric" required min="0" max="2147483647" aria-label="Target count">
      <button type="button" aria-label="Increase target">+</button>
    </div><button id="raise" class="primary" type="submit">Raise target</button></form>
    <div id="stats"></div></section>
    <details><summary>Add article by URL</summary>
      <form id="import"><input type="url" name="url" required placeholder="https://" aria-label="Article URL"><button class="primary">Add article</button><output></output></form>
    </details>
    <details><summary>Create tag</summary>
      <form id="tag"><input name="name" placeholder="Name" aria-label="Name" required maxlength="100">
      <textarea name="description" placeholder="Description" aria-label="Description" required></textarea>
      <button class="primary">Create tag</button><output></output></form></details>
    <h2>All articles</h2><div id="library"><div></div></div>`
  update(stats)
  const amount = $('#amount')
  const form = $('#goal')
  const raise = $('#raise')
  let saving = false
  $('.step').onclick = (e) => {
    if (!e.target.matches('button')) return
    if (e.target.textContent === '+') amount.stepUp()
    else amount.stepDown()
    amount.oninput()
  }
  form.onsubmit = (e) => {
    e.preventDefault()
    if (saving) return
    amount.blur()
    const target_count = Number(amount.value)
    if (!Number.isInteger(target_count) || target_count < 0) {
      toast('Enter a whole number target.')
      return
    }
    saving = true
    raise.disabled = true
    run(async () => {
      try {
        const result = await api('/admin/target', 'PUT', { target_count })
        let s = await api('/admin/stats')
        for (
          let i = 0;
          result.webhook === 'queued' &&
          !deliverySettled(s.last_webhook_delivery, result.delivery_id) &&
          i < 30;
          i++
        ) {
          await new Promise((resolve) => setTimeout(resolve, 500))
          s = await api('/admin/stats')
        }
        update(s)
        const latest = s.last_webhook_delivery
        const label =
          result.webhook === 'unchanged'
            ? 'No webhook needed'
            : deliverySettled(latest, result.delivery_id)
              ? 'Webhook ' + webhookStatus(latest).toLowerCase()
              : 'Webhook queued'
        toast(`Target saved. ${label}.`, 5000)
      } finally {
        saving = false
        raise.disabled = false
        amount.oninput()
      }
    })
  }
  for (const id of ['import', 'tag']) {
    const form = $('#' + id)
    form.onsubmit = (e) => {
      e.preventDefault()
      const body = Object.fromEntries(new FormData(form))
      if (id === 'tag')
        body.slug = body.name
          .toLowerCase()
          .replace(/[^a-z0-9]+/g, '-')
          .replace(/^-|-$/g, '')
      const button = $('button', form),
        output = $('output', form)
      run(async () => {
        button.disabled = true
        output.textContent = 'Working…'
        try {
          const res = await api(id === 'tag' ? '/admin/tags' : '/admin/articles', 'POST', body)
          output.textContent = res.backfill
            ? `Added to ${res.backfill.auto_attached} articles. ${res.backfill.queued} queued for review.`
            : (res.created ? 'Added ' : 'Already saved. ') + res.title
          form.reset()
          update(await api('/admin/stats'))
          if (res.created) library()
        } catch (e) {
          output.textContent = ''
          throw e
        } finally {
          button.disabled = false
        }
      })
    }
  }
  library()
}

function library() {
  const box = $('#library'),
    list = document.createElement('div')
  box.replaceChildren(list)
  box.scrollTop = 0
  let items = [],
    cursor = null,
    busy = false,
    more = true,
    prev = '',
    scheduled = false
  const fetchPage = async () => {
    if (busy || !more || !list.isConnected) return
    busy = true
    try {
      const data = await api('/admin/articles?limit=100' + (cursor ? '&cursor=' + cursor : ''))
      items.push(...data.items)
      cursor = data.next_cursor
      more = cursor != null
      list.style.height = items.length * rowHeight + 'px'
      if (!items.length) list.textContent = 'No articles yet.'
    } finally {
      busy = false
    }
    draw()
  }
  function draw() {
    scheduled = false
    if (!list.isConnected) return
    const [first, end] = visibleRange(box.scrollTop, box.clientHeight, items.length)
    if (prev !== first + ':' + end) {
      prev = first + ':' + end
      list.innerHTML = items
        .slice(first, end)
        .map(
          (
            a,
            i,
          ) => `<button data-id="${a.id}" style="height:${rowHeight}px;transform:translateY(${(first + i) * rowHeight}px)">
        <small>${esc(a.source_domain)} · ${a.reading_minutes} min</small>
        <b>${esc(a.title)}</b></button>`,
        )
        .join('')
    }
    if (more && !busy && end + 25 >= items.length) run(fetchPage)
  }
  box.onscroll = () => {
    if (!scheduled) requestAnimationFrame(draw)
    scheduled = true
  }
  run(fetchPage)
}
