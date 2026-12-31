import { account, api, server, production, session } from './config.js'
import { run } from './ui.js'

function switchAccount(token) {
  for (const key of ['current', 'current-scroll', 'current-reason', 'token', 'google']) {
    localStorage.removeItem(account + key)
  }
  if (token) {
    session.token = token
    localStorage.setItem(account + 'google', '1')
  }
  location.reload()
}

export async function googleAccount(parent) {
  const plugin = window.Capacitor?.Plugins?.ReaderGoogle
  if (!plugin || server !== production) return
  const linked = !!session.token && localStorage.getItem(account + 'google') === '1'
  const slot = document.createElement('div')
  parent.prepend(slot)
  if (!linked) {
    const state = await api('/auth/google').catch(() => null)
    if (!state?.enabled || !slot.isConnected) return
  }
  const button = document.createElement('button')
  button.className = 'google-account'
  button.textContent = linked ? 'Sign out of Google' : 'Sign in with Google'
  slot.append(button)
  button.onclick = () => {
    if (button.disabled) return
    button.disabled = true
    run(async () => {
      if (linked) {
        await api('/auth/google/logout', 'POST').catch((error) => {
          if (error.status !== 401) throw error
        })
        try { await plugin.signOut() } finally { switchAccount(null) }
      } else {
        const result = await plugin.signIn()
        if (!result.device_token) throw new Error('Google sign-in didn’t finish.')
        switchAccount(result.device_token)
      }
    }).finally(() => { button.disabled = false })
  }
}
