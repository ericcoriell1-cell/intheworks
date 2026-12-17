// In the Works site worker.
// Runs first on every request (wrangler.jsonc "run_worker_first": true) and otherwise passes
// through to the static files in public/.
//
// Zoned host: requests to env.ZONED_HOST (zoned.intheworksnews.com) are served from public/zoned/,
// so zoned.intheworksnews.com/pricing/ = public/zoned/pricing/index.html. Hosts in ZONED_ALIASES
// (zonedintel.com) 301 to ZONED_HOST. With ZONED_REDIRECT = "1", intheworksnews.com/zoned/*
// forwards to ZONED_HOST too. /api/* works on every host.
//
// GET  /api/calendar/<corridor>.ics?cat=..&town=..  ->  filtered calendar feed (src/calendar.js)
// GET  /api/zoned/calendar/<token>.ics  ->  a Zoned subscriber's private feed (src/zoned_calendar.js)
// POST /api/request  ->  stores a "bring In the Works to my city" request in D1.
//
// Preview hosts (*.workers.dev: one preview URL per branch from Workers Builds) are the staging
// site: every page carries a "Preview" bar and noindex, /zoned/ is served in place instead of
// forwarding to the live Zoned host, the Zoned calendar feed reads the STAGING Supabase project,
// and /api/request answers without writing to the live D1 database.
// View requests in the Cloudflare dashboard: Storage & Databases → D1 → intheworks → Console:
//   SELECT lower(city) AS city, upper(state) AS state, count(*) AS n
//   FROM city_requests GROUP BY 1, 2 ORDER BY n DESC;

import { calendarFeed } from './calendar.js';
import { zonedCalendarFeed } from './zoned_calendar.js';

const SCHEMA = `CREATE TABLE IF NOT EXISTS city_requests (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  city TEXT NOT NULL,
  state TEXT NOT NULL,
  email TEXT NOT NULL,
  role TEXT,
  note TEXT,
  location TEXT,
  country TEXT
)`;

const ROLES = new Set(['resident', 'trades', 'real-estate', 'business', 'other']);
const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;

function clean(v, max) {
  return String(v ?? '').replace(/\s+/g, ' ').trim().slice(0, max);
}

