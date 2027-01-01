// Pill tab bar: the selected icon sits in a solid capsule.
const pill = {
  Read: '<path d="M6 3h12a2.5 2.5 0 0 1 2.5 2.5v13A2.5 2.5 0 0 1 18 21H6a2.5 2.5 0 0 1-2.5-2.5v-13A2.5 2.5 0 0 1 6 3ZM8 3v18m4-13h4.5m-4.5 4h3"/>',
  Recent: '<path d="M2.75 10A9.25 9.25 0 1 1 5 18m-2.25-13v5H8m4-3v5l3.5 2.25"/>',
  Chat: '<path d="M4.5 16.25A7.3 7.3 0 0 1 2 10.8C2 6.4 6.5 3 12 3s10 3.4 10 7.8-4.5 7.9-10 7.9q-1 0-2.25-.2l-5.9 2.6Z"/><path stroke-width="2.65" d="M7.5 11h.01M12 11h.01M16.5 11h.01"/>',
  Profile: '<circle cx="12" cy="7.25" r="4.25"/><path d="M4 20.5v-1.25C4 16.5 7.6 14.5 12 14.5s8 2 8 4.75v1.25Z"/>',
}

export const tabIcon = (name) =>
  '<svg aria-hidden="true" viewBox="0 0 24 24">' + pill[name] + '</svg>'
