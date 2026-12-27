// This entry point runs only in a separate simulator build.
localStorage.server = 'http://127.0.0.1:8792'
const { api, session } = await import('./config.js')
const { admin } = await import('./admin.js')
session.token = (await api('/auth/register', 'POST', {})).device_token
const page = document.querySelector('#admin')
document.querySelector('#welcome').hidden = true
page.hidden = false
await admin()
const box = document.querySelector('#library')
const list = box.firstElementChild
const frame = () => new Promise((resolve) => requestAnimationFrame(resolve))
const heading = document.querySelector('h1')
let peak = 0
for (let step = 0; step < 10000 && !list.querySelector('[data-id="1"]'); step++) {
  box.scrollTop = box.scrollHeight
  peak = Math.max(peak, list.childElementCount)
  heading.textContent = 'Paging ' + (parseInt(list.style.height) || 0) / 76
  await frame()
}
const full = !!list.querySelector('[data-id="1"]')
const times = []
for (let i = 0; i < 240; i++) {
  box.scrollTop = box.scrollHeight * (i / 239)
  times.push(await frame())
  peak = Math.max(peak, list.childElementCount)
}
await frame()
const fps = 239000 / (times.at(-1) - times[0])
page.querySelector('.summary').innerHTML =
  `<h2>${full ? '10,000 loaded' : 'Incomplete'}</h2><p>Peak ${peak} rows in DOM</p><p>${fps.toFixed(1)} fps over 240 frames</p>`
heading.textContent = 'Library test'
page.querySelectorAll('details').forEach((el) => el.remove())
