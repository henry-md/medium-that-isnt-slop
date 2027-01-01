// The query overrides the saved preview, including an explicit empty value.
export function tabIconSet(search, storage) {
  const choice = new URLSearchParams(search).get('tabicons') ?? storage.tabIcons
  return ['1', '2', '3', '4'].includes(choice) ? choice : ''
}

// Interior marks reverse against a solid selection.
const bookshelf = {
  Read: `<rect x="2" y="5" width="4" height="15" rx="1"/>
    <rect x="8.75" y="3" width="4" height="17" rx="1"/>
    <rect x="15.6" y="5.5" width="4" height="15" rx="1" transform="rotate(-13 15.6 5.5)"/>`,
  Recent: `<circle cx="12" cy="12" r="9.25"/>
    <path class="detail" d="M12 6.5V12l4 2.5M12 4v.25M4 12h.25M19.75 12H20M12 19.75V20"/>`,
  Chat: `<path d="M6 3.75h12a4 4 0 0 1 4 4v6a4 4 0 0 1-4 4h-7.5L5 21.25v-3.6a4 4 0 0 1-3-3.9v-6a4 4 0 0 1 4-4Z"/>
    <path class="detail" d="M7 9h10M7 12.75h6"/>`,
  Profile: `<rect x="3.5" y="2.75" width="17" height="18.5" rx="4.5"/>
    <path class="detail" d="M15 9a3 3 0 1 1-6 0 3 3 0 1 1 6 0ZM6.75 17.5c.75-4.5 9.75-4.5 10.5 0"/>`,
}

const symbols = {
  Read: `<path d="M12 6C9.1 3.7 5.2 3.4 1.75 4.8v14.1C5.2 17.5 9.1 17.8 12 20.1c2.9-2.3 6.8-2.6 10.25-1.2V4.8C18.8 3.4 14.9 3.7 12 6Z"/>
    <path class="detail" d="M12 6v14.1"/>`,
  Recent: `<circle cx="12" cy="12" r="9.6"/>
    <path class="detail" d="M12 6v6h4.75"/>`,
  Chat: `<path d="M10 3C5.4 3 1.75 5.9 1.75 9.6c0 2.1 1.1 3.9 3 5.1l-1.1 3.6 4.6-2.25C13.7 17 18.3 13.8 18.3 9.6 18.3 5.9 14.6 3 10 3Z"/>
    <path class="line" d="M21 10.8c2.3 2.4 1.7 5.7-1.1 7.5l.8 3-3.9-1.95c-2.3.35-4.3.1-5.7-.45"/>`,
  Profile: `<circle cx="12" cy="12" r="9.6"/>
    <path class="detail" d="M15.65 9.25a3.25 3.25 0 1 1-6.5 0 3.25 3.25 0 1 1 6.5 0ZM5.25 18.75c1.3-5.9 12.2-5.9 13.5 0"/>`,
}

const rounded = {
  Read: `<g transform="rotate(-9 12 12)">
    <path d="M19.5 18.75A2.25 2.25 0 0 1 17.25 21h-10a3 3 0 0 1-3-3V6.5A3.5 3.5 0 0 1 7.75 3H17a2.5 2.5 0 0 1 2.5 2.5Z"/>
    <path class="detail" d="M5 18q.5-2 3-2h11M10 3v7l2.5-1.75L15 10V3"/></g>`,
  Recent: `<circle cx="12" cy="13" r="8.25"/>
    <path class="detail" d="M12 9v4l2.75 1.75"/>
    <path class="line" d="M3.25 5 6 2.75m12 0L20.75 5M6.5 19.5 5.25 21m12.25-1.5 1.25 1.5"/>`,
  Chat: `<path d="M12 2.75c-6.4 0-10 3.1-10 8.6 0 3 1.1 5.05 3.4 6.75l-.5 2.3q-.25 1.6 1.35.95L10 19.8c7.7.6 12-2.5 12-8.45 0-5.5-3.6-8.6-10-8.6Z"/>
    <path class="detail" d="M8 11.25q4 5.75 8 0"/>`,
  Profile: `<circle cx="12" cy="7.75" r="4.75"/>
    <path d="M12 15.75c-5 0-8.5 1.75-8.5 4q0 1.75 8.5 1.75t8.5-1.75c0-2.25-3.5-4-8.5-4Z"/>`,
}

const pill = {
  Read: `<path d="M6 3h12a2.5 2.5 0 0 1 2.5 2.5v13A2.5 2.5 0 0 1 18 21H6a2.5 2.5 0 0 1-2.5-2.5v-13A2.5 2.5 0 0 1 6 3ZM8 3v18m4-13h4.5m-4.5 4h3"/>`,
  Recent: `<path d="M2.75 10A9.25 9.25 0 1 1 5 18m-2.25-13v5H8m4-3v5l3.5 2.25"/>`,
  Chat: `<path d="M4.5 16.25A7.3 7.3 0 0 1 2 10.8C2 6.4 6.5 3 12 3s10 3.4 10 7.8-4.5 7.9-10 7.9q-1 0-2.25-.2l-5.9 2.6Z"/>
    <path stroke-width="2.65" d="M7.5 11h.01M12 11h.01M16.5 11h.01"/>`,
  Profile: `<circle cx="12" cy="7.25" r="4.25"/>
    <path d="M4 20.5v-1.25C4 16.5 7.6 14.5 12 14.5s8 2 8 4.75v1.25Z"/>`,
}

const sets = { 1: bookshelf, 2: symbols, 3: rounded, 4: pill }

export function tabIcon(set, name) {
  return `<svg aria-hidden="true" viewBox="0 0 24 24">${sets[set][name]}</svg>`
}
