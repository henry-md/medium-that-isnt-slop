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

