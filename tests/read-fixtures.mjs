import { createServer } from 'node:http'
import { readFile } from 'node:fs/promises'
import { extname } from 'node:path'

// Original illustrations, drawn wide enough for both the reader and square crops.
const repeat = (n, draw) => Array.from({ length: n }, (_, i) => draw(i)).join('')
const scenes = {
  lake: `<defs>
    <linearGradient id="sky" x2="0" y2="1"><stop stop-color="#83b7b8"/><stop offset=".58" stop-color="#ffe1ad"/></linearGradient>
    <path id="pine" d="M0 -52L-11 -20H-6L-15 0H15L6 -20H11Z"/></defs>
    <path fill="url(#sky)" d="M0 0H600V300H0Z"/>
    <circle cx="355" cy="103" r="39" fill="#fff8c9"/>
    <path fill="#7e9f9e" d="M0 126L117 58 203 120 264 63 344 144 455 89 600 150V210H0Z"/>
    <path fill="#ffefd3" d="M214 110L264 63 310 110 263 84 248 107 249 92Z"/>
    <path fill="#3e7676" d="M0 56Q254 108 332 198H0ZM600 43Q421 102 320 198H600Z"/>
    <path fill="#85b5ac" d="M0 190H600V300H0Z"/>
    <path fill="#1d5458" d="M0 90L293 190H0ZM600 114L370 190H600Z"/>
    ${repeat(38, i => `<path stroke="${i%2 ? '#c9d8b7' : '#589492'}" stroke-width="2" d="M${i*83%565} ${194+i*31%105}h${8+i*13%35}"/>`)}
    <path fill="#fbe6b5" d="M345 192H366L365 195H331L363 198H339L357 201H321L355 204H368L343 206Z"/>
    <path fill="#133e42" d="M0 176L265 247 306 300H0ZM600 163L366 284 306 300H600Z"/>
    ${repeat(60, i => {
      const x = i * 10
      return Math.abs(x-310) < 88 ? '' : `<use href="#pine" transform="translate(${x} ${302-Math.abs(x-310)*.39}) scale(${.7+i*13%9/6})" fill="#113d40"/>`
    })}
    <path stroke="#254e4e" fill="none" stroke-width="2" d="M284 46q6 -1 10 5q3 -6 10 -7M316 33q4 -1 7 3q3 -5 7 -5"/> `,
  arches: `<rect width="600" height="300" fill="#e69a6c"/>
    <path fill="#f9d69a" d="M0 0H600L155 188Z"/>
    <path fill="#ad4a32" d="M204 300V156a96 96 0 0 1 192 0V300Z"/>
    <path fill="#f5bd7b" d="M240 300V150A78 78 0 0 1 396 150V300Z"/>
    <path fill="#402239" d="M285 300V200a51 51 0 1 1 102 0V300Z"/>
    <path fill="#7e3030" d="M0 230L600 300H0Z"/>
    ${repeat(5, i => `<path fill="#ffdd9d" d="M${320-i*18} ${248+i*12}h90l-16 4h-90Z"/>`)}`,
  moth: `<rect width="600" height="300" fill="#182e43"/>
    ${repeat(72, i => `<circle cx="${i*173%598}" cy="${i*59%295}" r="${i%3+1}" fill="#a7ccc1"/>`)}
    <g transform="translate(300 155) rotate(-18)">
    ${[1,-1].map(d => `<g transform="scale(${d} 1)">
    <path fill="#70b6ad" d="M3 0Q120 -15 66 74L79 126Q11 95 3 0"/>
    <path fill="#f3d48b" d="M0 -16Q57 -95 143 -79Q110 -7 0 18Z"/>
    <path fill="#c26541" d="M18 -11Q68 -72 126 -68L87 -36Z"/>
    <circle cx="63" cy="-23" r="14" fill="#192638"/><circle cx="65" cy="-25" r="6" fill="white"/>
    <circle cx="44" cy="38" r="12" fill="#184754"/><circle cx="44" cy="38" r="5" fill="#ebae72"/>
    <path stroke="#ffe7bd" stroke-width="3" fill="none" d="M0 -20Q15 -72 29 -72"/></g>`).join('')}
    <ellipse ry="47" rx="9" fill="#ffedd0"/></g>`,
  plane: `<rect width="600" height="300" fill="#5996bd"/>
    <g fill="#c8deeb"><circle cx="176" cy="274" r="84"/><circle cx="290" cy="295" r="65"/><circle cx="440" cy="18" r="58"/></g>
    <path fill="none" stroke="white" stroke-width="4" stroke-dasharray="10 10" d="M80 268Q151 273 236 189"/>
    <path fill="#fff9eb" d="M175 114L419 53 323 246 262 163Z"/>
    <path fill="#b8c5c9" d="M419 53L251 156 249 221 280 180Z"/>
    <path fill="#244764" d="M249 221L280 180 299 200Z"/>`,
  stacks: `<rect width="600" height="300" fill="#f0d6a0"/><circle fill="#d96c46" cx="231" cy="75" r="52"/>
    <g transform="translate(300 237) rotate(-9)">
    ${['#244b52','#b54d38','#66968b','#392f43'].map((color,i) =>
      `<g transform="translate(${i%2*24-120} ${-i*39})"><rect rx="12" width="212" height="39" fill="${color}"/>
      <rect x="23" y="6" rx="9" width="186" height="27" fill="#fff0c9"/>
      <path stroke="#d2af85" d="M40 14H209M60 21H209M35 27H209"/></g>`).join('')}</g>`,
}

