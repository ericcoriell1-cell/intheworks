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
  // The next meeting of the body that decides a project, from the same meetings list the free site publishes.
  function demoNext(p) {
    const body = p.decider?.body; if (!body) return undefined;
    const m = (demoData.meetings || []).filter((x) => `${x.city} ${x.body}` === body && x.date >= iso()).sort((x, y) => x.date.localeCompare(y.date))[0];
    return m && { date: m.date, time: m.time, body, city: m.city, confirmed: !!m.confirmed };
  }
  async function demoRpc(name, a) {
    if (!demoData) demoData = await (await fetch('demo.json')).json();
    const plan = ['brief', 'pro', 'team'].includes(DEMO) ? DEMO : 'pro';
    const feats = { brief: ['issue', 'tracker', 'party_names', 'follow', 'calendar', 'map_projects', 'issue_search'] };
    feats.pro = feats.brief.concat(['search', 'saved_views', 'watch_areas', 'alerts', 'permits', 'transfers', 'downloads', 'contacts', 'criteria', 'workspace']);
    feats.team = feats.pro.concat(['share', 'crm_export', 'deck', 'assign', 'invoice', 'team_pipeline']);
    const limit = { brief: 1, pro: 2, team: 6 }[plan];
    if (name === 'portal_session') return { user: { email: 'you@example.com' }, aal: 'aal2', accounts: [{
      account_id: 'demo', name: 'Sample Builders', corridor: 'lehi', market: 'North Utah County', plan, status: 'trialing', live: true,
      role: 'owner', seats_used: demoTeam.members.length + demoTeam.invites.length, seat_limit: limit, features: feats[plan],
      trial_ends_at: new Date(Date.now() + 12 * 864e5).toISOString(), has_billing: true, extra_seats_allowed: plan === 'pro' }] };
    if (name === 'portal_projects') {
      return demoData.projects.map((p) => {
        const parties = (p.parties || []).map((x) => (feats[plan].includes('contacts') ? x : { ...x, contacts: undefined }));
        return { ...p, parties, next_meeting: demoNext(p), followed: !!demoData.follows?.[p.id] };
      }).filter((p) => !a.p_project || p.id === a.p_project);
    }
    if (name === 'portal_watch_areas') return feats[plan].includes('watch_areas') ? (demoData.areas || []) : [];
    if (name === 'portal_save_watch_area') {
      demoData.areas = demoData.areas || [];
      const w = { id: 'a' + Date.now(), name: String(a.p_name).trim(), bounds: a.p_bounds, filters: a.p_filters };
      demoData.areas.push(w); return w;
    }
    if (name === 'portal_delete_watch_area') { demoData.areas = (demoData.areas || []).filter((w) => w.id !== a.p_id); return null; }
    if (name === 'portal_criteria_get') return demoData.crit || null;
    if (name === 'portal_criteria_set') { demoData.crit = { towns: a.p_towns, types: a.p_types, statuses: a.p_statuses?.length ? a.p_statuses : ['review', 'approved'], bounds: a.p_bounds, alerts: a.p_alerts }; return demoData.crit; }
    if (name === 'portal_criteria_clear') { demoData.crit = null; return null; }
    if (name === 'portal_workspace') { demoData.notes = demoData.notes || {}; demoData.stages = demoData.stages || {}; return { shared: plan === 'team', notes: demoData.notes, stages: demoData.stages }; }
    if (name === 'portal_note_set') { demoData.notes = demoData.notes || {}; const t = String(a.p_body || '').trim(); if (t) demoData.notes[a.p_project] = t; else delete demoData.notes[a.p_project]; return null; }
    if (name === 'portal_stage_set') { demoData.stages = demoData.stages || {}; if (a.p_stage) demoData.stages[a.p_project] = { stage: a.p_stage, by: plan === 'team' ? 'you' : undefined, updated_at: new Date().toISOString() }; else delete demoData.stages[a.p_project]; return null; }
    if (name === 'portal_meetings') return demoData.meetings || [];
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
    $('#demobar').hidden = !DEMO;
    // First visit (and the demo) opens on the map's top view, so the value shows before anyone touches a filter.
    if (!location.hash.replace('#', '') && (DEMO || !localStorage.getItem('zoned.seen'))) history.replaceState(null, '', location.pathname + location.search + '#/map');
    if (!DEMO) localStorage.setItem('zoned.seen', '1');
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
      else if (h === 'mine') await minePage();
      else if (h === 'criteria') await criteriaPage();
      else if (h === 'account') await account();
      else await week();
    } catch (e) {
      if (e.hint === 'billing') return lapsed();
      if (e.hint === 'mfa') return challenge();
      main.innerHTML = `<p class="err">Something went wrong: ${esc(e.message)}</p>`;
    }
    main.focus({ preventScroll: true });
  }

  // My projects: starred projects, with a light pipeline (Pro and Team) and the person's own notes.
  const stageSel = (id, cur) => `<select class="field stage" data-stage="${esc(id)}" aria-label="Pipeline stage"><option value="">No stage</option>${STAGES.map(([k, v]) => `<option value="${k}" ${cur === k ? 'selected' : ''}>${v}</option>`).join('')}</select>`;
  async function minePage() {
    const ps = await projects();
    const ws = has('workspace') ? await rpc('portal_workspace', { p_account: S.acct.account_id }) : { notes: {}, stages: {} };
    S.ws = ws;
    const mine = ps.filter((p) => p.followed || ws.stages[p.id]);
    const card = (p) => `<div class="pcard" data-id="${esc(p.id)}"><a class="link" href="#/p/${esc(p.id)}">${esc(p.title)}</a>${isNew(p) ? ' <span class="tag ok">New</span>' : ''}
      <div class="muted small">${esc(p.city || '')} · ${esc(STATUS[p.status] || p.status)}${p.next_meeting ? ' · next ' + esc(day(p.next_meeting.date)) : ''}</div>
      ${ws.notes[p.id] ? `<div class="pnote small">${esc(ws.notes[p.id].split('\n')[0].slice(0, 120))}</div>` : ''}
      ${has('workspace') ? stageSel(p.id, ws.stages[p.id]?.stage) : ''}${ws.stages[p.id]?.by && ws.shared ? `<div class="muted small">Set by ${esc(ws.stages[p.id].by)}</div>` : ''}</div>`;
    const wk = has('workspace');
    const cols = wk ? [['', 'Starred'], ...STAGES] : [['', 'Starred']];
    main.innerHTML = `<div class="kicker">${esc(S.acct.market)}</div><h1>My projects</h1>
      <p class="soft">${wk ? (ws.shared ? 'Stars are yours. Pipeline stages are shared with your team. Notes are private to you.' : 'Stars, pipeline stages and notes are private to you.') : 'Star a project to keep it here. Pipeline stages and notes come with <b>Pro</b>.'}
        ${wk ? 'Drag a card to another lane to change its stage.' : ''}</p>
      ${mine.length ? '' : '<div class="note">Nothing here yet. Tap the ☆ next to a project on the Projects tab or open one and press Follow. It lands in Starred, and you can drag it along your pipeline.</div>'}
      <div class="board">${cols.map(([k, v]) => { const items = mine.filter((p) => (ws.stages[p.id]?.stage || '') === k);
        return `<section class="bcol" data-lane="${k}"><h2>${esc(v)} <span class="muted small">${items.length}</span></h2>${items.map(card).join('')}<p class="muted small empty">${k ? 'Drop a project here' : 'Starred projects wait here'}</p></section>`; }).join('')}</div>`;
    if (wk) {
      main.querySelectorAll('.pcard').forEach((c) => { c.draggable = true; c.ondragstart = (e) => { e.dataTransfer.setData('text/plain', c.dataset.id); e.dataTransfer.effectAllowed = 'move'; c.classList.add('drag'); }; c.ondragend = () => c.classList.remove('drag'); });
      main.querySelectorAll('.bcol').forEach((l) => {
        l.ondragover = (e) => { e.preventDefault(); l.classList.add('over'); };
        l.ondragleave = () => l.classList.remove('over');
        l.ondrop = async (e) => {
          e.preventDefault(); l.classList.remove('over');
          const id = e.dataTransfer.getData('text/plain'), p = ps.find((x) => x.id === id); if (!p) return;
          try {
            if (!l.dataset.lane && !p.followed) { await rpc('portal_follow', { p_account: S.acct.account_id, p_project: id, p_on: true }); p.followed = true; }
            await rpc('portal_stage_set', { p_account: S.acct.account_id, p_project: id, p_stage: l.dataset.lane || null }); minePage();
          } catch (er) { toast(er.message); }
        };
      });
    }
    main.querySelectorAll('[data-stage]').forEach((sel) => sel.onchange = async () => {
      try { await rpc('portal_stage_set', { p_account: S.acct.account_id, p_project: sel.dataset.stage, p_stage: sel.value || null }); toast('Saved.'); minePage(); }
      catch (e) { toast(e.message); }
    });
  }

  // My criteria: a short walk-through. The result drives Top opportunities on the map.
  async function criteriaPage() {
    const ps = await projects();
    if (!has('criteria')) { main.innerHTML = `<h1>My criteria</h1><div class="note">Saved criteria come with <b>Pro</b>. Tell Zoned your towns, project types and stages once, and Top opportunities fills itself with new matches. <a href="${CFG.site}/pricing/">See plans</a></div>`; return; }
    const saved = await rpc('portal_criteria_get', { p_account: S.acct.account_id });
    const towns = [...new Set(ps.map((p) => p.city).filter(Boolean))].sort();
    const ctypes = [...new Set(ps.map((p) => p.type).filter((t) => t && !NOT_COMMERCIAL.has(t)))].sort();
    const d = { towns: new Set(saved?.towns || []), types: new Set(saved?.types || []), st: new Set(saved?.statuses?.length ? saved.statuses : ['review', 'approved']), bounds: saved?.bounds || null, alerts: !!saved?.alerts };
    const ST = [['review', 'In review'], ['approved', 'Approved'], ['building', 'Under construction'], ['done', 'Open or finished']];
    const STEPS = [['Choose your towns', 'Pick the towns you work in. Leave all unchecked to cover every town.'],
      ['Choose your project types', 'Pick the kinds of projects you want. Leave all unchecked for every commercial type.'],
      ['Choose your stages', 'Most people want projects still in review or approved, before construction starts.'],
      ['Narrow it to an area (optional)', 'Move and zoom the map to the area you care about, then press Use this view. Skip this step to cover the whole market.'],
      ['Get told about new matches', 'Review your choices, then save.']];
    let step = 0, cmap = null;
    const draft = () => ({ towns: [...d.towns], types: [...d.types], statuses: [...d.st], bounds: d.bounds });
    const nm = () => ps.filter((p) => matches(p, draft())).length;
    const list = (name, items, set) => `<div class="chks">${items.map(([k, v]) => `<label class="chk"><input type="checkbox" name="${name}" value="${esc(k)}" ${set.has(k) ? 'checked' : ''}> ${esc(v)}</label>`).join('')}</div>`;
    const sum = (set, all) => set.size ? [...set].join(', ') : all;
    async function render() {
      if (cmap) { cmap.remove(); cmap = null; }
      const [h, t] = STEPS[step];
      const body = [() => list('towns', towns.map((x) => [x, x]), d.towns), () => list('types', ctypes.map((x) => [x, x]), d.types), () => list('st', ST, d.st),
        () => '<div id="cm" class="cmap"></div><p class="small" id="cat"></p><div class="crbtns"><button type="button" class="ghost" id="cuse">Use this view</button><button type="button" class="ghost" id="cclr">Cover the whole market</button></div>',
        () => `<dl class="mini"><dt>Towns</dt><dd>${esc(sum(d.towns, 'All towns'))}</dd><dt>Types</dt><dd>${esc(sum(d.types, 'All commercial types'))}</dd>
          <dt>Stages</dt><dd>${esc(ST.filter(([k]) => d.st.has(k)).map(([, v]) => v).join(', ') || 'In review, Approved')}</dd><dt>Area</dt><dd>${d.bounds ? 'The area you chose on the map' : 'Whole market'}</dd></dl>
          <label class="crrow"><input type="checkbox" id="cal" ${d.alerts ? 'checked' : ''}> Alert me the same day a new match is posted <span class="muted small">(we save this now; alerts switch on when they launch)</span></label>
          <p class="muted small">New matches are tagged <span class="tag ok">New</span> for a week. Project size isn't a choice yet because city filings don't list one.</p>`][step]();
      main.innerHTML = `<div class="kicker">Step ${step + 1} of ${STEPS.length}</div><h1>${h}</h1><p class="soft">${t}</p>
        <div class="crwiz">${body}</div>
        <p class="crcount" id="cn"></p>
        <div class="crbtns">${step ? '<button class="ghost" id="cback">Back</button>' : ''}${step < STEPS.length - 1 ? '<button class="btn" id="cnext">Next</button>' : '<button class="btn" id="csave">Save my criteria</button>'}
          ${saved || step === STEPS.length - 1 ? '<button class="ghost" id="creset">Start over with the default view</button>' : ''}</div>`;
      const upd = () => { $('#cn').textContent = `${nm()} project${nm() === 1 ? '' : 's'} match so far.`; };
      upd();
      main.querySelectorAll('.chks input').forEach((i) => i.onchange = () => { const set = { towns: d.towns, types: d.types, st: d.st }[i.name]; i.checked ? set.add(i.value) : set.delete(i.value); upd(); });
      if ($('#cal')) $('#cal').onchange = (e) => { d.alerts = e.target.checked; };
      if ($('#cback')) $('#cback').onclick = () => { step--; render(); };
      if ($('#cnext')) $('#cnext').onclick = () => { step++; render(); };
      $('#creset')?.addEventListener('click', async () => { try { await rpc('portal_criteria_clear', { p_account: S.acct.account_id }); toast('Back to the default view.'); location.hash = '#/map'; } catch (e) { toast(e.message); } });
      if ($('#csave')) $('#csave').onclick = async () => {
        try {
          await rpc('portal_criteria_set', { p_account: S.acct.account_id, p_towns: [...d.towns], p_types: [...d.types], p_statuses: [...d.st], p_bounds: d.bounds, p_alerts: d.alerts });
          S.mv = 'top'; toast('Saved. Top opportunities now follows your criteria.'); location.hash = '#/map';
        } catch (er) { toast(er.hint === 'plan' ? 'Saved criteria come with Pro.' : er.message); }
      };
      if (step === 3) {
        try { await loadMapLib(); } catch (e) { $('#cm').innerHTML = `<p class="err" style="padding:16px">${esc(e.message)}</p>`; return; }
        if (!$('#cm')) return;
        cmap = new maplibregl.Map({ container: 'cm', style: 'https://tiles.openfreemap.org/styles/positron', attributionControl: { compact: true } });
        cmap.addControl(new maplibregl.NavigationControl({ showCompass: false }));
        const box = d.bounds ? [[d.bounds[0], d.bounds[1]], [d.bounds[2], d.bounds[3]]] : (() => { const l = ps.filter((p) => p.geometry).map((p) => bbox(p.geometry)); const a = l.reduce((m, b) => [Math.min(m[0], b[0]), Math.min(m[1], b[1]), Math.max(m[2], b[2]), Math.max(m[3], b[3])], [180, 90, -180, -90]); return [[a[0], a[1]], [a[2], a[3]]]; })();
        cmap.fitBounds(box, { padding: 30, duration: 0 });
        const say = () => { $('#cat').textContent = d.bounds ? 'Using the area you set. Projects outside it won\'t show.' : 'Covering the whole market.'; };
        say();
        $('#cuse').onclick = () => { const v = cmap.getBounds(), r = (n) => Math.round(n * 1e5) / 1e5; d.bounds = [r(v.getWest()), r(v.getSouth()), r(v.getEast()), r(v.getNorth())]; say(); upd(); };
        $('#cclr').onclick = () => { d.bounds = null; say(); upd(); };
      }
    }
    render();
  }

  async function week() {
    const ps = await projects();
    const today = iso(), soon = iso(45), recent = iso(-14);
    const count = (s) => ps.filter((p) => p.status === s).length;
    const changed = ps.filter((p) => (p.last_seen || '') >= iso(-7)).length;
    const events = [];
    ps.forEach((p) => (p.milestones || []).forEach((m) => events.push({ ...m, p })));
    const meetings = (await rpc('portal_meetings', { p_account: S.acct.account_id })) || [];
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
      <section class="card wkcal" id="wk"></section>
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
    // Calendar week: meetings (with agenda links and the projects on each agenda) and project milestones, on their days.
    const byId = Object.fromEntries(ps.map((p) => [p.id, p]));
    const onAgenda = new Set(meetings.flatMap((m) => (m.projects || []).map((id) => m.date + id)));
    const evs = [...meetings.map((m) => ({ ...m, kind: 'meeting' })), ...events.filter((e) => !onAgenda.has(e.date + e.p.id)).map((e) => ({ date: e.date, kind: 'project', label: e.label, p: e.p, body: e.body }))];
    const monOff = -((new Date().getDay() + 6) % 7);
    const wkday = (d) => { const [y, m, dd] = d.split('-'); return `${['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'][new Date(+y, +m - 1, +dd).getDay()]} ${MON[+m - 1]} ${+dd}`; };
    const evHtml = (e) => e.kind === 'project'
      ? `<a class="ev pj" href="#/p/${esc(e.p.id)}"><b>${esc(e.label)}</b><span class="small muted">${esc(e.p.title)}${e.p.city ? ' · ' + esc(e.p.city) : ''}</span></a>`
      : `<details class="ev mt"><summary><b>${esc(e.city)} ${esc(e.body)}</b><span class="small muted">${esc(e.time || '')}${e.confirmed ? '' : ' · expected'}</span></summary>
          <div class="evbody small">${e.highlights ? `<p>${esc(e.highlights)}</p>` : ''}
          ${(e.projects || []).filter((id) => byId[id]).map((id) => `<a class="link" href="#/p/${esc(id)}">${esc(byId[id].title)}</a>`).join('<br>')}
          ${e.agenda ? `<p style="margin-top:6px"><a href="${esc(e.agenda)}" rel="noopener" target="_blank">City agenda</a> <span class="muted">(the city's posting is the official record)</span></p>` : ''}</div></details>`;
    S.wk = S.wk || 0;
    const calDraw = () => {
      const days = Array.from({ length: 7 }, (_, i) => iso(monOff + 7 * S.wk + i));
      const inWeek = days.reduce((n, d) => n + evs.filter((e) => e.date === d).length, 0);
      const next = evs.map((e) => e.date).filter((d) => d > days[6]).sort()[0];
      $('#wk').innerHTML = `<div class="wkhead"><h2>${S.wk === 0 ? 'This week' : `Week of ${day(days[0])}`}</h2><span class="grow"></span>
          <button class="ghost small" data-w="-1" aria-label="Previous week">‹ Prev</button><button class="ghost small" data-w="0">This week</button><button class="ghost small" data-w="1" aria-label="Next week">Next ›</button></div>
        <div class="wkgrid">${days.map((d) => `<div class="wkday ${d === today ? 'today' : ''}"><div class="wkdate">${wkday(d)}</div>${evs.filter((e) => e.date === d).sort((a, b) => (a.kind > b.kind) - (a.kind < b.kind)).map(evHtml).join('') || '<div class="muted small">Nothing dated</div>'}</div>`).join('')}</div>
        ${inWeek ? '' : `<p class="muted small">Nothing dated this week.${next ? ` <button class="ghost small" id="wknext">Jump to ${esc(day(next))}</button>` : ''}</p>`}`;
      main.querySelectorAll('[data-w]').forEach((b) => b.onclick = () => { S.wk = b.dataset.w === '0' ? 0 : S.wk + +b.dataset.w; calDraw(); });
      if ($('#wknext')) $('#wknext').onclick = () => { const t = new Date(next + 'T12:00:00'), n = new Date(); n.setHours(12, 0, 0, 0); S.wk = Math.floor(Math.round((t - n) / 864e5 - monOff) / 7); calDraw(); };
    };
    calDraw();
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
    let shownRows = [];
    const draw = () => {
      const f = S.f, q = f.q.toLowerCase();
      const rows = shownRows = ps.filter((p) => (f.city === 'All' || p.city === f.city)
        && (!search || ((!f.type || p.type === f.type) && (!f.status || p.status === f.status)
          && (!q || [p.title, p.address, p.summary, p.id, p.application_no, ...(p.parcels || []), ...(p.parties || []).map((x) => x.name)].join(' ').toLowerCase().includes(q)))));
      $('#rows').innerHTML = rows.map((p) => `<tr><td><a class="link" href="#/p/${esc(p.id)}">${esc(p.title)}</a><div class="muted small">${esc(p.address || '')}</div></td>
        <td>${esc(p.city || '')}</td><td>${esc(p.type || '')}</td><td>${chip(p.status)}</td><td class="small" style="font-family:var(--mono)">${day(p.last_seen)}</td><td>${followBtn(p)}</td></tr>`).join('')
        || '<tr><td colspan="6" class="muted">No projects match.</td></tr>';
      $('#n').textContent = `${rows.length} of ${ps.length}`;
      $('#exs').textContent = `Export this list (${rows.length})`; $('#exf').textContent = `Export favorites (${ps.filter((p) => p.followed).length})`;
      main.querySelectorAll('[data-city]').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.city === f.city)));
      wireFollow(draw);
    };
    main.innerHTML = `<h1>Projects</h1>
      <div class="filters">${cities.map((c) => `<button class="pill" data-city="${esc(c)}">${esc(c)}</button>`).join('')}</div>
      ${search ? `<div class="filters"><input class="field search" id="q" type="search" placeholder="Search names, addresses, applicants, parcel numbers" aria-label="Search projects" value="${esc(S.f.q)}">
        <select class="field" id="ty" aria-label="Type"><option value="">All types</option>${types.map((t) => `<option ${t === S.f.type ? 'selected' : ''}>${esc(t)}</option>`).join('')}</select>
        <select class="field" id="st" aria-label="Status"><option value="">All statuses</option>${Object.entries(STATUS).map(([k, v]) => `<option value="${k}" ${k === S.f.status ? 'selected' : ''}>${v}</option>`).join('')}</select></div>`
      : '<div class="note">Brief shows every project, newest first, by town. Search, filters and downloads come with <b>Pro</b>.</div>'}
      <div class="exbar"><p class="muted small" id="n"></p><span class="grow"></span>
        <button class="ghost small" id="exs" title="Downloads the projects listed below, with your town, search and filter choices applied"></button>
        <button class="ghost small" id="exf" title="Downloads every project you've starred"></button></div>
      <p class="muted small" id="exh">Export this list downloads exactly the projects shown below, with your filters applied. Export favorites downloads the projects you've starred.</p>
      <div class="tablebox"><table><thead><tr><th style="width:40%">Project</th><th>Town</th><th>Type</th><th>Status</th><th>Updated</th><th>Follow</th></tr></thead><tbody id="rows"></tbody></table></div>`;
    main.querySelectorAll('[data-city]').forEach((b) => b.onclick = () => { S.f.city = b.dataset.city; draw(); });
    if (search) {
      $('#q').oninput = (e) => { S.f.q = e.target.value; draw(); };
      $('#ty').onchange = (e) => { S.f.type = e.target.value; draw(); };
      $('#st').onchange = (e) => { S.f.status = e.target.value; draw(); };
    }
    const dl = (rows, what) => {
      if (!has('downloads')) return toast('Downloads come with Pro.');
      if (!rows.length) return toast(`No ${what} to export.`);
      exportCsv(rows); toast(`Exported ${rows.length} project${rows.length === 1 ? '' : 's'}.`);
    };
    $('#exs').onclick = () => dl(shownRows, 'projects in this list');
    $('#exf').onclick = () => dl(ps.filter((p) => p.followed), 'favorites (tap a star first)');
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

  // ---- first view: the best commercial projects, with names and the next decision meeting, plus export and watch area
  const NOT_COMMERCIAL = new Set(['Housing', 'School', 'Church', 'Road', 'Zoning', 'Annexation', 'Public safety', 'Public works', 'Park', 'Library', 'Utility', 'Government']);
  const AHEAD = { review: 0, approved: 1 };                 // not built yet: the stages a contractor or broker can still act on
  const TOP_N = 8;
  const isCommercial = (p) => !!p.type && !NOT_COMMERCIAL.has(p.type);
  // Commercial, not built yet. Soonest decision meeting first, then under review before approved, then newest.
  const isNew = (p) => (p.first_seen || '') >= iso(-7);
  const STAGES = [['watching', 'Watching'], ['contacted', 'Contacted'], ['bidding', 'Bidding'], ['won', 'Won'], ['lost', 'Lost']];
  // Without saved criteria: commercial, not built yet. With them: the person's own towns, types, stages and optional map area.
  function matches(p, c) {
    if (!p.geometry) return false;
    if (!c) return isCommercial(p) && p.status in AHEAD;
    if (!(c.statuses?.length ? c.statuses : ['review', 'approved']).includes(p.status)) return false;
    if (c.towns?.length && !c.towns.includes(p.city)) return false;
    if (!(c.types?.length ? c.types.includes(p.type) : isCommercial(p))) return false;
    if (c.bounds) { const b = bbox(p.geometry), x = (b[0] + b[2]) / 2, y = (b[1] + b[3]) / 2; if (x < c.bounds[0] || x > c.bounds[2] || y < c.bounds[1] || y > c.bounds[3]) return false; }
    return true;
  }
  function topPicks(ps, c) {
    return ps.filter((p) => matches(p, c))
      .sort((a, b) => (a.next_meeting?.date || '9999').localeCompare(b.next_meeting?.date || '9999')
        || (AHEAD[a.status] ?? 2) - (AHEAD[b.status] ?? 2) || (b.last_seen || '').localeCompare(a.last_seen || ''))
      .slice(0, TOP_N);
  }
  const partyOf = (p, role) => (p.parties || []).filter((x) => x.role === role);
  const partyHtml = (p, role) => partyOf(p, role).map((x) => `${esc(x.name)}${x.sample ? ' <span class="tag">sample</span>' : ''}`).join(', ') || '<span class="muted">Not on file yet</span>';
  const meetingHtml = (p) => p.next_meeting
    ? `${esc(day(p.next_meeting.date))} · ${esc(p.next_meeting.body)} <span class="tag ${p.next_meeting.confirmed ? 'ok' : ''}">${p.next_meeting.confirmed ? 'confirmed' : 'expected'}</span>`
    : `<span class="muted">${p.status === 'review' ? 'No public meeting listed' : 'Approved'}</span>`;

  const csvCell = (v) => { let t = String(v ?? ''); if (/^[=+\-@\t\r]/.test(t)) t = "'" + t; return /[",\n\r]/.test(t) ? '"' + t.replace(/"/g, '""') + '"' : t; };
  const contactsText = (p, role) => partyOf(p, role).flatMap((x) => (x.contacts || []).map((c) => c.value)).join('; ');
  function exportCsv(rows) {
    const who = S.me?.user?.email || '';
    const head = ['Project', 'Town', 'Type', 'Status', 'Address', 'Applicant', 'General contractor', 'Applicant business contact', 'General contractor business contact',
      'Next decision meeting', 'Deciding body', 'Meeting confirmed', 'Application no.', 'City source', 'Zoned page'];
    const lines = [
      `# Zoned export for ${who} (${S.acct.name}), ${iso()}. Licensed for the named reader only. Do not share or resell.`,
      '# Business contact details come from public filings and records. You are responsible for following CAN-SPAM, TCPA and Do Not Call rules when you use them. To ask for a contact to be removed: privacy@intheworksnews.com.',
      head.map(csvCell).join(','),
      ...rows.map((p) => [p.title, p.city, p.type, STATUS[p.status] || p.status, p.address,
        partyOf(p, 'applicant').map((x) => x.name).join('; '), partyOf(p, 'general_contractor').map((x) => x.name).join('; '),
        has('contacts') ? contactsText(p, 'applicant') : '', has('contacts') ? contactsText(p, 'general_contractor') : '',
        p.next_meeting?.date || '', p.next_meeting?.body || '', p.next_meeting ? (p.next_meeting.confirmed ? 'yes' : 'expected') : '',
        p.application_no, (p.sources || [])[0]?.url || '', `${CFG.site}/app/#/p/${p.id}`].map(csvCell).join(','))];
    const a = Object.assign(document.createElement('a'), {
      href: URL.createObjectURL(new Blob(['\ufeff' + lines.join('\r\n') + '\r\n'], { type: 'text/csv;charset=utf-8' })),
      download: `zoned-${S.acct.corridor}-${iso()}.csv` });
    document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 4000);
  }

  async function mapPage() {
    const ps = await projects();
    const towns = [...new Set(ps.map((p) => p.city).filter(Boolean))].sort();
    const mf = S.mf || (S.mf = { towns: new Set(), status: new Set(MAP_STATUS.map(([k]) => k)) });
    if (!S.mv) S.mv = 'top';
    const placed = ps.filter((p) => p.geometry).map((p) => ({ p, b: bbox(p.geometry) }));
    const crit = has('criteria') ? await rpc('portal_criteria_get', { p_account: S.acct.account_id }) : null;
    const picks = topPicks(ps, crit);
    const nMatch = ps.filter((p) => matches(p, crit)).length;
    const count = (k) => ps.filter((p) => p.status === k && (!mf.towns.size || mf.towns.has(p.city))).length;
    main.innerHTML = `<div class="maptool"><div class="viewsw" role="group" aria-label="View"><button class="pill" data-v="top">Top opportunities</button><button class="pill" data-v="all">All projects</button></div>
        <a class="ghost small" href="#/criteria">${crit ? 'Edit my criteria' : 'Set my criteria'}</a></div>
      <div class="mapgrid">
        <div class="mapbox"><div id="map" role="region" aria-label="Project map"></div></div>
        <aside class="mapside">
          <h2 id="sh" class="sidehead"></h2>
          <div id="filters">
            <details class="townsel" id="towns"><summary class="field"><span id="townlbl"></span></summary>
              <div class="townmenu">${towns.map((t) => `<label><input type="checkbox" value="${esc(t)}" ${mf.towns.has(t) ? 'checked' : ''}> ${esc(t)}</label>`).join('')}
                <button type="button" class="ghost small" id="alltowns">All towns</button></div></details>
            <div class="stgrid" role="group" aria-label="Filter by status">${[MAP_STATUS.slice(0, 2), MAP_STATUS.slice(2)].map((row) => `<div class="strow">${row.map(([k, v]) =>
              `<label class="stchip"><input type="checkbox" value="${k}" ${mf.status.has(k) ? 'checked' : ''}><span class="dot" style="background:${MAP_COLOR[k]}"></span>${v} <b data-n="${k}"></b></label>`).join('')}</div>`).join('')}</div>
          </div>
          <p class="muted small" id="mn"></p>
          <ol class="mlist" id="ml"></ol>
        </aside>
      </div>`;
    const keep = (p) => mf.status.has(p.status) && (!mf.towns.size || mf.towns.has(p.city));
    let map;
    const fitTo = (list) => {
      if (!map || !list.length) return;
      const all = list.reduce((a, { b }) => [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[2], b[2]), Math.max(a[3], b[3])], [180, 90, -180, -90]);
      map.fitBounds([[all[0], all[1]], [all[2], all[3]]], { padding: 40, duration: 0, maxZoom: 15 });
    };
    let pins = [];
    const draw = () => {
      const top = S.mv === 'top';
      main.querySelectorAll('[data-v]').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.v === S.mv)));
      $('#filters').hidden = top;
      $('#townlbl').textContent = !mf.towns.size ? 'All towns' : mf.towns.size <= 2 ? [...mf.towns].join(', ') : `${mf.towns.size} towns`;
      main.querySelectorAll('[data-n]').forEach((b) => b.textContent = count(b.dataset.n));
      const shown = top ? placed.filter((x) => picks.includes(x.p)) : placed.filter((x) => keep(x.p));
      pins.forEach((m) => m.remove()); pins = [];
      if (map && top) shown.forEach(({ p, b }) => {
        const el = document.createElement('a'); el.className = 'pin'; el.href = '#/p/' + p.id; el.textContent = String(picks.indexOf(p) + 1);
        el.setAttribute('aria-label', `${picks.indexOf(p) + 1}: ${p.title}`);
        pins.push(new maplibregl.Marker({ element: el }).setLngLat([(b[0] + b[2]) / 2, (b[1] + b[3]) / 2]).addTo(map));
      });
      if (map && map.getSource('p')) map.getSource('p').setData({ type: 'FeatureCollection', features: shown.filter(({ p }) => !top || p.geometry.type !== 'Point').map(({ p }) => ({ type: 'Feature', id: p.id, geometry: p.geometry, properties: { id: p.id, title: p.title, status: p.status } })) });
      if (top) {
        $('#sh').textContent = crit ? `${nMatch} project${nMatch === 1 ? '' : 's'} match your criteria` : 'Top commercial opportunities';
        $('#mn').textContent = `Top ${picks.length} of ${nMatch} with a mapped location`;
        $('#ml').className = 'mlist picks';
        $('#ml').innerHTML = picks.map((p, i) => `<li><span class="rk">${i + 1}</span><div>
          <a class="link" href="#/p/${esc(p.id)}">${esc(p.title)}</a>${isNew(p) ? ' <span class="tag ok">New</span>' : ''}
          <div class="muted small">${esc(p.city || '')} · ${esc(p.type || '')} · ${chip(p.status)}</div>
          <dl class="mini"><dt>Applicant</dt><dd>${partyHtml(p, 'applicant')}</dd><dt>Contractor</dt><dd>${partyHtml(p, 'general_contractor')}</dd><dt>Next meeting</dt><dd>${meetingHtml(p)}</dd></dl></div></li>`).join('')
          || `<li class="muted small">${crit ? 'Nothing matches your criteria right now. New matches will show here.' : 'No commercial projects are waiting on a decision right now.'}</li>`;
      } else {
        let inView = shown;
        if (map) {
          const v = map.getBounds(), w = v.getWest(), so = v.getSouth(), e = v.getEast(), n = v.getNorth();
          inView = shown.filter(({ b }) => b[0] <= e && b[2] >= w && b[1] <= n && b[3] >= so);
        }
        const rows = inView.map((x) => x.p);
        const off = ps.filter((p) => !p.geometry && keep(p)).length;
        $('#sh').textContent = `${rows.length} project${rows.length === 1 ? '' : 's'} on screen`;
        $('#mn').textContent = off ? `${off} not on the map yet` : '';
        $('#ml').className = 'mlist';
        $('#ml').innerHTML = rows.map((p) => `<li><a class="link" href="#/p/${esc(p.id)}"><span class="dot" style="background:${MAP_COLOR[p.status] || '#999'}"></span>${esc(p.title)}</a>
          <div class="muted small">${esc(p.city || '')}${p.type ? ' · ' + esc(p.type) : ''}</div></li>`).join('') || '<li class="muted small">Nothing here. Zoom out or move the map.</li>';
      }
    };
    main.querySelectorAll('[data-v]').forEach((b) => b.onclick = () => { S.mv = b.dataset.v; draw(); fitTo(S.mv === 'top' ? placed.filter((x) => picks.includes(x.p)) : placed); });
    main.querySelectorAll('#towns input').forEach((i) => i.onchange = () => { i.checked ? mf.towns.add(i.value) : mf.towns.delete(i.value); draw(); });
    $('#alltowns').onclick = () => { mf.towns.clear(); main.querySelectorAll('#towns input').forEach((i) => i.checked = false); draw(); };
    document.addEventListener('click', function close(e) { const d = $('#towns'); if (!d) return document.removeEventListener('click', close); if (!d.contains(e.target)) d.open = false; });
    main.querySelectorAll('.stgrid input').forEach((i) => i.onchange = () => { i.checked ? mf.status.add(i.value) : mf.status.delete(i.value); draw(); });

    draw();
    try { await loadMapLib(); } catch (e) { $('#map').innerHTML = `<p class="err" style="padding:16px">${esc(e.message)}. The list still works.</p>`; return; }
    if (!$('#map')) return;   // left the page while the map loaded
    map = new maplibregl.Map({ container: 'map', style: 'https://tiles.openfreemap.org/styles/positron', attributionControl: { compact: true } });
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }));
    fitTo(S.mv === 'top' ? placed.filter((x) => picks.includes(x.p)) : placed);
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
    map.on('moveend', () => { if (S.mv === 'all') draw(); });
  }

  async function projectPage(id) {
    const p = (await projects()).find((x) => x.id === id);
    if (!p) { main.innerHTML = '<p>That project isn\'t in your corridor. <a href="#/projects">All projects</a></p>'; return; }
    const d = p.decider || {};
    const ws = has('workspace') ? await rpc('portal_workspace', { p_account: S.acct.account_id }) : { notes: {}, stages: {} };
    const ms = (p.milestones || []).map((m) => `<div class="row"><div class="when">${day(m.date)}</div><div>${esc(m.label)}${m.body ? `<div class="muted small">${esc(m.body)}</div>` : ''}</div></div>`).join('');
    const src = (p.sources || []).map((s) => `<div class="row"><div class="when">${day(s.date)}</div><div><a href="${esc(s.url)}" rel="noopener" target="_blank">${esc(s.label || 'City document')}</a></div></div>`).join('');
    const ut = S.acct.corridor === 'lehi';
    const parcels = (p.parcels || []).map((n) => ut ? `<a href="https://www.utahcounty.gov/LandRecords/Property.asp?av_serial=${encodeURIComponent(String(n).replace(/\D/g, ''))}" rel="noopener" target="_blank">${esc(n)}</a>` : esc(n)).join(', ');
    const map = p.address ? `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(p.address + (p.city ? ', ' + p.city : ''))}` : '';
    const contactLine = (c) => c.kind === 'email' ? `<a href="mailto:${esc(c.value)}">${esc(c.value)}</a>` : c.kind === 'website' ? `<a href="${esc(c.value)}" rel="noopener">${esc(c.value)}</a>` : esc(c.value);
    const parties = (p.parties || []).map((x) => `<div style="margin-bottom:8px"><span class="muted small">${esc(ROLE[x.role] || x.role)}</span><div>${esc(x.name)}${x.sample ? ' <span class="tag">sample</span>' : ''}</div>
      ${x.contacts?.length ? `<div class="contact small">${x.contacts.map((c) => `${contactLine(c)}${c.label ? ` <span class="muted">(${esc(c.label)})</span>` : ''}`).join(' · ')}</div>` : ''}</div>`).join('');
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
        ${has('workspace') ? `<section class="card"><h2>Your workspace</h2>
          <label class="small muted" for="pstage">Pipeline stage${ws.shared ? ' (shared with your team)' : ''}</label>${stageSel(p.id, ws.stages[p.id]?.stage).replace('class="field stage"', 'class="field stage" id="pstage"')}
          <label class="small muted" for="pnote" style="display:block;margin-top:10px">Private note</label>
          <textarea class="field" id="pnote" rows="5" maxlength="4000" placeholder="Who you called, what to bid, anything to remember">${esc(ws.notes[p.id] || '')}</textarea>
          <button class="btn" id="pnsave" style="margin-top:8px">Save note</button></section>` : ''}
        <section class="card"><h2>Details</h2><dl>
          ${p.address ? `<div class="kv"><dt>Address</dt><dd>${esc(p.address)}${map ? ` · <a href="${map}" rel="noopener" target="_blank">Map</a>` : ''}</dd></div>` : ''}
          ${parcels ? `<div class="kv"><dt>Parcels</dt><dd>${parcels}</dd></div>` : ''}
          ${p.application_no ? `<div class="kv"><dt>City application</dt><dd>${esc(p.application_no)}</dd></div>` : ''}
          ${p.location_note ? `<div class="kv"><dt>Location</dt><dd class="small soft">${esc(p.location_note)}</dd></div>` : ''}
          <div class="kv"><dt>Who decides</dt><dd>${esc(d.body || 'City staff')}${d.next ? `<div class="small soft">Next: ${esc(d.next)}</div>` : ''}
            ${d.comment ? `<div class="small muted">${esc(d.comment)}</div>` : ''}</dd></div></dl></section>
        <section class="card"><h2>Names on the filings</h2>${parties || '<p class="soft small">Applicant and engineer names appear here as they are read from city filings.</p>'}${contactNote}</section>
      </aside></div>`;
    const ps0 = main.querySelector('#pstage');
    if (ps0) ps0.onchange = async () => { try { await rpc('portal_stage_set', { p_account: S.acct.account_id, p_project: p.id, p_stage: ps0.value || null }); toast('Saved.'); } catch (e) { toast(e.message); } };
    const pn = main.querySelector('#pnsave');
    if (pn) pn.onclick = async () => { try { await rpc('portal_note_set', { p_account: S.acct.account_id, p_project: p.id, p_body: main.querySelector('#pnote').value }); toast('Note saved.'); } catch (e) { toast(e.message); } };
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
