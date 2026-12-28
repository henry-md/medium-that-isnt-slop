#!/usr/bin/env node
/**
 * Local mock API + static UI for swipe/reader UX checks (no Postgres required).
 * Serves src/ on :4173 and /api/* with a tiny in-memory library.
 */
import http from 'node:http'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const root = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', 'src')
const port = Number(process.env.PORT || 4173)

const body = (title, paras) => {
  const html = paras.map((p) => `<p>${p}</p>`).join('')
  const text = paras.join('\n') + '\n'
  return { content_html: html, content_text: text, word_count: text.split(/\s+/).length }
}

const articles = [
  {
    id: 1,
    title: 'Why Interfaces Matter',
    url: 'https://example.com/interfaces',
    source_domain: 'example.com',
    author: 'Ada Example',
    image_url: '',
    reading_minutes: 4,
    tags: ['design', 'programming'],
    reason: 'Picked by Grok: matches your design preference',
    reaction: null,
    highlights: [],
    ...body('Why Interfaces Matter', [
      'Good interfaces disappear while you work.',
      'Swipe right should feel instant, with no blank frame between stories.',
      'Vertical scrolling continues the piece without fighting the next-article gesture.',
      'Code looks like <code>const x = 1</code> inline, and blocks stay readable.',
      '<pre><code>function next(id) {\n  return fetch("/api/next?after_article_id=" + id)\n}</code></pre>',
      'Empty shells and credit lines should never pad the top of the article.',
      ...Array.from({ length: 12 }, (_, i) => `Continuing paragraph ${i + 1} keeps enough height to scroll.`),
    ]),
  },
  {
    id: 2,
    title: 'Networks Without Mystique',
    url: 'https://example.com/networks',
    source_domain: 'example.com',
    author: 'Grace Packet',
    image_url: '',
    reading_minutes: 5,
    tags: ['networking', 'computer-science'],
    reason: 'Picked by Grok: networking follow-up',
    reaction: null,
    highlights: [],
    ...body('Networks Without Mystique', [
      'Packets are just polite envelopes.',
      'Prefetch should land a different article than the one you are reading.',
      ...Array.from({ length: 14 }, (_, i) => `Network aside ${i + 1} for scroll depth.`),
    ]),
  },
  {
    id: 3,
    title: 'A Quiet Theory of Taste',
    url: 'https://example.com/taste',
    source_domain: 'example.com',
    author: 'Iris Signal',
    image_url: '',
    reading_minutes: 3,
    tags: ['culture'],
    reason: 'Similar to things you liked',
    reaction: null,
    highlights: [],
    ...body('A Quiet Theory of Taste', [
      'Taste is a slow averaging of attention.',
      'Relaunch should restore the same story and scroll depth.',
      ...Array.from({ length: 10 }, (_, i) => `Taste note ${i + 1}.`),
    ]),
  },
]

// Fix accidental HTML in paragraphs from template above
articles[0].content_html = articles[0].content_html
  .replace(
    'Code looks like &lt;code&gt;const x = 1&lt;/code&gt; inline, and blocks stay readable.',
    'Code looks like <code>const x = 1</code> inline, and blocks stay readable.',
  )
  .replace(
    '&lt;pre&gt;&lt;code&gt;function next(id) {\n  return fetch("/api/next?after_article_id=" + id)\n}&lt;/code&gt;&lt;/pre&gt;',
    '<pre><code>function next(id) {\n  return fetch("/api/next?after_article_id=" + id)\n}</code></pre>',
  )

// Rebuild article 0 body cleanly without escaping issues
{
  const paras = [
    'Good interfaces disappear while you work.',
    'Swipe right should feel instant, with no blank frame between stories.',
    'Vertical scrolling continues the piece without fighting the next-article gesture.',
    'Code looks like <code>const x = 1</code> inline, and blocks stay readable.',
  ]
  const pre = '<pre><code>function next(id) {\n  return fetch("/api/next?after_article_id=" + id)\n}</code></pre>'
  const rest = Array.from(
    { length: 12 },
    (_, i) => `<p>Continuing paragraph ${i + 1} keeps enough height to scroll.</p>`,
  )
  // Match the backend clean() convention: block tails carry a newline so browser
  // textContent equals content_text (otherwise the reader falls back to plain text).
  articles[0].content_html =
    paras.map((p) => `<p>${p}</p>\n`).join('') +
    pre +
    '\n<p>Empty shells and credit lines should never pad the top of the article.</p>\n' +
    rest.map((p) => p + '\n').join('')
  articles[0].content_text = articles[0].content_html.replace(/<[^>]+>/g, '')
}

const views = new Map()
const queue = [1, 2, 3]
let token = 'harness-token'