const stories = [
  ['The disappearing sound of a frozen lake', 'On the first cold night of December, I took a microphone down to the shore and waited for the ice to sing.', 'Nora Webb', 'fieldnotes.org', 'lake'],
  ['A city built for shade', 'Walk through the old quarter of Seville at noon and you can cross six streets without stepping into the sun.', 'Luis Ortega', 'passage.es', 'arches'],
  ['How moths find the moon', 'For a century we blamed the moon. Then two biologists brought high-speed cameras into a Costa Rican forest.', 'Mira Chen', 'insectlab.org', 'moth'],
  ['The last letter home', 'When my father moved house, we found a stack of blue envelopes tied with a length of kitchen string.', 'Eli Reed', 'postscript.net', 'plane'],
  ['Who gets to write in the margins?', 'A pencilled note in a library book led me to the woman who had borrowed it forty years before.', 'Anna Bell', 'folio.press', 'stacks'],
  ['What the map leaves out', 'Every map of the town has the same blank space where the old mill used to be. I asked a surveyor why.', 'Sam Brooks', 'atlas.city', null],
  ['The second life of a street sign', 'The letters on the corner of Nassau and Pine came from a shop that once made brass plates for steamships.', 'Clara Ito', 'type.today', ''],
  ['A better way to draw a river', 'On a satellite photograph, the river is a tangle of silver threads. On a road map it is a single blue line.', 'June Moss', 'contours.org', 'missing'],
  ['Why the tiniest decisions about letter spacing on train station signs matter most when your train is leaving from the far end of the platform', 'With five minutes to make a connection, I kept misreading the same departure board. '.repeat(12), 'Remy Vale', 'platform.city', 'arches'],
  ['Against perfect symmetry', 'A potter showed me what happens when you move the handle of a cup half an inch to the left.', 'Aya Park', 'studio.co', 'stacks'],
  ['The shape of a good footnote', 'My favorite part of the book begins a few millimeters below the last line of type.', 'Max Tan', 'folio.press', 'plane'],
  ['A field guide to silence', 'At dawn the recorder picked up a faint hum from the next valley.', 'Ben Hart', 'fieldnotes.org', 'lake'],
  ['The way a wing folds', 'The wing has more joints than I expected.', 'Eva Park', 'insectlab.org', 'moth'],
  ['After the post office closed', 'The old sorting room is now a place to dance.', 'Sol Day', 'atlas.city', 'arches'],
  ['A shelf of borrowed books', 'Each of these books comes with a story about a friend.', 'Kit Hall', 'folio.press', 'stacks'],
  ['Flying by feel', 'I can still fold the glider my brother taught me to make.', 'Milo Park', 'postscript.net', 'plane'],
  ['Two miles upstream', 'The path stops at the water.', 'Ivy Shaw', 'atlas.city', 'lake'],
  ['Finding the night shift', 'We set up a lamp on a white sheet outside the cabin.', 'Leo Diaz', 'insectlab.org', 'moth'],
  ['The work of translation', 'Some words arrive a few years late.', 'Jo Grey', 'folio.press', 'stacks'],
  ['Notes from the courtyard', 'The stone stays warm for hours after sunset.', 'Ora Lee', 'passage.es', 'arches'],
]
// Served in reverse order so sorting by count alone also gets the tie wrong.
const names = ['Science','Culture','Nature','Cities','Art','Travel','Books','Design','History','Music','Food','Tech','Space','Film']
const counts = [13,12,11,10,9,8,7,6,5,5,4,3,2,1]

