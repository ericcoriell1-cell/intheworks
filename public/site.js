// Footer year
const yr = document.getElementById('yr');
if (yr) yr.textContent = new Date().getFullYear();

// Locations menu: close when clicking elsewhere or pressing Escape
const menus = document.querySelectorAll('details.menu');
document.addEventListener('click', e => {
  for (const m of menus) if (!m.contains(e.target)) m.open = false;
});
document.addEventListener('keydown', e => {
  if (e.key === 'Escape') for (const m of menus) m.open = false;
});

// "Request your city" form
const form = document.getElementById('reqform');
if (form) {
  const params = new URLSearchParams(location.search);
  const PRESETS = {
    'jeffersonville': { city: 'Jeffersonville', state: 'IN' },
    'southern-indiana': { city: 'Jeffersonville', state: 'IN' }
  };
  const preset = PRESETS[params.get('location')];
  if (preset) {
    form.city.value = preset.city;
    form.state.value = preset.state;
    form.querySelector('#rq-loc').value = params.get('location');
  }
  const msg = document.getElementById('rq-msg');

  form.addEventListener('submit', async ev => {
    ev.preventDefault();
    const btn = form.querySelector('button');
    btn.disabled = true;
    msg.textContent = 'Sending…';
    try {
      const res = await fetch(form.action, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'Accept': 'application/json' },
        body: JSON.stringify(Object.fromEntries(new FormData(form)))
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.ok) throw new Error(data.error || 'Something went wrong.');
      location.href = '/?requested=' + encodeURIComponent(data.city || '1');
      return;
    } catch (err) {
      msg.textContent = `${err.message} You can also email hello@intheworksnews.com.`;
    } finally {
      btn.disabled = false;
    }
  });
}

// Thank-you note on the home page after a city request
{
  const city = new URLSearchParams(location.search).get('requested');
  const main = document.querySelector('main');
  if (city && main) {
    const note = document.createElement('div');
    note.className = 'thanks';
    note.setAttribute('role', 'status');
    note.textContent = city === '1'
      ? "Thanks! Your request is in. We'll email you if we launch near you."
      : `Thanks! Your vote for ${city.slice(0, 80)} is in. We'll email you if we launch near you.`;
    main.prepend(note);
    history.replaceState(null, '', location.pathname + location.hash);
  }
}

// "Add to calendar" menus: only one open at a time; close on outside click or Escape
document.addEventListener('click', e => {
  document.querySelectorAll('details.addcal[open]').forEach(d => { if (!d.contains(e.target)) d.open = false; });
});
document.addEventListener('keydown', e => {
  if (e.key === 'Escape') document.querySelectorAll('details.addcal[open]').forEach(d => d.open = false);
});

// Front page "Coming up": hide days that have passed since the last build
(function () {
  var t = new Date(), today = t.getFullYear() + '-' + String(t.getMonth() + 1).padStart(2, '0') + '-' + String(t.getDate()).padStart(2, '0');
  document.querySelectorAll('.soon li[data-date]').forEach(function (li) { if (li.dataset.date < today) li.remove(); });
})();
