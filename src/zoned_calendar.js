// Private Zoned calendar feed: GET /api/zoned/calendar/<64-char token>.ics
//
// The token comes from the portal (Team and billing > Your calendar feed). Supabase checks it with
// public.portal_calendar_feed(): token not rotated, person still on the account, subscription live.
// Returns hearings and other dated milestones for the projects that person follows.
import { toIcs } from './calendar.js';

export async function zonedCalendarFeed(env, token) {
  if (!/^[0-9a-f]{64}$/.test(token) || !env.SUPABASE_URL || !env.SUPABASE_KEY) return new Response('Not found', { status: 404 });
  const res = await fetch(`${env.SUPABASE_URL}/rest/v1/rpc/portal_calendar_feed`, {
    method: 'POST',
    headers: { apikey: env.SUPABASE_KEY, 'Content-Type': 'application/json' },
    body: JSON.stringify({ p_token: token })
  });
  const feed = res.ok ? await res.json() : null;
  if (!feed) return new Response('This calendar link is no longer active.', { status: 404 });
  const site = `https://${env.ZONED_HOST || 'zoned.intheworksnews.com'}`;
  const items = feed.events.map(e => ({
    id: `zoned-${e.project_id}-${e.date}-${e.kind}`.toLowerCase().replace(/[^a-z0-9-]/g, '-'),
    all_day: true, start: e.date, end: e.date,
    title: `${e.label}: ${e.title}`,
    summary: [e.body, e.city].filter(Boolean).join('. '),
    projects: [{ title: e.title, url: `${site}/app/#/p/${e.project_id}` }],
    categories: ['zoned']
  }));
  const doc = { updated: new Date().toISOString().slice(0, 10), categories: { zoned: { label: 'Zoned' } } };
  return new Response(toIcs(doc, items, `Zoned ${feed.market}: projects I follow`), {
    headers: {
      'Content-Type': 'text/calendar; charset=utf-8',
      'Content-Disposition': 'inline; filename="zoned.ics"',
      'Cache-Control': 'private, max-age=1800'
    }
  });
}
