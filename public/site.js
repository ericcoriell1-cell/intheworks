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

// Town picker (front page, map, calendar). "All towns" or any mix of towns. The choice is
// remembered in this browser, so picking your town once carries over to the other pages.
window.itwTowns = (function () {
  var bars = [].slice.call(document.querySelectorAll('.townpick'));
  var subs = [], sel = null; // null = all towns
  if (!bars.length) return { get: function () { return []; }, set: function () {}, on: function () {} };
  var key = 'itw-towns-' + bars[0].dataset.market;
  var all = [].slice.call(bars[0].querySelectorAll('input[value]')).map(function (b) { return b.value; }).filter(Boolean);
  var names = {};
  bars[0].querySelectorAll('input[data-name]').forEach(function (b) { names[b.value] = b.dataset.name; });
  var paint = function () {
    bars.forEach(function (bar) {
      bar.querySelectorAll('input').forEach(function (b) {
        b.checked = b.value ? !!(sel && sel.indexOf(b.value) > -1) : !sel;
      });
      bar.querySelector('.tp-sum').textContent = !sel ? 'All towns'
        : sel.length <= 2 ? sel.map(function (t) { return names[t]; }).join(', ') : sel.length + ' towns';
    });
  };
  var set = function (list, quiet) {
    list = (list || []).filter(function (t) { return all.indexOf(t) > -1; });
    sel = list.length && list.length < all.length ? list : null;
    try { sel ? localStorage.setItem(key, sel.join(',')) : localStorage.removeItem(key); } catch (e) { /* private mode */ }
    paint();
    if (!quiet) subs.forEach(function (fn) { fn(sel ? sel.slice() : []); });
  };
  bars.forEach(function (bar) {
    bar.addEventListener('change', function (e) {
      var t = e.target.value;
      if (!t) return set([]);
      if (!sel) return set([t]); // from "All towns", a tick means "just this town"
      var i = sel.indexOf(t);
      set(i > -1 ? sel.filter(function (x) { return x !== t; }) : sel.concat(t));
    });
  });
  // Close the dropdown on an outside click or Escape
  document.addEventListener('click', function (e) { bars.forEach(function (b) { if (!b.contains(e.target)) b.open = false; }); });
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape') bars.forEach(function (b) { b.open = false; }); });
  try { var saved = localStorage.getItem(key); if (saved) set(saved.split(','), true); } catch (e) { /* private mode */ }
  return {
    get: function () { return sel ? sel.slice() : []; },          // [] = all towns
    set: function (list) { set(list); },
    on: function (fn) { subs.push(fn); }
  };
})();

// Front page: show the first few items for the chosen towns
(function () {
  var lists = [].slice.call(document.querySelectorAll('main ul[data-limit]'));
  if (!lists.length || !document.querySelector('.front-towns')) return;
  var apply = function (towns) {
    lists.forEach(function (ul) {
      var n = Number(ul.dataset.limit), shown = 0;
      ul.querySelectorAll('li[data-town]').forEach(function (li) {
        var ok = !towns.length || towns.indexOf(li.dataset.town) > -1;
        li.hidden = !(ok && shown < n);
        if (!li.hidden) shown++;
      });
      var none = ul.querySelector('li.tp-none');
      if (!shown && ul.querySelector('li[data-town]')) {
        if (!none) { none = document.createElement('li'); none.className = 'none tp-none'; ul.appendChild(none); }
        none.textContent = 'Nothing here for the towns you picked right now.';
        none.hidden = false;
      } else if (none) none.hidden = true;
    });
  };
  window.itwTowns.on(apply);
  apply(window.itwTowns.get());
})();
