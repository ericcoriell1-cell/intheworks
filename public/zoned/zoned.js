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

// Who-it's-for tabs (all panels stay visible without JS)
for (const box of document.querySelectorAll('[data-ztabs]')) {
  const tabs = [...box.querySelectorAll('[role=tab]')];
  const panels = tabs.map(t => document.getElementById(t.getAttribute('aria-controls')));
  const show = (t, focus) => {
    tabs.forEach((x, i) => {
      const on = x === t;
      x.setAttribute('aria-selected', String(on));
      x.tabIndex = on ? 0 : -1;
      panels[i].hidden = !on;
    });
    if (focus) t.focus();
  };
  tabs.forEach((t, i) => {
    t.addEventListener('click', () => show(t));
    t.addEventListener('keydown', e => {
      const k = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
      if (k) { e.preventDefault(); show(tabs[(i + k + tabs.length) % tabs.length], true); }
      else if (e.key === 'Home') { e.preventDefault(); show(tabs[0], true); }
      else if (e.key === 'End') { e.preventDefault(); show(tabs[tabs.length - 1], true); }
    });
  });
  show(tabs[0]);
}
