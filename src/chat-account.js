import { api } from './config.js'
import { $, run } from './ui.js'

export async function chatAccount(parent) {
  const box = document.createElement('section')
  box.className = 'chat-account'
  parent.append(box)
  let timer
  const active = () => box.isConnected && !parent.hidden
  function show(state) {
    clearTimeout(timer)
    if (!state.enabled || !active()) return
    box.innerHTML = '<h2>ChatGPT</h2><p role="status"></p><button type="button"></button>'
    const message = $('p', box)
    const button = $('button', box)
    if (state.signed_in) {
      message.textContent = 'Chat uses your ChatGPT account and its usage limits.'
      button.textContent = 'Disconnect ChatGPT'
      button.onclick = () => action(button, async () => show(await api('/chat/account/logout', 'POST')))
      return
    }
    message.textContent = 'Stream replies as they’re written. Until you sign in, chat uses Grok.'
    button.textContent = 'Sign in with ChatGPT'
    button.className = 'primary'
    button.onclick = () => action(button, async () => {
      const result = await api('/chat/account/login', 'POST')
      if (!active()) return
      if (result.signed_in) return show({ enabled: true, signed_in: true })
      if (result.verification_url !== 'https://auth.openai.com/codex/device' || !result.user_code)
        throw new Error('Couldn’t start sign-in. Please try again.')
      box.innerHTML = `<h2>Sign in with ChatGPT</h2>
        <p>Enter this code on OpenAI’s site, then return here. Only use a code you requested.</p>
        <strong class="device-code"></strong>
        <a href="https://auth.openai.com/codex/device" target="_blank" rel="noopener noreferrer">Open OpenAI</a>
        <p role="status">Waiting for approval…</p><button type="button">Cancel</button>`
      $('.device-code', box).textContent = result.user_code
      const cancel = $('button', box)
      cancel.onclick = () => action(cancel, async () => {
        clearTimeout(timer)
        show(await api('/chat/account/logout', 'POST'))
      })
      const check = async () => {
        if (!active() || !cancel.isConnected) return
        try {
          const status = await api('/chat/account')
          if (!cancel.isConnected) return
          if (status.signed_in || !status.pending) return show(status)
        } catch {
          if (cancel.isConnected) $('[role=status]', box).textContent = 'Reconnecting…'
        }
        timer = setTimeout(check, 2500)
      }
      timer = setTimeout(check, 1500)
    })
  }
  function action(button, fn) {
    if (button.disabled) return
    button.disabled = true
    run(fn).finally(() => { button.disabled = false })
  }
  try {
    show(await api('/chat/account'))
  } catch (error) {
    if (active() && error.status === 503) box.textContent = error.message
  }
}
