// Filtered calendar feeds: GET /api/calendar/<corridor>.ics?cat=meetings,projects&town=lehi,eagle-mountain
//
// Reads the same /data/<corridor>/calendar.json the page uses (built by tools/build.py) and returns
// only the chosen categories and towns as an iCalendar feed. Calendar apps (Google, Apple, Outlook)
// subscribe to the URL and re-fetch it on their own schedule, so new items appear automatically.
// Output matches tools/corridor_calendar.py ics() byte for byte when nothing is filtered.
//
// Tiers: every item has `access` ('public' today). Zoned Brief/Pro feeds will add &token=<per-subscriber>
// once the members area exists; a valid token raises the tier so the feed also includes those items.
// Until then any token is ignored and the feed is public-only.

const TIER_RANK = { public: 0, brief: 1, pro: 2 };

const esc = t => String(t ?? '').replace(/\\/g, '\\\\').replace(/;/g, '\\;').replace(/,/g, '\\,').replace(/\n/g, '\\n');

function fold(lines) {
  const enc = new TextEncoder(), dec = new TextDecoder();
  const out = [];
  for (const ln of lines) {
    let b = enc.encode(ln);
    while (b.length > 74) {
      let cut = 74;
      while ((b[cut] & 0xc0) === 0x80) cut--;
      out.push(dec.decode(b.slice(0, cut)));
      const rest = new Uint8Array(b.length - cut + 1);
      rest[0] = 0x20; rest.set(b.slice(cut), 1); b = rest;
    }
    out.push(dec.decode(b));
  }
  return out.join('\r\n') + '\r\n';
}

const ymd = d => d.replace(/-/g, '');
function nextDay(iso) {
  const d = new Date(iso + 'T00:00:00Z'); d.setUTCDate(d.getUTCDate() + 1);
  return d.toISOString().slice(0, 10).replace(/-/g, '');
}

function description(i, cats) {
  const parts = [];
  if (i.time_text) parts.push(i.time_text + '.');
  if (i.summary) parts.push(i.summary);
  for (const p of i.projects || []) parts.push(`Project: ${p.title} ${p.url}`);
  for (const l of i.links || []) parts.push(`${l.label}: ${l.url}`);
  if (i.categories.includes('meetings') && !i.confirmed) parts.push('Date follows the regular schedule; confirm when the agenda posts.');
  return parts.join(' ');
}

export function toIcs(doc, items, name) {
  const stamp = ymd(doc.updated) + 'T000000Z';
  const L = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//In the Works//Calendar//EN', 'CALSCALE:GREGORIAN',
    'METHOD:PUBLISH', `X-WR-CALNAME:${esc(name)}`, 'X-PUBLISHED-TTL:PT12H', 'REFRESH-INTERVAL;VALUE=DURATION:PT12H'];
  for (const i of items) {
    L.push('BEGIN:VEVENT', `UID:${i.id}@intheworksnews.com`, `DTSTAMP:${stamp}`);
    if (i.all_day) {
      const d0 = i.start.slice(0, 10), d1 = i.end ? i.end.slice(0, 10) : d0;
      L.push(`DTSTART;VALUE=DATE:${ymd(d0)}`, `DTEND;VALUE=DATE:${nextDay(d1)}`);
    } else {
      L.push(`DTSTART:${i.start_utc}`);
      if (i.end_utc) L.push(`DTEND:${i.end_utc}`);
    }
    L.push(`SUMMARY:${esc(i.title)}`);
    if (i.location) L.push(`LOCATION:${esc(i.location)}`);
    L.push(`DESCRIPTION:${esc(description(i))}`);
    L.push('CATEGORIES:' + i.categories.map(c => esc(doc.categories[c].label)).join(','));
    const url = i.url || (i.projects && i.projects[0] ? i.projects[0].url : null);
    if (url) L.push(`URL:${url}`);
    L.push('END:VEVENT');
  }
  L.push('END:VCALENDAR');
  return fold(L);
}

const list = v => (v || '').split(',').map(s => s.trim().toLowerCase()).filter(Boolean);

export async function calendarFeed(request, env, corridor) {
  if (!/^[a-z0-9-]+$/.test(corridor)) return new Response('Not found', { status: 404 });
  const url = new URL(request.url);
  const res = await env.ASSETS.fetch(new Request(new URL(`/data/${corridor}/calendar.json`, url)));
  if (!res.ok) return new Response('Not found', { status: 404 });
  const doc = await res.json();

  const cats = list(url.searchParams.get('cat')).filter(c => doc.categories[c]);
  const towns = list(url.searchParams.get('town'));
  const tier = 'public'; // Zoned: look up url.searchParams.get('token') here and raise the tier.
  const items = doc.items.filter(i =>
    (TIER_RANK[i.access || 'public'] ?? 99) <= TIER_RANK[tier] &&
    (!cats.length || i.categories.some(c => cats.includes(c))) &&
    (!towns.length || towns.includes(i.town)));

  let name = doc.name;
  const allCats = Object.keys(doc.categories);
  if (cats.length && cats.length < allCats.length) name += ': ' + cats.map(c => doc.categories[c].label).join(', ');
  if (towns.length && towns.length < doc.towns.length)
    name += ' (' + doc.towns.filter(t => towns.includes(t.slug)).map(t => t.name).join(', ') + ')';

  return new Response(toIcs(doc, items, name), {
    headers: {
      'Content-Type': 'text/calendar; charset=utf-8',
      'Content-Disposition': `inline; filename="${corridor}-calendar.ics"`,
      'Cache-Control': 'public, max-age=3600',
      'Access-Control-Allow-Origin': '*'
    }
  });
}
