// Shared by the Zoned billing functions. Plain TypeScript with no imports, so it also runs under
// Node for tests (pipeline/tests/test_stripe_map.mjs).

// Stripe price lookup keys. Create one price per key in Stripe (test mode first). Prices approved
// 2026-12-15: Brief $79/mo or $790/yr, Pro $149/mo or $1,490/yr (founding $990/yr, first 20),
// Team $349/mo or $3,490/yr, extra Pro seat $49/mo (yearly seat price: Eric to confirm).
export const PRICES: Record<string, { plan: "brief" | "pro" | "team" | "seat"; interval: "month" | "year"; founding?: boolean }> = {
  zoned_brief_month: { plan: "brief", interval: "month" },
  zoned_brief_year: { plan: "brief", interval: "year" },
  zoned_pro_month: { plan: "pro", interval: "month" },
  zoned_pro_year: { plan: "pro", interval: "year" },
  zoned_pro_founding_year: { plan: "pro", interval: "year", founding: true },
  zoned_team_month: { plan: "team", interval: "month" },
  zoned_team_year: { plan: "team", interval: "year" },
  zoned_seat_month: { plan: "seat", interval: "month" },
  zoned_seat_year: { plan: "seat", interval: "year" },
};

export const CORRIDORS = ["lehi", "jeffersonville"];
export const TRIAL_DAYS = 14;

const iso = (t?: number | null) => (t ? new Date(t * 1000).toISOString() : null);

// A Stripe subscription (any API version from 2025 on: period end lives on the items) -> the
// fields public.stripe_sync() takes.
// deno-lint-ignore no-explicit-any
export function subscriptionFields(sub: any) {
  let plan: string | null = null;
  let interval: string | null = null;
  let founding = false;
  let extraSeats = 0;
  let periodEnd: number | null = sub.current_period_end ?? null;
  for (const item of sub.items?.data ?? []) {
    const key = item.price?.lookup_key ?? "";
    const p = PRICES[key];
    periodEnd = item.current_period_end ?? periodEnd;
    if (!p) continue;
    if (p.plan === "seat") {
      extraSeats += item.quantity ?? 1;
    } else {
      plan = p.plan;
      interval = p.interval;
      founding = founding || !!p.founding;
    }
  }
  if (!plan) throw new Error(`subscription ${sub.id} has no Zoned plan price`);
  return {
    subscription_id: sub.id,
    customer_id: typeof sub.customer === "string" ? sub.customer : sub.customer?.id,
    plan,
    interval,
    founding,
    extra_seats: extraSeats,
    status: sub.status,
    billing: sub.collection_method === "send_invoice" ? "invoice" : "card",
    corridor: sub.metadata?.corridor ?? null,
    trial_end: iso(sub.trial_end),
    current_period_end: iso(periodEnd),
    canceled_at: iso(sub.canceled_at),
  };
}

// What the pricing page may ask for -> Stripe Checkout line items, or an error message.
export function checkoutItems(req: { plan?: string; interval?: string; founding?: boolean; seats?: number }, foundingLeft: number) {
  const plan = req.plan, interval = req.interval === "month" ? "month" : "year";
  if (!plan || !["brief", "pro", "team"].includes(plan)) return { error: "Pick Brief, Pro or Team." };
  let key = `zoned_${plan}_${interval}`;
  if (req.founding) {
    if (plan !== "pro" || interval !== "year") return { error: "The founding rate is for Pro, paid yearly." };
    if (foundingLeft <= 0) return { error: "The founding spots are taken. Pro is still available at the regular rate." };
    key = "zoned_pro_founding_year";
  }
  const items: { lookup_key: string; quantity: number }[] = [{ lookup_key: key, quantity: 1 }];
  const seats = Math.max(0, Math.min(20, Math.floor(Number(req.seats) || 0)));
  if (seats > 0) {
    if (plan !== "pro") return { error: "Extra seats are for Pro. Team includes 6." };
    items.push({ lookup_key: `zoned_seat_${interval}`, quantity: seats });
  }
  return { items, founding: key === "zoned_pro_founding_year" };
}

export const CORS = {
  "Access-Control-Allow-Origin": "https://zoned.intheworksnews.com",
  "Access-Control-Allow-Headers": "authorization, apikey, content-type, x-client-info",
  "Access-Control-Allow-Methods": "POST, OPTIONS",
  "Vary": "Origin",
};

export function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { ...CORS, "Content-Type": "application/json" } });
}