export function createFixture(tagCount = 14, size = stories.length) {
  const tags = names.slice(0, tagCount).map(name => ({ name, slug: name.toLowerCase() }))
  const articles = Array.from({ length: size }, (_, i) => {
    const [title, snippet, author, source_domain, art] = stories[i % stories.length]
    const assigned = tags.filter(({ slug }, j) =>
      slug === 'design' ? i % 20 >= 5 && i % 20 <= 10 : (i + j * 7) % 20 < counts[j])
    return {
      id: size - i, title, author, source_domain, snippet, url: 'https://' + source_domain + '/' + i,
      image_url: art && '/illustrations/' + art + '.svg', reading_minutes: 4 + (i + 3) % 6,
      tags: assigned.map(t => t.slug), tag_names: assigned.map(t => t.name),
    }
  })
  // An icon is present in the scraped data but must never be requested.
  articles[6].image_url = '/illustrations/favicon.png'
  // Exercise older servers too.
  articles[6].excerpt = articles[6].snippet
  delete articles[6].snippet
  delete articles[17].snippet
  const detail = a => a && { ...a, highlights: [], content_html: `<p>${a.snippet || a.excerpt || a.title}</p>` }
  const requests = []
  const server = createServer(async (req, res) => {
    const { pathname, searchParams } = new URL(req.url, 'http://localhost')
    const send = (type, body) => res.writeHead(200, { 'Content-Type': type }).end(body)
    const json = value => send('application/json', JSON.stringify(value ?? null))
    const missing = () => res.writeHead(404).end()
    if (pathname.startsWith('/illustrations/')) {
      requests.push({ path: pathname, params: searchParams })
      const scene = scenes[pathname.split('/').pop().split('.')[0]]
      return scene ? send('image/svg+xml', `<svg xmlns="http://www.w3.org/2000/svg" width="900" height="450" viewBox="0 0 600 300">${scene}</svg>`) : missing()
    }
    if (!pathname.startsWith('/api/')) {
      const file = pathname === '/' ? '/index.html' : pathname
      const type = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.woff2': 'font/woff2', '.svg': 'image/svg+xml' }[extname(file)]
      if (!type || !/^(\/fonts|\/fallbacks)?\/[\w-]+\.\w+$/.test(file)) return missing()
      let source = await readFile(new URL('../src' + file, import.meta.url), type === 'font/woff2' ? undefined : 'utf8')
      if (file === '/config.js') source = source.replace(/^export const production = .*$/m, 'export const production = location.origin')
      return send(type, source)
    }
    requests.push({ path: pathname, params: searchParams })
    const tag = searchParams.get('tag')
    const matches = articles.filter(a => !tag || a.tags.includes(tag))
    switch (pathname) {
      case '/api/auth/register': return json({ device_token: 'mock' })
      case '/api/me': return json({ is_admin: false })
      case '/api/collection': return json({ article_count: articles.length })
      case '/api/recently-viewed': return json([])
      case '/api/tags': return json(tags.map(t => ({
        ...t, article_count: articles.filter(a => a.tags.includes(t.slug)).length,
      })).reverse())
      case '/api/articles': {
        const cursor = Number(searchParams.get('cursor')) || Infinity
        const limit = Number(searchParams.get('limit')) || 50
        const available = matches.filter(a => a.id < cursor)
        const items = available.slice(0, limit)
        return json({ items, next_cursor: available.length > limit ? items.at(-1).id : null })
      }
      case '/api/next': {
        const skip = searchParams.getAll('skip_id').map(Number)
        return json(detail(matches.find(a => a.id !== Number(searchParams.get('after_article_id')) && !skip.includes(a.id))))
      }
      default: {
        const index = articles.findIndex(a => pathname === '/api/articles/' + a.id)
        if (index < 0) return missing()
        if (req.method === 'DELETE') {
          articles.splice(index, 1)
          return json({ article_count: articles.length })
        }
        return json(detail(articles[index]))
      }
    }
  })
  return { articles, requests, server }
}

export async function fixture(tagCount, size) {
  const mock = createFixture(tagCount, size)
  const { server } = mock
  await new Promise((resolve, reject) => {
    server.once('error', reject)
    server.listen(0, '127.0.0.1', resolve)
  })
  return { ...mock, origin: 'http://127.0.0.1:' + server.address().port }
}
