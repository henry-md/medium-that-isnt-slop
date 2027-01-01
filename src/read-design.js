// Opt in for this URL, or persist a preview on a simulator with localStorage.readDesign.
const choice = new URLSearchParams(location.search).get('design') ?? localStorage.readDesign
export const design = ['A', 'B', 'C'].includes(choice) ? choice : ''
if (design) document.documentElement.dataset.design = design
