// Production backend on Railway. Override in Profile > Server (e.g. http://<mac-lan-ip>:8787 for local dev).
export const production = 'https://backend-production-cbc05716.up.railway.app'
const fallback = navigator.userAgent.includes('NotSlopSimulator') ? 'http://127.0.0.1:8787' : production
export const server = localStorage.server || fallback
export const account = 'reader:' + server + ':'
export const session = {
  get token() {
    return localStorage.getItem(account + 'token')
  },
  set token(value) {
    localStorage.setItem(account + 'token', value)
  },
}
export async function api(path, method = 'GET', data) {
  const headers = {}
  if (session.token && path !== '/auth/register') headers.Authorization = 'Bearer ' + session.token
  if (data) headers['Content-Type'] = 'application/json'
  let response
  try {
    response = await fetch(server + '/api' + path, {
      method,
      headers,
      body: JSON.stringify(data),
      signal: AbortSignal.timeout(method === 'POST' ? 45000 : 16000),
      redirect: 'error',
      cache: 'no-store',
    })
  } catch {
    throw new Error('Can’t reach the server. Check your connection.')
  }
  if (!response.ok) {
    const { detail } = await response.json().catch(() => ({}))
    const msg = typeof detail === 'string' ? detail : 'Couldn’t complete that request.'
    throw Object.assign(new Error(msg), { status: response.status })
  }
  return response.json()
}

export function articlePage(tag, cursor) {
  const params = new URLSearchParams({ limit: 100 })
  if (cursor) params.set('cursor', cursor)
  if (tag) params.set('tag', tag)
  return api('/articles?' + params)
}
