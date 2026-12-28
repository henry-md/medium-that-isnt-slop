import { api } from './config.js'
import { deliverySettled, raiseLabel, webhookStatus } from './admin-logic.js'
import { $, escapeText as esc, loading, run, toast } from './ui.js'

const page = $('#add-controls')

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

export async function addControls(isAdmin) {
  page.innerHTML = loading
  const stats = isAdmin ? await api('/admin/stats') : null
  page.innerHTML = `<form id="import" class="import-url">
    <input type="url" name="url" required placeholder="https://" aria-label="Article URL">
    <button class="primary">Add article</button><output></output></form>
    ${isAdmin ? `<details><summary>Target and stats</summary><section class="summary">
    <h2 id="total"></h2><strong id="target"></strong>
    <form id="goal"><div class="step">
      <button type="button" aria-label="Decrease target">−</button>
      <input id="amount" type="number" inputmode="numeric" required min="0" max="2147483647" aria-label="Target count">
      <button type="button" aria-label="Increase target">+</button>
    </div><button id="raise" class="primary" type="submit">Save target</button></form><div id="stats"></div>
    </section></details>
    <details><summary>Create tag</summary>
      <form id="tag"><input name="name" placeholder="Name" aria-label="Name" required maxlength="100">
      <textarea name="description" placeholder="Description" aria-label="Description" required></textarea>
      <button class="primary">Create tag</button><output></output></form></details>` : ''}`
  const importer = $('#import')
  importer.onsubmit = (event) => {
    event.preventDefault()
    const url = importer.url.value
    const button = $('button', importer)
    const output = $('output', importer)
    run(async () => {
      button.disabled = true
      output.textContent = 'Adding…'
      try {
        const res = await api('/articles', 'POST', { url })
        output.textContent = res.skipped === 'removed_by_user' ? 'You removed this article earlier.' :
          (res.added_to_collection ? 'Added ' : 'Already saved. ') + res.title
        if (res.added_to_collection) {
          document.dispatchEvent(new CustomEvent('collectionchange', { detail: { added: true } }))
        }
        importer.reset()
        if (stats) await run(async () => update(await api('/admin/stats')))
      } catch (error) {
        output.textContent = error.message || 'Couldn’t add the article.'
        throw error
      } finally {
        button.disabled = false
      }
    })
  }
  if (!stats) return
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
  const tag = $('#tag')
  tag.onsubmit = (e) => {
    e.preventDefault()
    const body = Object.fromEntries(new FormData(tag))
    body.slug = body.name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '')
    const button = $('button', tag)
    const output = $('output', tag)
    run(async () => {
      button.disabled = true
      try {
        const res = await api('/admin/tags', 'POST', body)
        output.textContent = `Tagged ${res.backfill.auto_attached} articles. ${res.backfill.queued} queued for review.`
        tag.reset()
        update(await api('/admin/stats'))
      } finally {
        button.disabled = false
      }
    })
  }
}

export async function refreshAddStats() {
  if (!page.hidden && $('#stats')) update(await api('/admin/stats'))
}