function json(res, status, data) {
  const body = JSON.stringify(data)
  res.writeHead(status, {
    'Content-Type': 'application/json',
    'Access-Control-Allow-Origin': '*',
    'Access-Control-Allow-Headers': 'Authorization, Content-Type',
    'Access-Control-Allow-Methods': 'GET,POST,PUT,PATCH,DELETE,OPTIONS',
  })
  res.end(body)
}

function card(a) {
  return {
    id: a.id,
    title: a.title,
    url: a.url,
    source_domain: a.source_domain,
    author: a.author,
    image_url: a.image_url,
    published_at: null,
    reading_minutes: a.reading_minutes,
    word_count: a.word_count,
    tag_status: 'tagged',
    tags: a.tags,
    reason: a.reason,
    reaction: a.reaction,
    highlights: a.highlights,
    excerpt: a.content_text.slice(0, 120),
    content_html: a.content_html,
    content_text: a.content_text,
  }
}

function nextAfter(after) {
  const start = after ? queue.indexOf(Number(after)) + 1 : 0
  for (let i = Math.max(0, start); i < queue.length; i++) {
    const id = queue[i]
    if (!views.has(id) || after) {
      const a = articles.find((x) => x.id === id)
      if (a && a.id !== Number(after)) return card(a)
    }
  }
  // fallback: first unseen
  for (const id of queue) {
    if (!views.has(id) && id !== Number(after)) return card(articles.find((x) => x.id === id))
  }
  // cycle to a different article than current for harness demos
  const other = articles.find((a) => a.id !== Number(after))
  return other ? card(other) : null
}

const mime = {
  '.html': 'text/html',
  '.js': 'text/javascript',
  '.css': 'text/css',
  '.json': 'application/json',
  '.svg': 'image/svg+xml',
}

const server = http.createServer(async (req, res) => {
  if (req.method === 'OPTIONS') return json(res, 204, {})
  const url = new URL(req.url, 'http://127.0.0.1')

  if (url.pathname === '/healthz') return json(res, 200, { ok: true })

  if (url.pathname.startsWith('/api/')) {
    const p = url.pathname.slice(4)
    if (p === '/auth/register' && req.method === 'POST') {
      return json(res, 200, { device_token: token, user_id: 1 })
    }
    if (p === '/me' && req.method === 'GET') {
      return json(res, 200, {
        id: 1,
        display_name: 'Harness',
        is_admin: false,
        preferences_text: 'design and networks',
        likes_count: 0,
        highlights_count: 0,
      })
    }
    if (p === '/me' && req.method === 'PATCH') return json(res, 200, { ok: true })
    if (p === '/me/liked-tags') return json(res, 200, [])
    if (p === '/tags') return json(res, 200, [])
    if (p === '/collection') return json(res, 200, { article_count: articles.length })
    if (p === '/articles') return json(res, 200, { items: articles.map(card), next_cursor: null })
    if (p === '/next') return json(res, 200, nextAfter(url.searchParams.get('after_article_id')))
    if (p === '/recently-viewed') {
      const ids = [...views.keys()].reverse()
      return json(
        res,
        200,
        ids.map((id) => {
          const a = articles.find((x) => x.id === id)
          return {
            id: a.id,
            title: a.title,
            source_domain: a.source_domain,
            reading_minutes: a.reading_minutes,
            image_url: a.image_url,
          }
        }),
      )
    }
    const art = p.match(/^\/articles\/(\d+)$/)
    if (art && req.method === 'GET') {
      const a = articles.find((x) => x.id === Number(art[1]))
      return a ? json(res, 200, card(a)) : json(res, 404, { detail: 'missing' })
    }
    const view = p.match(/^\/articles\/(\d+)\/view$/)
    if (view && req.method === 'POST') {
      const id = Number(view[1])
      views.set(id, Date.now())
      return json(res, 200, { view_count: 1, max_scroll_pct: 0 })
    }
    const reaction = p.match(/^\/articles\/(\d+)\/reaction$/)
    if (reaction) return json(res, 200, { value: req.method === 'DELETE' ? null : 1 })
    const marks = p.match(/^\/articles\/(\d+)\/highlights$/)
    if (marks) return json(res, 200, [])
    return json(res, 404, { detail: 'not found: ' + p })
  }

  let file = url.pathname === '/' ? '/index.html' : url.pathname
  const full = path.normalize(path.join(root, file))
  if (!full.startsWith(root)) return json(res, 403, { detail: 'denied' })
  fs.readFile(full, (err, data) => {
    if (err) {
      res.writeHead(404)
      return res.end('missing')
    }
    // Point the app at this harness origin.
    if (file === '/config.js') {
      data = Buffer.from(
        String(data).replace(
          /export const production = '[^']+'/,
          `export const production = 'http://127.0.0.1:${port}'`,
        ),
      )
    }
    res.writeHead(200, { 'Content-Type': mime[path.extname(full)] || 'text/plain' })
    res.end(data)
  })
})

server.listen(port, '127.0.0.1', () => {
  console.log(`reader harness on http://127.0.0.1:${port}`)
})
