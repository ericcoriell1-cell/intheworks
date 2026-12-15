/* In the Works corridor calendar. Reads /data/<corridor>/calendar.json (shared with the future app).
   The page ships a server-rendered list, so it works without JavaScript; this adds filters, folding of
   repeating events, a month view and the "add to my calendar" feed builder. */
(() => {
  const list = document.getElementById('clist');
  if (!list) return;
  const FEED_BASE = 'https://intheworksnews.com';
  const corridor = (list.dataset.src.match(/\/data\/([a-z0-9-]+)\//) || [])[1];
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const rel = u => String(u || '').replace(/^https:\/\/intheworksnews\.com/, '');
  const pad = n => String(n).padStart(2, '0');
  const iso = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  const parse = s => { const [y, m, d] = s.split('-').map(Number); return new Date(y, m - 1, d); };
  const today = iso(new Date());
  const DOW = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
  const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  const MONTH = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
  const dayLabel = s => { const d = parse(s); return `${DOW[d.getDay()]}, ${MON[d.getMonth()]} ${d.getDate()}`; };
  const shortDay = s => { const d = parse(s); return `${MON[d.getMonth()]} ${d.getDate()}`; };

  const boxes = [...document.querySelectorAll('.cbar .pfilters input')];
  const townSel = document.getElementById('ctown');
  const monthEl = document.getElementById('cmonth');
  const empty = document.getElementById('cempty');
  const viewBtns = [...document.querySelectorAll('.cview button')];

  // Filters live in the URL so a filtered view can be shared: ?cat=meetings,projects&town=lehi&view=month
  const q = new URLSearchParams(location.search);
  if (q.get('cat')) { const on = q.get('cat').split(','); boxes.forEach(b => b.checked = on.includes(b.value)); }
  if (q.get('town') && townSel) townSel.value = q.get('town');
  let view = q.get('view') === 'month' ? 'month' : 'list';
  let month = null; // first day of the month shown in month view
  let picked = null; // day picked in month view

  fetch(list.dataset.src).then(r => r.json()).then(doc => {
    const C = doc.categories;
    const cats = () => boxes.filter(b => b.checked).map(b => b.value);
    const match = i => i.categories.some(c => cats().includes(c)) && (!townSel || !townSel.value || i.town === townSel.value);

    const itemHtml = (i, more) => {
      const tags = i.categories.map(c => `<span class="ctag cc-${c}">${esc(C[c].label)}</span>`).join('') +
        (i.categories.includes('meetings') && !i.confirmed ? '<span class="ctag tbc">Regular schedule</span>' : '');
      const meta = [i.city, i.location].filter(Boolean).map(esc).join(' · ');
      const projs = (i.projects || []).map(p => `<a class="cproj" href="${esc(rel(p.url))}">${esc(p.title)} →</a>`).join('');
      const links = (i.links || []).filter(l => l.label !== 'Project details').map(l => `<a href="${esc(rel(l.url))}">${esc(l.label)}</a>`);
      links.push(addcalHtml(i));
      return `<li class="citem cc-${i.categories[0]}"><span class="ct">${i.all_day ? 'All day' : esc(i.time_text || '')}</span><div>` +
        `<div class="ctags">${tags}</div><h4>${esc(i.title)}</h4><p class="m">${meta}</p>` +
        (i.summary ? `<p>${esc(i.summary)}</p>` : '') + (more ? `<p class="crep">${more}</p>` : '') +
        (projs ? `<p class="cprojs">${projs}</p>` : '') + `<div class="clinks">${links.join(' · ')}</div></div></li>`;
    };

    // One-item "Add to calendar" menu. Mirrors add_links() in tools/corridor_calendar.py.
    const description = i => {
      const p = [];
      if (i.time_text) p.push(i.time_text + '.');
      if (i.summary) p.push(i.summary);
      (i.projects || []).forEach(x => p.push(`Project: ${x.title} ${x.url}`));
      (i.links || []).forEach(l => p.push(`${l.label}: ${l.url}`));
      if (i.categories.includes('meetings') && !i.confirmed) p.push('Date follows the regular schedule; confirm when the agenda posts.');
      return p.join(' ');
    };
    const q = o => Object.entries(o).map(([k, v]) => k + '=' + encodeURIComponent(v)).join('&');
    const ymd = s => s.slice(0, 10).replace(/-/g, '');
    const plusDay = s => { const d = new Date(s.slice(0, 10) + 'T00:00:00Z'); d.setUTCDate(d.getUTCDate() + 1); return d.toISOString().slice(0, 10); };
    const addcalHtml = i => {
      let gd, os, oe;
      if (i.all_day) {
        const end = plusDay(i.end || i.start);
        gd = `${ymd(i.start)}/${ymd(end)}`; os = i.start.slice(0, 10); oe = end;
      } else {
        const p = s => new Date(Date.UTC(+s.slice(0, 4), +s.slice(4, 6) - 1, +s.slice(6, 8), +s.slice(9, 11), +s.slice(11, 13)));
        const s = p(i.start_utc), e = i.end_utc ? p(i.end_utc) : new Date(s.getTime() + 3600e3);
        const z = d => d.toISOString().replace(/\.\d{3}Z$/, 'Z');
        gd = `${i.start_utc}/${z(e).replace(/[-:]/g, '')}`; os = z(s); oe = z(e);
      }
      const d = description(i), loc = i.location || '';
      const g = 'https://calendar.google.com/calendar/render?' + q({ action: 'TEMPLATE', text: i.title, dates: gd, details: d, location: loc });
      const oq = q({ path: '/calendar/action/compose', rru: 'addevent', subject: i.title, startdt: os, enddt: oe,
        allday: i.all_day ? 'true' : 'false', location: loc, body: d });
      return `<details class="addcal"><summary>Add to calendar</summary><div class="addcal-menu">` +
        `<a href="${esc(g)}" target="_blank" rel="noopener">Google Calendar</a>` +
        `<a href="${esc(rel(i.ics))}">Apple Calendar<small>or other apps (.ics file)</small></a>` +
        `<a href="${esc('https://outlook.live.com/calendar/0/deeplink/compose?' + oq)}" target="_blank" rel="noopener">Outlook.com</a>` +
        `<a href="${esc('https://outlook.office.com/calendar/0/deeplink/compose?' + oq)}" target="_blank" rel="noopener">Outlook (work or school)</a>` +
        `</div></details>`;
    };

    // Repeating events (same series) show once, at their next date, with the other dates listed.
    const fold = items => {
      const seen = {}, out = [];
      items.forEach(i => {
        if (!i.series) return out.push([i, '']);
        if (seen[i.series]) return seen[i.series].push(i.date);
        seen[i.series] = [i.date];
        out.push([i, seen[i.series]]);
      });
      return out.map(([i, dates]) => {
        if (!Array.isArray(dates) || dates.length < 2) return [i, ''];
        const rest = dates.slice(1);
        const shown = rest.slice(0, 6).map(shortDay).join(', ');
        return [i, `Also ${shown}${rest.length > 6 ? ` and ${rest.length - 6} more, through ${shortDay(rest[rest.length - 1])}` : ''}`];
      });
    };

    const renderList = () => {
      const items = fold(doc.items.filter(i => i.date >= today && match(i)));
      let cur = null, h = '';
      items.forEach(([i, more]) => {
        if (i.date !== cur) { if (cur) h += '</ul></li>'; cur = i.date; h += `<li class="cday"><h3>${dayLabel(cur)}</h3><ul>`; }
        h += itemHtml(i, more);
      });
      if (cur) h += '</ul></li>';
      list.innerHTML = h;
      empty.hidden = !!items.length;
    };

    const renderMonth = () => {
      const lo = doc.items.length ? doc.items[0].date : today, hi = doc.items.length ? doc.items[doc.items.length - 1].date : today;
      if (!month) { const t = parse(today); month = new Date(t.getFullYear(), t.getMonth(), 1); }
      const y = month.getFullYear(), m = month.getMonth();
      const first = new Date(y, m, 1), days = new Date(y, m + 1, 0).getDate();
      const byDay = {};
      doc.items.filter(match).forEach(i => (byDay[i.date] = byDay[i.date] || []).push(i));
      const prevOk = iso(new Date(y, m, 0)) >= lo, nextOk = iso(new Date(y, m + 1, 1)) <= hi;
      let h = `<div class="cmhead"><button type="button" data-step="-1" ${prevOk ? '' : 'disabled'} aria-label="Previous month">‹</button>` +
        `<h3>${MONTH[m]} ${y}</h3><button type="button" data-step="1" ${nextOk ? '' : 'disabled'} aria-label="Next month">›</button></div>` +
        '<div class="cmgrid" role="grid">' + DOW.map(d => `<div class="cmdow">${d}</div>`).join('');
      for (let k = 0; k < first.getDay(); k++) h += '<div class="cmcell out"></div>';
      for (let d = 1; d <= days; d++) {
        const key = iso(new Date(y, m, d)), its = byDay[key] || [];
        const cls = ['cmcell', key < today ? 'past' : '', key === today ? 'today' : '', key === picked ? 'on' : '', its.length ? 'has' : ''].join(' ');
        h += `<button type="button" class="${cls}" data-day="${key}" aria-label="${dayLabel(key)}, ${its.length} item${its.length === 1 ? '' : 's'}">` +
          `<span class="n">${d}</span>` +
          its.slice(0, 3).map(i => `<span class="pill cc-${i.categories[0]}">${esc(i.title)}</span>`).join('') +
          (its.length > 3 ? `<span class="more">+${its.length - 3} more</span>` : '') +
          `<span class="dots">${its.slice(0, 5).map(i => `<i class="cc-${i.categories[0]}"></i>`).join('')}</span></button>`;
      }
      h += '</div>';
      const sel = picked && byDay[picked];
      h += picked ? `<div class="cmday"><h3>${dayLabel(picked)}</h3>` +
        (sel ? `<ul class="clist">${sel.map(i => itemHtml(i, '')).join('')}</ul>` : '<p class="fine2">Nothing on this day with these filters.</p>') + '</div>' : '';
      monthEl.innerHTML = h;
    };

    const syncUrl = () => {
      const p = new URLSearchParams();
      if (cats().length !== boxes.length) p.set('cat', cats().join(','));
      if (townSel && townSel.value) p.set('town', townSel.value);
      if (view === 'month') p.set('view', 'month');
      try { history.replaceState(null, '', location.pathname + (p.toString() ? '?' + p : '') + location.hash); } catch (e) { /* sandboxed */ }
    };

    const render = () => {
      viewBtns.forEach(b => b.setAttribute('aria-pressed', String(b.dataset.view === view)));
      list.hidden = view !== 'list';
      monthEl.hidden = view !== 'month';
      if (view === 'list') renderList(); else { renderMonth(); empty.hidden = true; }
      syncUrl();
    };

    boxes.forEach(b => b.addEventListener('change', render));
    if (townSel) townSel.addEventListener('change', render);
    viewBtns.forEach(b => b.addEventListener('click', () => { view = b.dataset.view; render(); }));
    monthEl.addEventListener('click', e => {
      const step = e.target.closest('[data-step]');
      if (step) { month = new Date(month.getFullYear(), month.getMonth() + Number(step.dataset.step), 1); picked = null; return renderMonth(); }
      const day = e.target.closest('[data-day]');
      if (day) { picked = day.dataset.day === picked ? null : day.dataset.day; renderMonth();
        const d = monthEl.querySelector('.cmday'); if (d && window.innerWidth < 700) d.scrollIntoView({ behavior: 'smooth', block: 'start' }); }
    });
    render();

    // ---------- "Add to my calendar": filtered subscription feed ----------
    const panel = document.getElementById('csub'), open = document.getElementById('csub-open');
    if (!panel || !open) return;
    const catBox = document.getElementById('csub-cats'), townBox = document.getElementById('csub-towns');
    catBox.innerHTML = Object.entries(C).map(([k, v]) =>
      `<label class="fchip cc-${k}"><input type="checkbox" value="${k}" checked> ${esc(v.label)}</label>`).join('');
    townBox.innerHTML = doc.towns.map(t =>
      `<label class="fchip"><input type="checkbox" value="${t.slug}" checked> ${esc(t.name)}</label>`).join('');
    const subCats = () => [...catBox.querySelectorAll('input:checked')].map(b => b.value);
    const subTowns = () => [...townBox.querySelectorAll('input:checked')].map(b => b.value);
    const feed = () => {
      const p = [], c = subCats(), t = subTowns();
      if (c.length && c.length < Object.keys(C).length) p.push('cat=' + c.join(','));
      if (t.length && t.length < doc.towns.length) p.push('town=' + t.join(','));
      return `${FEED_BASE}/api/calendar/${corridor}.ics` + (p.length ? '?' + p.join('&') : '');
    };
    const update = () => {
      const url = feed(), webcal = url.replace(/^https:/, 'webcal:');
      const none = !subCats().length || !subTowns().length;
      document.getElementById('csub-url').value = none ? '' : url;
      document.getElementById('csub-google').href = 'https://calendar.google.com/calendar/render?cid=' + encodeURIComponent(webcal);
      document.getElementById('csub-apple').href = webcal;
      const add = '/calendar/0/addfromweb?url=' + encodeURIComponent(url) + '&name=' + encodeURIComponent(doc.name);
      document.getElementById('csub-outlook').href = 'https://outlook.live.com' + add;
      document.getElementById('csub-o365').href = 'https://outlook.office.com' + add;
      panel.querySelectorAll('.calapp').forEach(a => a.classList.toggle('off', none));
    };
    panel.addEventListener('change', () => { document.getElementById('csub-copied').hidden = true; update(); });
    open.addEventListener('click', () => {
      const show = panel.hidden;
      if (show) { // start from what they're looking at
        catBox.querySelectorAll('input').forEach(b => b.checked = cats().includes(b.value));
        townBox.querySelectorAll('input').forEach(b => b.checked = !townSel.value || townSel.value === b.value);
        update();
      }
      panel.hidden = !show;
      open.setAttribute('aria-expanded', String(show));
      if (show) panel.scrollIntoView({ behavior: 'smooth', block: 'start' });
    });
    document.getElementById('csub-copy').addEventListener('click', () => {
      const v = document.getElementById('csub-url').value, note = document.getElementById('csub-copied');
      if (!v) return;
      const done = () => { note.hidden = false; };
      if (navigator.clipboard) navigator.clipboard.writeText(v).then(done, () => { note.hidden = false; note.textContent = 'Your browser blocked copying. The link is: ' + v; });
      else { note.hidden = false; note.textContent = 'The link is: ' + v; }
    });
    update();
  }).catch(() => { /* keep the server-rendered list */ });
})();