function reply(request, status, body) {
  const wantsJson = (request.headers.get('Accept') || '').includes('application/json');
  if (wantsJson) {
    return new Response(JSON.stringify(body), {
      status,
      headers: { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' }
    });
  }
  // Plain HTML form post (JavaScript off): send them back to the page.
  const target = body.ok ? '/?requested=1' : '/request/?error=1';
  return Response.redirect(new URL(target, request.url).toString(), 303);
}

async function handleRequest(request, env) {
  let data;
  const type = request.headers.get('Content-Type') || '';
  try {
    data = type.includes('application/json')
      ? await request.json()
      : Object.fromEntries(await request.formData());
  } catch {
    return reply(request, 400, { ok: false, error: "We couldn't read that form." });
  }

  // Honeypot: real people never fill this hidden field. Pretend success.
  if (clean(data.website, 200)) return reply(request, 200, { ok: true, city: clean(data.city, 80) });
  // Previews check the form end to end but never write to the live database.
  if (env.PREVIEW === '1') return reply(request, 200, { ok: true, city: clean(data.city, 80), preview: true });

  const row = {
    city: clean(data.city, 80),
    state: clean(data.state, 40),
    email: clean(data.email, 120).toLowerCase(),
    role: ROLES.has(data.role) ? data.role : 'other',
    note: clean(data.note, 600),
    location: clean(data.location, 40),
    country: request.cf?.country || ''
  };
  if (!row.city || !row.state) return reply(request, 400, { ok: false, error: 'Please add a city and state.' });
  if (!EMAIL.test(row.email)) return reply(request, 400, { ok: false, error: 'Please enter a valid email address.' });

  try {
    await env.DB.prepare(SCHEMA).run();
    // One vote per email per city: a repeat just updates the note.
    const dup = await env.DB.prepare(
      'SELECT id FROM city_requests WHERE email = ?1 AND lower(city) = lower(?2) AND lower(state) = lower(?3)'
    ).bind(row.email, row.city, row.state).first();
    if (dup) {
      await env.DB.prepare('UPDATE city_requests SET note = ?1, role = ?2 WHERE id = ?3')
        .bind(row.note, row.role, dup.id).run();
    } else {
      await env.DB.prepare(
        'INSERT INTO city_requests (city, state, email, role, note, location, country) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7)'
      ).bind(row.city, row.state, row.email, row.role, row.note, row.location, row.country).run();
    }
  } catch (err) {
    console.error('city request failed', err);
    return reply(request, 500, { ok: false, error: "Sorry, that didn't go through." });
  }
  return reply(request, 200, { ok: true, city: row.city });
}

// True on Workers Builds preview URLs (and the workers.dev address), never on the live domains.
export function isPreview(url, env = {}) {
  return env.PREVIEW === '1' || url.hostname.toLowerCase().endsWith('.workers.dev');
}

// Preview responses: noindex everywhere, plus a small fixed bar on HTML pages.
const PREVIEW_BAR = '<div style="position:fixed;left:0;right:0;bottom:0;z-index:2147483647;padding:6px 12px;'
  + 'background:#b45309;color:#fff;font:600 13px/1.4 system-ui,sans-serif;text-align:center">'
  + 'Preview \u2014 not the live site. Data and sign-ins use the staging database.</div>';

function markPreview(res) {
  const h = new Headers(res.headers);
  h.set('X-Robots-Tag', 'noindex, nofollow');
  const out = new Response(res.body, { status: res.status, statusText: res.statusText, headers: h });
  if (!(h.get('Content-Type') || '').includes('text/html')) return out;
  return new HTMLRewriter().on('body', { element(el) { el.append(PREVIEW_BAR, { html: true }); } }).transform(out);
}

function zonedRoute(request, env, url) {
  const host = url.hostname.toLowerCase();
  const zhost = (env.ZONED_HOST || '').toLowerCase();
  const aliases = (env.ZONED_ALIASES || '').toLowerCase().split(',').map(s => s.trim()).filter(Boolean);
  if (zhost && aliases.includes(host)) {
    return Response.redirect(`https://${zhost}${url.pathname}${url.search}`, 301);
  }
  if (zhost && host === zhost && !url.pathname.startsWith('/api/')) {
    const inner = new URL(url);
    inner.pathname = '/zoned' + url.pathname;
    return env.ASSETS.fetch(new Request(inner, request)).then(res => {
      // Asset redirects (e.g. /zoned/pricing -> /zoned/pricing/) must stay on the Zoned host's paths.
      const loc = res.headers.get('Location');
      if (loc && res.status >= 300 && res.status < 400) {
        const to = new URL(loc, inner);
        if (to.pathname.startsWith('/zoned/')) {
          to.pathname = to.pathname.slice('/zoned'.length);
          const h = new Headers(res.headers);
          h.set('Location', to.pathname + to.search);
          return new Response(res.body, { status: res.status, headers: h });
        }
      }
      return res;
    });
  }
  if (zhost && env.ZONED_REDIRECT === '1' && !isPreview(url, env) && (url.pathname === '/zoned' || url.pathname.startsWith('/zoned/'))) {
    return Response.redirect(`https://${zhost}${url.pathname.slice('/zoned'.length) || '/'}${url.search}`, 301);
  }
  return null;
}

// Free-site pages that moved to a new path (tools/paths.py). Every old URL, /lehi/map/ or
// /lehi/projects/<name>/ and so on, 301s to the same page under the new path, keeping the query;
// browsers keep the #fragment. Data URLs (/data/lehi/..., /api/calendar/lehi.ics) never moved.
const MOVED = { lehi: 'north-utah-county' };

export function movedPage(url) {
  const m = url.pathname.match(/^\/([a-z0-9-]+)(\/.*)?$/);
  if (!m || !MOVED[m[1]]) return null;
  return `${url.origin}/${MOVED[m[1]]}${m[2] || '/'}${url.search}`;
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (!isPreview(url, env)) return route(request, env, url);
    if (url.pathname === '/robots.txt') {
      return new Response('User-agent: *\nDisallow: /\n', { headers: { 'Content-Type': 'text/plain', 'X-Robots-Tag': 'noindex' } });
    }
    const penv = { ...env, SUPABASE_URL: env.STAGING_SUPABASE_URL, SUPABASE_KEY: env.STAGING_SUPABASE_KEY, PREVIEW: '1' };
    return markPreview(await route(request, penv, url));
  }
};

async function route(request, env, url) {
  {
    const z = await zonedRoute(request, env, url);
    if (z) return z;
    const moved = movedPage(url);
    if (moved) return Response.redirect(moved, 301);
    if (url.pathname === '/api/request') {
      if (request.method !== 'POST') return new Response('Method not allowed', { status: 405, headers: { Allow: 'POST' } });
      return handleRequest(request, env);
    }
    const cal = url.pathname.match(/^\/api\/calendar\/([a-z0-9-]+)\.ics$/);
    if (cal) {
      if (request.method !== 'GET' && request.method !== 'HEAD') return new Response('Method not allowed', { status: 405, headers: { Allow: 'GET' } });
      return calendarFeed(request, env, cal[1]);
    }
    const zcal = url.pathname.match(/^\/api\/zoned\/calendar\/([0-9a-f]{64})\.ics$/);
    if (zcal) {
      if (request.method !== 'GET' && request.method !== 'HEAD') return new Response('Method not allowed', { status: 405, headers: { Allow: 'GET' } });
      return zonedCalendarFeed(env, zcal[1]);
    }
    if (url.pathname.startsWith('/api/')) return new Response('Not found', { status: 404 });
    return env.ASSETS.fetch(request);
  }
}
