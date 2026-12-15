// Zoned site script. Self-contained (no dependency on the free site's site.js).
const yr = document.getElementById('yr');
if (yr) yr.textContent = new Date().getFullYear();

// Menu: close on outside click or Escape
const menus = document.querySelectorAll('details.zmenu');
document.addEventListener('click', e => { for (const m of menus) if (!m.contains(e.target)) m.open = false; });
document.addEventListener('keydown', e => { if (e.key === 'Escape') for (const m of menus) m.open = false; });

// Pricing: yearly / monthly toggle
const bill = document.querySelectorAll('.zbill button');
const prices = document.querySelector('.zprices');
for (const b of bill) {
  b.addEventListener('click', () => {
    for (const o of bill) o.setAttribute('aria-pressed', String(o === b));
    if (prices) prices.classList.toggle('y', b.dataset.bill === 'y');
  });
}
