import { server, session } from './config.js'

// Fetch allows a bearer header. Never send a device credential in the SSE URL.
export async function watchTurn(id, signal, update) {
  const response = await fetch(server + '/api/chat/messages/' + encodeURIComponent(id) + '/stream', {
    headers: { Authorization: 'Bearer ' + session.token, Accept: 'text/event-stream' },
    cache: 'no-store', redirect: 'error', signal,
  })
  if (!response.ok || !response.body?.getReader) return
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = '', partial = ''
  try {
    while (true) {
      const chunk = await reader.read()
      if (chunk.done) return
      buffer += decoder.decode(chunk.value, { stream: true })
      const lines = buffer.split('\n')
      buffer = lines.pop()
      for (const line of lines) {
        if (!line.startsWith('data: ')) continue
        const event = JSON.parse(line.slice(6))
        if (event.done) return true
        if (event.reset) partial = ''
        partial += event.delta
        update({ partial, progress: event.progress, stage: event.stage })
      }
    }
  } finally {
    await reader.cancel().catch(() => {})
  }
}
