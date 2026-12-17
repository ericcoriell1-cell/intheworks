/* Zoned portal (zoned.intheworksnews.com/app/).
 *
 * A static page that talks to Supabase directly with the public key. Everything a person can see is
 * decided in the database (public.portal_* functions, migration 20261216000400_zoned_portal.sql), so
 * this file only lays it out. Sign-in: 6-digit emailed code, or Google / Microsoft once Eric turns
 * them on (CFG.oauth). Owners and admins must finish two-step login (authenticator app).
 *
 * ?demo=brief|pro|team runs on public sample data with no sign-in, for previews and tests.
 */
(() => {
  // Preview URLs (*.workers.dev) use the staging Supabase project, so tests never touch live accounts.
  const STAGING = location.hostname.endsWith('.workers.dev');
  const CFG = {
    url: STAGING ? 'https://koxordlfqmcpobtlnmdq.supabase.co' : 'https://gluxciaitkjmewlcogli.supabase.co',
    key: STAGING ? 'sb_publishable_7ECo55Yw3ECDOZuKSpbuwQ_w2ld5tA5'        // public keys: the database decides access
                 : 'sb_publishable_XzSKzNFHN-WvdZBO3vVxpw_e-RL6bv5',
    oauth: { google: false, azure: false },                  // flip on once the providers are set up in Supabase
    site: STAGING ? location.origin + '/zoned' : 'https://zoned.intheworksnews.com',   // Zoned pages
    api: STAGING ? location.origin : 'https://zoned.intheworksnews.com',              // /api/* routes
  };
  const PLAN = { brief: 'Brief', pro: 'Pro', team: 'Team' };
  const STATUS = { review: 'In review', approved: 'Approved', building: 'Building', done: 'Done' };
  const ROLE = { applicant: 'Applicant', owner: 'Property owner', developer: 'Developer', general_contractor: 'General contractor',
                 architect: 'Architect', engineer: 'Engineer', tenant: 'Tenant', lender: 'Lender', broker: 'Broker' };
  const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  const DEMO = new URLSearchParams(location.search).get('demo');

  const $ = (s) => document.querySelector(s);
  const main = $('#main');
  const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const day = (d) => { if (!d) return ''; const [y, m, dd] = String(d).slice(0, 10).split('-'); return `${MON[+m - 1]} ${+dd}${y !== String(new Date().getFullYear()) ? ', ' + y : ''}`; };
  const iso = (offset = 0) => { const t = new Date(Date.now() + offset * 864e5); return new Date(t.getTime() - t.getTimezoneOffset() * 6e4).toISOString().slice(0, 10); };
  const chip = (s) => `<span class="chip s-${esc(s)}">${esc(STATUS[s] || s)}</span>`;
  function toast(msg) { const t = $('#toast'); t.textContent = msg; t.classList.add('on'); clearTimeout(toast.t); toast.t = setTimeout(() => t.classList.remove('on'), 3200); }

  const S = { me: null, acct: null, projects: null, f: { city: 'All', q: '', type: '', status: '' } };
  let sb = null;

  // ------------------------------------------------------------------ data access
  async function rpc(name, args) {
    if (DEMO) return demoRpc(name, args || {});
    const { data, error } = await sb.rpc(name, args);
    if (error) { const e = new Error(error.message); e.hint = error.hint; throw e; }
    return data;
  }
  const has = (f) => !!S.acct && S.acct.features.includes(f);
  const isAdmin = () => !!S.acct && ['owner', 'admin'].includes(S.acct.role);

  // ------------------------------------------------------------------ demo mode (sample data, no sign-in)
  let demoData = null;
  const demoTeam = { members: [{ user_id: 'u1', email: 'you@example.com', role: 'owner', you: true }], invites: [] };
  async function demoRpc(name, a) {
    if (!demoData) demoData = await (await fetch('demo.json')).json();
    const plan = ['brief', 'pro', 'team'].includes(DEMO) ? DEMO : 'pro';
    const feats = { brief: ['issue', 'tracker', 'party_names', 'follow', 'calendar', 'map_projects', 'issue_search'] };
    feats.pro = feats.brief.concat(['search', 'saved_views', 'watch_areas', 'alerts', 'permits', 'transfers', 'downloads', 'contacts']);
    feats.team = feats.pro.concat(['share', 'crm_export', 'deck', 'assign', 'invoice']);
    const limit = { brief: 1, pro: 2, team: 6 }[plan];
    if (name === 'portal_session') return { user: { email: 'you@example.com' }, aal: 'aal2', accounts: [{
      account_id: 'demo', name: 'Sample Builders', corridor: 'lehi', market: 'North Utah County', plan, status: 'trialing', live: true,
      role: 'owner', seats_used: demoTeam.members.length + demoTeam.invites.length, seat_limit: limit, features: feats[plan],
      trial_ends_at: new Date(Date.now() + 12 * 864e5).toISOString(), has_billing: true, extra_seats_allowed: plan === 'pro' }] };
    if (name === 'portal_projects') {
      return demoData.projects.map((p) => {
        const parties = (p.parties || []).map((x) => (feats[plan].includes('contacts') ? x : { ...x, contact: undefined }));
        return { ...p, parties, followed: !!demoData.follows?.[p.id] };
      }).filter((p) => !a.p_project || p.id === a.p_project);
    }
    if (name === 'portal_follow') { demoData.follows = demoData.follows || {}; demoData.follows[a.p_project] = a.p_on; return a.p_on; }
    if (name === 'portal_team') return demoTeam;
    if (name === 'portal_invite') {
      if (demoTeam.members.length + demoTeam.invites.length >= limit) { const e = new Error('all seats are in use'); e.hint = 'seats'; throw e; }
      demoTeam.invites.push({ invite_id: 'i' + Date.now(), email: a.p_email.toLowerCase(), role: a.p_role }); return {};
    }
    if (name === 'portal_revoke_invite') { demoTeam.invites = demoTeam.invites.filter((i) => i.invite_id !== a.p_invite); return null; }
    if (name === 'portal_calendar_token') return 'demo0000000000000000000000000000demo0000000000000000000000000000';
    return null;
  }

  // ------------------------------------------------------------------ start
  async function boot() {
    if (DEMO) return afterSignIn();
    sb = supabase.createClient(CFG.url, CFG.key, { auth: { persistSession: true, autoRefreshToken: true, detectSessionInUrl: true, flowType: 'pkce' } });
    $('#signout').onclick = async () => { await sb.auth.signOut(); location.hash = ''; location.reload(); };
    const { data } = await sb.auth.getSession();
    if (data.session) afterSignIn(); else signIn();
  }

  async function afterSignIn() {
    try { S.me = await rpc('portal_session'); } catch (e) { return signIn(e.message); }
    $('#who').textContent = S.me.user.email || '';
    $('#signout').hidden = !!DEMO;
    if (!DEMO && S.me.accounts.some((a) => ['owner', 'admin'].includes(a.role))) {
      const { data: aal } = await sb.auth.mfa.getAuthenticatorAssuranceLevel();
      if (aal.nextLevel !== 'aal2') return enroll();
      if (aal.currentLevel !== 'aal2') return challenge();
    }
    if (!S.me.accounts.length) return noAccount();
    const saved = localStorage.getItem('zoned.acct');
    S.acct = S.me.accounts.find((a) => a.account_id === saved) || S.me.accounts.find((a) => a.live) || S.me.accounts[0];
    $('#tier').textContent = (PLAN[S.acct.plan] || '').toUpperCase();
    $('#market').textContent = S.acct.market;
    if (!S.acct.live) return lapsed();
    $('#nav').hidden = false;
    if (new URLSearchParams(location.search).get('welcome')) toast('Welcome to Zoned.');
    route();
  }

  // ------------------------------------------------------------------ sign-in screens
  function signIn(err) {
    $('#nav').hidden = true;
    const oauth = [CFG.oauth.google && '<button class="ghost" data-p="google">Continue with Google</button>',
                   CFG.oauth.azure && '<button class="ghost" data-p="azure">Continue with Microsoft</button>'].filter(Boolean).join('');
    main.innerHTML = `<div class="auth"><div class="kicker">Zoned portal</div><h1>Sign in</h1>
      <p class="soft">We'll email you a 6-digit code. No password to remember.</p>
      <form id="f1"><label for="em">Work email</label><input id="em" type="email" autocomplete="email" required>
      <button class="btn" type="submit">Email me a code</button></form>
      ${oauth ? `<div class="or">or</div><div class="oauth">${oauth}</div>` : ''}
      <p class="err" id="err">${esc(err || '')}</p>
      <p class="muted small" style="margin-top:24px">New to Zoned? <a href="${CFG.site}/pricing/">See plans</a>. Your team owner adds you by email.</p></div>`;
    main.querySelectorAll('[data-p]').forEach((b) => b.onclick = () => sb.auth.signInWithOAuth({ provider: b.dataset.p,
      options: { redirectTo: location.origin + location.pathname, scopes: b.dataset.p === 'azure' ? 'email' : undefined } }));
    $('#f1').onsubmit = async (ev) => {
      ev.preventDefault();
      const email = $('#em').value.trim().toLowerCase(), btn = ev.submitter; btn.disabled = true;
      const { error } = await sb.auth.signInWithOtp({ email, options: { shouldCreateUser: true } });
      btn.disabled = false;
      if (error) { $('#err').textContent = error.message; return; }
      codeForm(email);
    };
  }

  function codeForm(email) {
    main.innerHTML = `<div class="auth"><div class="kicker">Zoned portal</div><h1>Check your email</h1>
      <p class="soft">We sent a 6-digit code to <b>${esc(email)}</b>. It works once and expires in 10 minutes.</p>
      <form id="f2"><label for="cd">Code</label><input id="cd" class="code" inputmode="numeric" autocomplete="one-time-code" pattern="[0-9]{6}" maxlength="6" required>
      <button class="btn" type="submit">Sign in</button></form><p class="err" id="err"></p>
      <p class="small"><button class="link" id="back">Use a different email</button></p></div>`;
    $('#cd').focus();
    $('#back').onclick = () => signIn();
    $('#f2').onsubmit = async (ev) => {
      ev.preventDefault();
      const btn = ev.submitter; btn.disabled = true;
      const { error } = await sb.auth.verifyOtp({ email, token: $('#cd').value.trim(), type: 'email' });
      btn.disabled = false;
      if (error) { $('#err').textContent = 'That code did not work. Check it, or ask for a new one.'; return; }
      afterSignIn();
    };
  }

  async function enroll() {
    const { data: list } = await sb.auth.mfa.listFactors();
    for (const f of (list?.all || []).filter((x) => x.status !== 'verified')) await sb.auth.mfa.unenroll({ factorId: f.id });
    const { data, error } = await sb.auth.mfa.enroll({ factorType: 'totp', friendlyName: 'Zoned ' + new Date().toISOString().slice(0, 16) });
    if (error) { main.innerHTML = `<div class="auth"><p class="err">${esc(error.message)}</p></div>`; return; }
    main.innerHTML = `<div class="auth"><div class="kicker">One-time setup</div><h1>Turn on two-step login</h1>
      <p class="soft">You manage this account's team and billing, so it needs a second step. Scan this with an authenticator app
      (Google Authenticator, Microsoft Authenticator, 1Password and others all work).</p>
      <div class="qr"><img alt="QR code for your authenticator app" src="${esc(data.totp.qr_code)}"></div>
      <p class="small muted">Can't scan? Enter this key: <span class="secret">${esc(data.totp.secret)}</span></p>
      <form id="f3"><label for="cd">6-digit code from the app</label><input id="cd" class="code" inputmode="numeric" autocomplete="one-time-code" maxlength="6" required>
      <button class="btn" type="submit">Turn it on</button></form><p class="err" id="err"></p></div>`;
    $('#f3').onsubmit = (ev) => verifyFactor(ev, data.id);
  }

  async function challenge() {
    const { data } = await sb.auth.mfa.listFactors();
    const f = (data?.totp || [])[0];
    if (!f) return enroll();
    main.innerHTML = `<div class="auth"><div class="kicker">Two-step login</div><h1>Enter your app code</h1>
      <p class="soft">Open your authenticator app and enter the 6-digit code for Zoned.</p>
      <form id="f3"><label for="cd">Code</label><input id="cd" class="code" inputmode="numeric" autocomplete="one-time-code" maxlength="6" required>
      <button class="btn" type="submit">Continue</button></form><p class="err" id="err"></p>
      <p class="small muted" style="margin-top:18px">Lost your phone? Email zoned@intheworksnews.com from your account email.</p></div>`;
    $('#cd').focus();
    $('#f3').onsubmit = (ev) => verifyFactor(ev, f.id);
  }

  async function verifyFactor(ev, factorId) {
    ev.preventDefault();
    const btn = ev.submitter; btn.disabled = true;
    const { error } = await sb.auth.mfa.challengeAndVerify({ factorId, code: $('#cd').value.trim() });
    btn.disabled = false;
    if (error) { $('#err').textContent = 'That code did not match. Codes change every 30 seconds; try the current one.'; return; }
    afterSignIn();
  }

  function noAccount() {
    main.innerHTML = `<div class="auth"><h1>You're signed in</h1>
      <p class="soft">${esc(S.me.user.email)} isn't on a Zoned account yet. If your company has one, ask its owner to add this email
      under Team and billing. Or start your own.</p>
      <a class="btn" href="${CFG.site}/pricing/">See plans</a></div>`;
  }

  function lapsed() {
    main.innerHTML = `<div class="auth"><h1>Your subscription isn't active</h1>
      <p class="soft">${esc(S.acct.name)}'s Zoned plan has ended or a payment didn't go through.
      ${isAdmin() ? 'Update the card or renew to switch everything back on.' : 'Your account owner can renew it.'}</p>
      ${isAdmin() && S.acct.has_billing ? '<button class="btn" id="bill">Renew or update card</button>' : ''}
      <p class="muted small" style="margin-top:16px">Questions: zoned@intheworksnews.com</p></div>`;
    const b = $('#bill'); if (b) b.onclick = billing;
  }

  // ------------------------------------------------------------------ pages
  async function projects() {
    if (!S.projects) S.projects = await rpc('portal_projects', { p_account: S.acct.account_id });
    return S.projects;
  }

  async function route() {
    const h = location.hash.replace(/^#\/?/, '');
    const r = h.startsWith('p/') ? 'projects' : (h || 'week');
    document.querySelectorAll('#nav a').forEach((a) => a.toggleAttribute('aria-current', a.dataset.r === r));
    main.innerHTML = '<p class="muted">Loading…</p>';
    try {
      if (h.startsWith('p/')) await projectPage(decodeURIComponent(h.slice(2)));
      else if (h === 'projects') await projectList();
      else if (h === 'map') await mapPage();
      else if (h === 'account') await account();
      else await week();
    } catch (e) {
      if (e.hint === 'billing') return lapsed();
      if (e.hint === 'mfa') return challenge();
      main.innerHTML = `<p class="err">Something went wrong: ${esc(e.message)}</p>`;
    }
    main.focus({ preventScroll: true });
  }

  async function week() {
    const ps = await projects();
    const today = iso(), soon = iso(45), recent = iso(-14);
    const count = (s) => ps.filter((p) => p.status === s).length;
    const changed = ps.filter((p) => (p.last_seen || '') >= iso(-7)).length;
    const events = [];
    ps.forEach((p) => (p.milestones || []).forEach((m) => events.push({ ...m, p })));
    const upcoming = events.filter((e) => e.date >= today && e.date <= soon).sort((a, b) => a.date.localeCompare(b.date));
    const past = events.filter((e) => e.date < today && e.date >= recent).sort((a, b) => b.date.localeCompare(a.date));
    const list = upcoming.length ? upcoming : past;
    const followed = ps.filter((p) => p.followed);
    const trial = S.acct.status === 'trialing' && S.acct.trial_ends_at
      ? `<div class="note">Your free trial runs until <b>${day(S.acct.trial_ends_at)}</b>.${isAdmin() ? ' Billing starts after that unless you cancel under Team and billing.' : ''}</div>` : '';
    main.innerHTML = `<div class="kicker">${esc(S.acct.market)} · ${day(today)}</div><h1>This week</h1>${trial}
      <div class="stats">
        <div class="stat"><b>${count('review')}</b><span>Projects in city review</span></div>
        <div class="stat"><b>${changed}</b><span>Updated in the last 7 days</span></div>
        <div class="stat"><b>${count('approved')}</b><span>Approved, not yet building</span></div>
        <div class="stat"><b>${count('building')}</b><span>Under construction</span></div>
      </div>
      <div class="cols"><section class="card wide"><h2>${upcoming.length ? 'Coming up on agendas' : 'Recently on agendas'}</h2>
        <p class="muted small">From city agendas and project milestones. The city's posting is the official record.</p>
        ${list.slice(0, 12).map((e) => `<div class="row"><div class="when">${day(e.date)}</div><div><a class="link" href="#/p/${esc(e.p.id)}">${esc(e.p.title)}</a>
          <div class="soft small">${esc(e.label)}${e.p.city ? ' · ' + esc(e.p.city) : ''}</div></div></div>`).join('') || '<p class="muted">Nothing dated in the next few weeks.</p>'}
      </section>
      <section class="card"><h2>Projects you follow</h2>
        ${followed.length ? followed.map((p) => `<div class="row"><div><a class="link" href="#/p/${esc(p.id)}">${esc(p.title)}</a>
          <div class="soft small">${esc(STATUS[p.status])} · ${esc(p.city || '')}</div></div></div>`).join('')
          : '<p class="soft">Tap the star on any project to follow it. Its hearings go into your private calendar feed.</p>'}
        <p style="margin-top:12px"><a href="#/projects">All ${ps.length} projects</a></p>
      </section></div>`;
  }

  function followBtn(p) {
    return `<button class="star" data-follow="${esc(p.id)}" aria-pressed="${p.followed ? 'true' : 'false'}" aria-label="${p.followed ? 'Unfollow' : 'Follow'} ${esc(p.title)}">${p.followed ? '★' : '☆'}</button>`;
  }
  function wireFollow(after) {
    main.querySelectorAll('[data-follow]').forEach((b) => b.onclick = async () => {
      const p = S.projects.find((x) => x.id === b.dataset.follow), on = !p.followed;
      b.disabled = true;
      try { await rpc('portal_follow', { p_account: S.acct.account_id, p_project: p.id, p_on: on }); p.followed = on; toast(on ? 'Following. Its hearings go into your calendar feed.' : 'Unfollowed.'); }
      catch (e) { toast(e.message); }
      b.disabled = false; after ? after() : route();
    });
  }

  async function projectList() {
    const ps = await projects();
    const cities = ['All', ...[...new Set(ps.map((p) => p.city).filter(Boolean))].sort()];
    const types = [...new Set(ps.map((p) => p.type).filter(Boolean))].sort();
    const search = has('search');
    const draw = () => {
      const f = S.f, q = f.q.toLowerCase();
      const rows = ps.filter((p) => (f.city === 'All' || p.city === f.city)
        && (!search || ((!f.type || p.type === f.type) && (!f.status || p.status === f.status)
          && (!q || [p.title, p.address, p.summary, p.id, p.application_no, ...(p.parcels || []), ...(p.parties || []).map((x) => x.name)].join(' ').toLowerCase().includes(q)))));
      $('#rows').innerHTML = rows.map((p) => `<tr><td><a class="link" href="#/p/${esc(p.id)}">${esc(p.title)}</a><div class="muted small">${esc(p.address || '')}</div></td>
        <td>${esc(p.city || '')}</td><td>${esc(p.type || '')}</td><td>${chip(p.status)}</td><td class="small" style="font-family:var(--mono)">${day(p.last_seen)}</td><td>${followBtn(p)}</td></tr>`).join('')
        || '<tr><td colspan="6" class="muted">No projects match.</td></tr>';
      $('#n').textContent = `${rows.length} of ${ps.length}`;
      main.querySelectorAll('[data-city]').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.city === f.city)));
      wireFollow(draw);
    };
    main.innerHTML = `<h1>Projects</h1>
      <div class="filters">${cities.map((c) => `<button class="pill" data-city="${esc(c)}">${esc(c)}</button>`).join('')}</div>
      ${search ? `<div class="filters"><input class="field search" id="q" type="search" placeholder="Search names, addresses, applicants, parcel numbers" aria-label="Search projects" value="${esc(S.f.q)}">
        <select class="field" id="ty" aria-label="Type"><option value="">All types</option>${types.map((t) => `<option ${t === S.f.type ? 'selected' : ''}>${esc(t)}</option>`).join('')}</select>
        <select class="field" id="st" aria-label="Status"><option value="">All statuses</option>${Object.entries(STATUS).map(([k, v]) => `<option value="${k}" ${k === S.f.status ? 'selected' : ''}>${v}</option>`).join('')}</select></div>`
      : '<div class="note">Brief shows every project, newest first, by town. Search, filters and downloads come with <b>Pro</b>.</div>'}
      <p class="muted small" id="n"></p>
      <div class="tablebox"><table><thead><tr><th style="width:40%">Project</th><th>Town</th><th>Type</th><th>Status</th><th>Updated</th><th>Follow</th></tr></thead><tbody id="rows"></tbody></table></div>`;
    main.querySelectorAll('[data-city]').forEach((b) => b.onclick = () => { S.f.city = b.dataset.city; draw(); });
    if (search) {
      $('#q').oninput = (e) => { S.f.q = e.target.value; draw(); };
      $('#ty').onchange = (e) => { S.f.type = e.target.value; draw(); };
      $('#st').onchange = (e) => { S.f.status = e.target.value; draw(); };
    }
    draw();
  }

  // ------------------------------------------------------------------ map
  // Same behavior as the free site map: a multi-select town picker above the status toggles, status
  // toggles in two rows, and a list that shows only what is on screen as the map moves.
  const MAP_LIB = 'https://cdn.jsdelivr.net/npm/maplibre-gl@5.24.1/dist/maplibre-gl';
  const MAP_SRI = { js: 'sha384-nXMl9YiLoSG5KBPTFgvxVuIqQQcqIvo0bFrvoEaGJC6r7IibIzF1S36Zbf/sKBtL',
                    css: 'sha384-uTttxo/aOKbdE5RlD/SPzSDoDmNvGlUYPjONi2MN/b7c9HPSvW07OIuyP7uL6jxK' };
  const MAP_STATUS = [['review', 'Under review'], ['done', 'Open or finished'], ['approved', 'Approved'], ['building', 'Under construction']];
  const MAP_COLOR = { review: '#F2B33D', approved: '#8EC5FF', building: '#7FD1A8', done: '#9AA9A2' };

  function loadMapLib() {
    if (window.maplibregl) return Promise.resolve();
    if (!loadMapLib.p) loadMapLib.p = new Promise((ok, fail) => {
      const css = Object.assign(document.createElement('link'), { rel: 'stylesheet', href: MAP_LIB + '.css', integrity: MAP_SRI.css, crossOrigin: 'anonymous' });
      const js = Object.assign(document.createElement('script'), { src: MAP_LIB + '.js', integrity: MAP_SRI.js, crossOrigin: 'anonymous', onload: ok, onerror: () => { loadMapLib.p = null; fail(new Error('the map could not load')); } });
      document.head.append(css, js);
    });
    return loadMapLib.p;
  }

  function bbox(g) {
    const b = [180, 90, -180, -90];
    const walk = (c) => { if (typeof c[0] === 'number') { b[0] = Math.min(b[0], c[0]); b[1] = Math.min(b[1], c[1]); b[2] = Math.max(b[2], c[0]); b[3] = Math.max(b[3], c[1]); } else c.forEach(walk); };
    if (g.type === 'GeometryCollection') g.geometries.forEach((x) => walk(x.coordinates)); else walk(g.coordinates);
    return b;
  }

  async function mapPage() {
    const ps = await projects();
    const towns = [...new Set(ps.map((p) => p.city).filter(Boolean))].sort();
    const mf = S.mf || (S.mf = { towns: new Set(), status: new Set(MAP_STATUS.map(([k]) => k)) });
    const placed = ps.filter((p) => p.geometry).map((p) => ({ p, b: bbox(p.geometry) }));
    const count = (k) => ps.filter((p) => p.status === k && (!mf.towns.size || mf.towns.has(p.city))).length;
    main.innerHTML = `<h1>Map</h1>
      <div class="mapgrid">
        <div class="mapbox"><div id="map" role="region" aria-label="Project map"></div></div>
        <aside class="mapside">
          <details class="townsel" id="towns"><summary class="field"><span id="townlbl"></span></summary>
            <div class="townmenu">${towns.map((t) => `<label><input type="checkbox" value="${esc(t)}" ${mf.towns.has(t) ? 'checked' : ''}> ${esc(t)}</label>`).join('')}
              <button type="button" class="ghost small" id="alltowns">All towns</button></div></details>
          <div class="stgrid" role="group" aria-label="Filter by status">${[MAP_STATUS.slice(0, 2), MAP_STATUS.slice(2)].map((row) => `<div class="strow">${row.map(([k, v]) =>
            `<label class="stchip"><input type="checkbox" value="${k}" ${mf.status.has(k) ? 'checked' : ''}><span class="dot" style="background:${MAP_COLOR[k]}"></span>${v} <b data-n="${k}"></b></label>`).join('')}</div>`).join('')}</div>
          <p class="muted small" id="mn"></p>
          <ul class="mlist" id="ml"></ul>
        </aside>
      </div>`;
    const keep = (p) => mf.status.has(p.status) && (!mf.towns.size || mf.towns.has(p.city));
    let map;
    const draw = () => {
      $('#townlbl').textContent = !mf.towns.size ? 'All towns' : mf.towns.size <= 2 ? [...mf.towns].join(', ') : `${mf.towns.size} towns`;
      main.querySelectorAll('[data-n]').forEach((b) => b.textContent = count(b.dataset.n));
      const shown = placed.filter((x) => keep(x.p));
      if (map && map.getSource('p')) map.getSource('p').setData({ type: 'FeatureCollection', features: shown.map(({ p }) => ({ type: 'Feature', id: p.id, geometry: p.geometry, properties: { id: p.id, title: p.title, status: p.status } })) });
      let inView = shown;
      if (map) {
        const v = map.getBounds(), w = v.getWest(), s = v.getSouth(), e = v.getEast(), n = v.getNorth();
        inView = shown.filter(({ b }) => b[0] <= e && b[2] >= w && b[1] <= n && b[3] >= s);
      }
      const off = ps.filter((p) => !p.geometry && keep(p)).length;
      $('#mn').textContent = `${inView.length} on screen${off ? ` · ${off} not on the map yet` : ''}`;
      $('#ml').innerHTML = inView.map(({ p }) => `<li><a class="link" href="#/p/${esc(p.id)}"><span class="dot" style="background:${MAP_COLOR[p.status] || '#999'}"></span>${esc(p.title)}</a>
        <div class="muted small">${esc(p.city || '')}${p.type ? ' · ' + esc(p.type) : ''}</div></li>`).join('') || '<li class="muted small">Nothing here. Zoom out or move the map.</li>';
    };
    main.querySelectorAll('#towns input').forEach((i) => i.onchange = () => { i.checked ? mf.towns.add(i.value) : mf.towns.delete(i.value); draw(); });
    $('#alltowns').onclick = () => { mf.towns.clear(); main.querySelectorAll('#towns input').forEach((i) => i.checked = false); draw(); };
    document.addEventListener('click', function close(e) { const d = $('#towns'); if (!d) return document.removeEventListener('click', close); if (!d.contains(e.target)) d.open = false; });
    main.querySelectorAll('.stgrid input').forEach((i) => i.onchange = () => { i.checked ? mf.status.add(i.value) : mf.status.delete(i.value); draw(); });
    draw();
    try { await loadMapLib(); } catch (e) { $('#map').innerHTML = `<p class="err" style="padding:16px">${esc(e.message)}. The list still works.</p>`; return; }
    if (!$('#map')) return;   // left the page while the map loaded
    map = new maplibregl.Map({ container: 'map', style: 'https://tiles.openfreemap.org/styles/positron', attributionControl: { compact: true } });
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }));
    if (placed.length) {
      const all = placed.reduce((a, { b }) => [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[2], b[2]), Math.max(a[3], b[3])], [180, 90, -180, -90]);
      map.fitBounds([[all[0], all[1]], [all[2], all[3]]], { padding: 30, duration: 0 });
    }
    map.on('load', () => {
      const color = ['match', ['get', 'status'], ...Object.entries(MAP_COLOR).flat(), '#999'];
      map.addSource('p', { type: 'geojson', data: { type: 'FeatureCollection', features: [] } });
      map.addLayer({ id: 'fill', type: 'fill', source: 'p', filter: ['==', ['geometry-type'], 'Polygon'], paint: { 'fill-color': color, 'fill-opacity': 0.35 } });
      map.addLayer({ id: 'line', type: 'line', source: 'p', filter: ['!=', ['geometry-type'], 'Point'], paint: { 'line-color': color, 'line-width': 2 } });
      map.addLayer({ id: 'pt', type: 'circle', source: 'p', filter: ['==', ['geometry-type'], 'Point'], paint: { 'circle-color': color, 'circle-radius': 7, 'circle-stroke-color': '#141816', 'circle-stroke-width': 2 } });
      ['fill', 'line', 'pt'].forEach((l) => {
        map.on('click', l, (e) => { const f = e.features[0]; new maplibregl.Popup({ offset: 8 }).setLngLat(e.lngLat).setHTML(`<a href="#/p/${esc(f.properties.id)}">${esc(f.properties.title)}</a>`).addTo(map); });
        map.on('mouseenter', l, () => map.getCanvas().style.cursor = 'pointer');
        map.on('mouseleave', l, () => map.getCanvas().style.cursor = '');
      });
      draw();
    });
    map.on('moveend', draw);
  }

  async function projectPage(id) {
    const p = (await projects()).find((x) => x.id === id);
    if (!p) { main.innerHTML = '<p>That project isn\'t in your corridor. <a href="#/projects">All projects</a></p>'; return; }
    const d = p.decider || {};
    const ms = (p.milestones || []).map((m) => `<div class="row"><div class="when">${day(m.date)}</div><div>${esc(m.label)}${m.body ? `<div class="muted small">${esc(m.body)}</div>` : ''}</div></div>`).join('');
    const src = (p.sources || []).map((s) => `<div class="row"><div class="when">${day(s.date)}</div><div><a href="${esc(s.url)}" rel="noopener" target="_blank">${esc(s.label || 'City document')}</a></div></div>`).join('');
    const ut = S.acct.corridor === 'lehi';
    const parcels = (p.parcels || []).map((n) => ut ? `<a href="https://www.utahcounty.gov/LandRecords/Property.asp?av_serial=${encodeURIComponent(String(n).replace(/\D/g, ''))}" rel="noopener" target="_blank">${esc(n)}</a>` : esc(n)).join(', ');
    const map = p.address ? `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(p.address + (p.city ? ', ' + p.city : ''))}` : '';
    const parties = (p.parties || []).map((x) => `<div style="margin-bottom:8px"><span class="muted small">${esc(ROLE[x.role] || x.role)}</span><div>${esc(x.name)}</div>
      ${x.contact ? `<div class="contact small">${[x.contact.person, x.contact.email && `<a href="mailto:${esc(x.contact.email)}">${esc(x.contact.email)}</a>`, x.contact.phone && esc(x.contact.phone)].filter(Boolean).join(' · ')}</div>` : ''}</div>`).join('');
    const contactNote = has('contacts') ? '<p class="muted small">Contact details appear here as they are verified.</p>'
      : '<p class="small soft">Emails, phones and the people behind each LLC come with <b style="color:var(--amber)">Pro</b>.</p>';
    main.innerHTML = `<p><a href="#/projects">← All projects</a></p>
      <p>${chip(p.status)} <span class="muted small" style="font-family:var(--mono);margin-left:8px">${esc(p.id)} · ${esc(p.type || '')} · ${esc(p.city || '')}</span></p>
      <h1>${esc(p.title)}</h1>${p.summary ? `<p class="soft" style="max-width:46em;margin-bottom:20px">${esc(p.summary)}</p>` : ''}
      <div class="cols"><div class="wide" style="display:flex;flex-direction:column;gap:20px">
        <section class="card"><h2>Where it stands</h2><p>${esc(p.stage || '')}</p>${ms}</section>
        <section class="card"><h2>Sources</h2>${src || '<p class="muted">City sources are listed here as they are linked.</p>'}</section>
      </div><aside style="display:flex;flex-direction:column;gap:20px">
        <section class="card"><button class="btn" style="width:100%" data-followbig="1">${p.followed ? '★ Following' : '☆ Follow this project'}</button>
          <p class="small soft" style="margin-top:10px">Followed projects' hearings go into your private calendar feed (Team and billing).</p></section>
        <section class="card"><h2>Details</h2><dl>
          ${p.address ? `<div class="kv"><dt>Address</dt><dd>${esc(p.address)}${map ? ` · <a href="${map}" rel="noopener" target="_blank">Map</a>` : ''}</dd></div>` : ''}
          ${parcels ? `<div class="kv"><dt>Parcels</dt><dd>${parcels}</dd></div>` : ''}
          ${p.application_no ? `<div class="kv"><dt>City application</dt><dd>${esc(p.application_no)}</dd></div>` : ''}
          ${p.location_note ? `<div class="kv"><dt>Location</dt><dd class="small soft">${esc(p.location_note)}</dd></div>` : ''}
          <div class="kv"><dt>Who decides</dt><dd>${esc(d.body || 'City staff')}${d.next ? `<div class="small soft">Next: ${esc(d.next)}</div>` : ''}
            ${d.comment ? `<div class="small muted">${esc(d.comment)}</div>` : ''}</dd></div></dl></section>
        <section class="card"><h2>Names on the filings</h2>${parties || '<p class="soft small">Applicant and engineer names appear here as they are read from city filings.</p>'}${contactNote}</section>
      </aside></div>`;
    const b = main.querySelector('[data-followbig]');
    b.onclick = async () => {
      b.disabled = true;
      try { await rpc('portal_follow', { p_account: S.acct.account_id, p_project: p.id, p_on: !p.followed }); p.followed = !p.followed; toast(p.followed ? 'Following.' : 'Unfollowed.'); }
      catch (e) { toast(e.message); }
      route();
    };
  }

  async function account() {
    const a = S.acct, team = await rpc('portal_team', { p_account: a.account_id });
    const free = a.seat_limit - a.seats_used;
    const renew = a.status === 'trialing' ? `Trial ends ${day(a.trial_ends_at)}` : a.current_period_end ? `Renews ${day(a.current_period_end)}` : '';
    const admin = isAdmin();
    const people = team.members.map((m) => `<div class="row" style="justify-content:space-between;align-items:center"><div>${esc(m.email)}${m.you ? ' <span class="muted small">(you)</span>' : ''}<div class="muted small">${esc(m.role[0].toUpperCase() + m.role.slice(1))}</div></div>
        ${admin && !m.you && m.role !== 'owner' ? `<button class="ghost small danger" data-rm="${esc(m.user_id)}">Remove</button>` : ''}</div>`).join('')
      + team.invites.map((i) => `<div class="row" style="justify-content:space-between;align-items:center"><div>${esc(i.email)}<div class="muted small">Invited · joins the first time they sign in with this email</div></div>
        ${admin && i.role !== 'owner' ? `<button class="ghost small" data-rv="${esc(i.invite_id)}">Cancel</button>` : ''}</div>`).join('');
    const invite = !admin ? '<p class="muted small">The account owner or an admin adds people.</p>'
      : free > 0 ? `<form id="inv" class="filters" style="margin-top:12px"><input class="field search" id="ie" type="email" placeholder="teammate@company.com" aria-label="Teammate's email" required>
          <select class="field" id="ir" aria-label="Role"><option value="member">Member</option><option value="admin">Admin</option></select><button class="ghost amber" type="submit">Add</button></form>
          <p class="muted small">They sign in at ${esc(CFG.site.replace('https://', ''))}/app with that email.</p>`
      : `<p class="soft small" style="margin-top:12px">All ${a.seat_limit} seats are in use.${a.extra_seats_allowed ? ' Add a seat ($49/mo) from Billing, or remove someone.' : a.plan === 'brief' ? ' Pro includes 2 people.' : ''}</p>`;
    main.innerHTML = `<h1>Team and billing</h1><div class="cols">
      <section class="card"><div class="kicker">Your plan</div><h2 style="font-size:26px">${esc(PLAN[a.plan])}${a.founding ? ' (founding)' : ''}</h2>
        <p class="soft">${esc(a.name)} · ${esc(a.market)}<br>${esc(renew)}</p>
        ${admin && a.has_billing ? '<button class="btn" id="bill">Billing: plan, seats, card, invoices</button><p class="muted small" style="margin-top:8px">Opens Stripe\'s secure billing page.</p>' : ''}
        ${a.billing === 'invoice' ? '<p class="soft small">Billed by invoice. Questions: zoned@intheworksnews.com</p>' : ''}</section>
      <section class="card"><div style="display:flex;justify-content:space-between;gap:8px"><h2>People</h2><span class="small" style="font-family:var(--mono)">${a.seats_used} of ${a.seat_limit} seats</span></div>${people}${invite}</section>
      <section class="card"><h2>Your calendar feed</h2><p class="soft small">Hearings for the projects you follow, in Google, Apple or Outlook. The link is private to you.</p>
        <div id="cal"><button class="ghost" id="calbtn">Get my calendar link</button></div></section>
      <section class="card"><h2>Sign-in and security</h2><p class="soft small">You sign in with a code we email you${CFG.oauth.google || CFG.oauth.azure ? ' or with Google or Microsoft' : ''}.
        ${admin ? 'Because you manage this account, two-step login with your authenticator app is on.' : ''}</p>
        ${DEMO ? '' : '<button class="ghost small" id="everywhere">Sign out on every device</button>'}</section></div>`;
    const bill = $('#bill'); if (bill) bill.onclick = billing;
    main.querySelectorAll('[data-rm]').forEach((b) => b.onclick = () => teamAction('portal_remove_member', { p_user: b.dataset.rm }, 'Removed. Their seat is free.'));
    main.querySelectorAll('[data-rv]').forEach((b) => b.onclick = () => teamAction('portal_revoke_invite', { p_invite: b.dataset.rv }, 'Invite canceled.'));
    const inv = $('#inv'); if (inv) inv.onsubmit = (ev) => { ev.preventDefault(); teamAction('portal_invite', { p_email: $('#ie').value, p_role: $('#ir').value }, 'Added. Tell them to sign in with that email.'); };
    $('#calbtn').onclick = () => calendar(false);
    const ev = $('#everywhere'); if (ev) ev.onclick = async () => { await sb.auth.signOut({ scope: 'global' }); location.reload(); };
  }

  async function teamAction(name, args, done) {
    try {
      await rpc(name, { p_account: S.acct.account_id, ...args });
      S.me = await rpc('portal_session');
      S.acct = S.me.accounts.find((x) => x.account_id === S.acct.account_id);
      toast(done); account();
    } catch (e) {
      if (e.hint === 'mfa') return challenge();
      toast(e.message[0].toUpperCase() + e.message.slice(1) + '.');
    }
  }

  async function calendar(rotate) {
    const token = await rpc('portal_calendar_token', { p_account: S.acct.account_id, p_rotate: rotate });
    const https = `${CFG.api}/api/zoned/calendar/${token}.ics`, webcal = https.replace(/^https:/, 'webcal:');
    const name = encodeURIComponent('Zoned: projects I follow');
    $('#cal').innerHTML = `<div class="filters">
      <a class="ghost" style="display:inline-flex;align-items:center" target="_blank" rel="noopener" href="https://calendar.google.com/calendar/r?cid=${encodeURIComponent(webcal)}">Google</a>
      <a class="ghost" style="display:inline-flex;align-items:center" href="${esc(webcal)}">Apple</a>
      <a class="ghost" style="display:inline-flex;align-items:center" target="_blank" rel="noopener" href="https://outlook.live.com/calendar/0/addfromweb?url=${encodeURIComponent(https)}&name=${name}">Outlook.com</a>
      <a class="ghost" style="display:inline-flex;align-items:center" target="_blank" rel="noopener" href="https://outlook.office.com/calendar/0/addfromweb?url=${encodeURIComponent(https)}&name=${name}">Outlook (work)</a>
      <button class="ghost" id="copy">Copy link</button></div>
      <p class="muted small">Shared the link by mistake? <button class="link small" id="rot">Make a new one</button> and the old one stops working.</p>`;
    $('#copy').onclick = async () => { try { await navigator.clipboard.writeText(https); toast('Link copied.'); } catch { $('#cal').insertAdjacentHTML('beforeend', `<input class="field" style="width:100%" readonly value="${esc(https)}" aria-label="Your calendar link">`); } };
    $('#rot').onclick = () => calendar(true).then(() => toast('New link made. Re-add it to your calendar.'));
  }

  async function billing() {
    if (DEMO) return toast('Billing opens in Stripe once it is set up.');
    try {
      const { data, error } = await sb.functions.invoke('zoned-billing', { body: { account_id: S.acct.account_id } });
      if (error) { const body = await error.context?.json?.().catch(() => null); if (body?.hint === 'mfa') return challenge(); throw new Error(body?.error || error.message); }
      location.href = data.url;
    } catch (e) { toast(e.message); }
  }

  window.addEventListener('hashchange', () => { if (S.acct?.live) route(); });
  boot();
})();
