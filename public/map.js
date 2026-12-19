/* In the Works development map. Reads /data/<corridor>/projects.geojson (shared with the future app).
   Basemap: OpenFreeMap (free, no key). Library: MapLibre GL (vendored in /vendor). */
(() => {
  const el = document.getElementById('map');
  if (!el) return;
  const COLORS = { review: '#D2601A', approved: '#2B6CB0', building: '#0F5C45', done: '#6B7280' };
  const focus = el.dataset.focus || '';
  const esc = s => String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const list = document.getElementById('plist'), noaddr = document.getElementById('plist-noaddr');
  const fail = msg => { el.classList.add('nomap'); el.innerHTML = '<p>' + msg + '</p>'; };
  if (!window.maplibregl) return fail('The map could not load in this browser. The project list still works.');

  fetch(el.dataset.src).then(r => r.json()).then(fc => {
    const pins = { type: 'FeatureCollection', features: fc.features.map(f => ({
      type: 'Feature', id: f.id, properties: f.properties, geometry: { type: 'Point', coordinates: f.properties.pin } })) };
    const color = ['match', ['get', 'status'], ...Object.entries(COLORS).flat(), '#333'];
    let map;
    try {
      map = new maplibregl.Map({
        container: el, style: 'https://tiles.openfreemap.org/styles/positron',
        center: fc.view.center, zoom: fc.view.zoom, attributionControl: { compact: true },
        cooperativeGestures: !!focus
      });
    } catch (e) { return fail('The map could not load in this browser. The project list still works.'); }
    new ResizeObserver(() => map.resize()).observe(el);
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'top-right');
    const popup = new maplibregl.Popup({ closeButton: true, maxWidth: '300px', offset: 10 });
    const byId = Object.fromEntries(fc.features.map(f => [f.id, f]));
    // URLs use the readable page name (#west-lake-market); permanent IDs (#P-XXXXXXXX) work too.
    const bySlug = Object.fromEntries(fc.features.map(f => [f.properties.slug, f.id]));
    const fromHash = () => { const h = decodeURIComponent(location.hash.slice(1)); return byId[h] ? h : bySlug[h]; };

    const bounds = f => {
      const b = new maplibregl.LngLatBounds();
      const walk = c => typeof c[0] === 'number' ? b.extend(c) : c.forEach(walk);
      walk(f.geometry.coordinates); return b;
    };
    const show = (id, fly) => {
      const f = byId[id]; if (!f) return;
      const p = f.properties;
      if (fly) map.fitBounds(bounds(f), { padding: 80, maxZoom: f.geometry.type === 'Point' ? 15 : 16.5, duration: 600 });
      if (focus) return;
      popup.setLngLat(p.pin).setHTML(
        '<span class="chip st-' + esc(p.status) + '">' + esc(p.status_label) + '</span>' +
        '<h3>' + esc(p.title) + '</h3><p class="m">' + esc(p.city) + ' · ' + esc(p.type) + (p.citywide ? ' · citywide' : p.approximate ? ' · approximate location' : '') + '</p>' +
        '<p>' + esc(p.stage) + '</p><a href="' + esc(p.url) + '">Details and how to weigh in →</a>').addTo(map);
      if (list) list.querySelectorAll('li').forEach(li => li.classList.toggle('on', li.dataset.id === id));
    };

    map.on('load', () => {
      map.addSource('shapes', { type: 'geojson', data: fc });
      map.addSource('pins', { type: 'geojson', data: pins });
      const notFocus = focus ? ['!=', ['get', 'id'], focus] : ['==', 1, 0];
      const op = (a, b) => focus ? ['case', notFocus, b, a] : a;
      const poly = ['==', ['geometry-type'], 'Polygon'], notCity = ['!=', ['get', 'citywide'], true], isCity = ['==', ['get', 'citywide'], true];
      // Citywide items: a light wash over the whole town, drawn first so everything else sits on top.
      map.addLayer({ id: 'city-fill', type: 'fill', source: 'shapes', filter: ['all', poly, isCity],
        paint: { 'fill-color': color, 'fill-opacity': op(0.1, 0.05) } });
      map.addLayer({ id: 'city-outline', type: 'line', source: 'shapes', filter: ['all', poly, isCity],
        paint: { 'line-color': color, 'line-width': 2, 'line-dasharray': [3, 2], 'line-opacity': op(0.8, 0.4) } });
      map.addLayer({ id: 'fill', type: 'fill', source: 'shapes', filter: ['all', poly, notCity],
        paint: { 'fill-color': color, 'fill-opacity': op(0.3, 0.12) } });
      map.addLayer({ id: 'outline', type: 'line', source: 'shapes', filter: ['all', poly, notCity],
        paint: { 'line-color': color, 'line-width': 2, 'line-opacity': op(1, 0.4) } });
      map.addLayer({ id: 'road', type: 'line', source: 'shapes', filter: ['==', ['geometry-type'], 'LineString'],
        layout: { 'line-cap': 'round' }, paint: { 'line-color': color, 'line-width': 6, 'line-opacity': op(0.85, 0.35) } });
      const radius = ['interpolate', ['linear'], ['zoom'], 9, 6, 14, 9];
      // Exact pins are solid. Approximate pins are hollow with a coloured ring, so the two never look alike.
      map.addLayer({ id: 'pin', type: 'circle', source: 'pins', filter: ['all', notCity, ['!=', ['get', 'approximate'], true]],
        paint: { 'circle-color': color, 'circle-radius': radius,
                 'circle-stroke-color': '#fff', 'circle-stroke-width': 2, 'circle-opacity': op(1, 0.45), 'circle-stroke-opacity': op(1, 0.45) } });
      map.addLayer({ id: 'pin-approx', type: 'circle', source: 'pins', filter: ['all', notCity, ['==', ['get', 'approximate'], true]],
        paint: { 'circle-color': '#fff', 'circle-radius': radius, 'circle-stroke-color': color, 'circle-stroke-width': 3,
                 'circle-opacity': op(0.9, 0.4), 'circle-stroke-opacity': op(1, 0.45) } });
      ['pin', 'pin-approx', 'fill', 'road', 'city-fill'].forEach(l => {
        map.on('click', l, e => {
          const id = e.features[0].properties.id;
          if (focus && id !== focus) { location.href = byId[id].properties.url; return; }
          show(id, false);
        });
        map.on('mouseenter', l, () => map.getCanvas().style.cursor = 'pointer');
        map.on('mouseleave', l, () => map.getCanvas().style.cursor = '');
      });
      if (focus) { const f = byId[focus]; if (f) map.fitBounds(bounds(f), { padding: 60, maxZoom: f.geometry.type === 'Point' ? 14 : 16, duration: 0 }); }
      else if (location.hash.length > 1 && fromHash()) show(fromHash(), true);
      else { const all = new maplibregl.LngLatBounds(); fc.features.forEach(f => all.extend(bounds(f))); map.fitBounds(all, { padding: 40, duration: 0 }); }
    });

    if (!list) return;
    // List: clicking a row shows it on the map (the link still works with modifier keys or without JS).
    list.addEventListener('click', e => {
      const a = e.target.closest('a'); if (!a || e.metaKey || e.ctrlKey || e.shiftKey) return;
      const id = a.parentElement.dataset.id;
      if (!byId[id]) return; // not mapped yet: open its page
      e.preventDefault();
      history.replaceState(null, '', '#' + byId[id].properties.slug);
      show(id, true);
      if (window.innerWidth < 900) el.scrollIntoView({ behavior: 'smooth', block: 'start' });
    });
    window.addEventListener('hashchange', () => show(fromHash(), true));
    // Filters
    const boxes = [...document.querySelectorAll('.pfilters input')];
    // Towns come from the shared town picker (site.js); names match the GeoJSON "city" property.
    const townNames = () => (window.itwTowns ? window.itwTowns.get() : []).map(t => {
      const b = document.querySelector('.townpick input[value="' + t + '"]'); return b ? b.dataset.name : t; });
    let fitted = false;
    const apply = keep => {
      const on = boxes.filter(b => b.checked).map(b => b.value), towns = townNames();
      // Only what's on screen: a project shows in the list when its shape touches the map view.
      // Projects not on the map yet show only when every mapped project is in view.
      const view = map.getBounds ? map.getBounds() : null;
      const seen = f => !view || (b => view.getWest() <= b.getEast() && view.getEast() >= b.getWest() &&
        view.getSouth() <= b.getNorth() && view.getNorth() >= b.getSouth())(bounds(f));
      const allIn = fc.features.every(seen);
      let n = 0;
      list.querySelectorAll('li').forEach(li => {
        const f = byId[li.dataset.id];
        li.hidden = !(on.includes(li.dataset.status) && (!towns.length || towns.includes(li.dataset.city)) && (f ? seen(f) : allIn));
        if (!li.hidden) n++;
      });
      // "Location not yet published": no map position, so only the status and town filters apply.
      if (noaddr) {
        let m = 0;
        noaddr.querySelectorAll('li').forEach(li => {
          li.hidden = !(on.includes(li.dataset.status) && (!towns.length || towns.includes(li.dataset.city)));
          if (!li.hidden) m++;
        });
        const box = noaddr.closest('details'); box.hidden = !m;
        const b = box.querySelector('summary b'); if (b) b.textContent = m;
      }
      if (count) count.textContent = allIn ? '' : (n ? `${n} project${n === 1 ? '' : 's'} in this part of the map. Zoom out or drag to see more.` : 'No projects in this part of the map. Zoom out or drag to see more.');
      const filt = ['all', ['in', ['get', 'status'], ['literal', on]]].concat(towns.length ? [['in', ['get', 'city'], ['literal', towns]]] : []);
      if (map.getLayer('pin')) {
        const poly = ['==', ['geometry-type'], 'Polygon'], isCity = ['==', ['get', 'citywide'], true], notCity = ['!=', ['get', 'citywide'], true];
        map.setFilter('pin', ['all', filt, notCity, ['!=', ['get', 'approximate'], true]]);
        map.setFilter('pin-approx', ['all', filt, notCity, ['==', ['get', 'approximate'], true]]);
        map.setFilter('fill', ['all', poly, notCity, filt]);
        map.setFilter('outline', ['all', poly, notCity, filt]);
        map.setFilter('city-fill', ['all', poly, isCity, filt]);
        map.setFilter('city-outline', ['all', poly, isCity, filt]);
        map.setFilter('road', ['all', ['==', ['geometry-type'], 'LineString'], filt]);
      }
      if (keep !== true) popup.remove();
    };
    // Zoom to the towns picked (all projects when "All towns")
    const fitTowns = () => {
      const towns = townNames(), b = new maplibregl.LngLatBounds();
      fc.features.filter(f => !towns.length || towns.includes(f.properties.city)).forEach(f => b.extend(bounds(f)));
      if (!b.isEmpty()) map.fitBounds(b, { padding: 40, maxZoom: 15, duration: fitted ? 600 : 0 });
      fitted = true;
    };
    boxes.forEach(b => b.addEventListener('change', () => apply()));
    const count = document.createElement('p'); count.className = 'inview'; count.setAttribute('aria-live', 'polite');
    list.before(count);
    map.on('moveend', () => apply(true));
    if (window.itwTowns) window.itwTowns.on(() => { apply(); fitTowns(); });
    // A town picked on another page applies here too
    if (window.itwTowns && window.itwTowns.get().length) {
      apply();
      map.once('idle', () => { apply(); if (!(location.hash.length > 1 && fromHash())) fitTowns(); });
    }
  }).catch(() => fail('The map could not load right now. The project list still works.'));
})();
