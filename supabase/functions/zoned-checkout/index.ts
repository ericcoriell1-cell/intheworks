// POST /functions/v1/zoned-checkout  {plan, interval, corridor, founding?, seats?}
// -> {url} of a Stripe Checkout page. Public (no sign-in yet: the account is made when checkout
// completes). 14-day trial, card required. Secrets: STRIPE_SECRET_KEY. ZONED_SITE optional.
import Stripe from "npm:stripe@23";
import { createClient } from "npm:@supabase/supabase-js@2";
import { checkoutItems, CORRIDORS, CORS, json, TRIAL_DAYS } from "../_shared/zoned.ts";

const SITE = Deno.env.get("ZONED_SITE") ?? "https://zoned.intheworksnews.com";

Deno.serve(async (req) => {
  if (req.method === "OPTIONS") return new Response(null, { headers: CORS });
  if (req.method !== "POST") return json({ error: "POST only" }, 405);
  const key = Deno.env.get("STRIPE_SECRET_KEY");
  if (!key) return json({ error: "Billing opens in mid-January. Join the waitlist to keep your spot." }, 503);

  let body: Record<string, unknown>;
  try { body = await req.json(); } catch { return json({ error: "Bad request" }, 400); }
  const corridor = String(body.corridor ?? "lehi");
  if (!CORRIDORS.includes(corridor)) return json({ error: "That corridor isn't open yet." }, 400);

  const admin = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!);
  const { data: left } = await admin.rpc("zoned_founding_left");
  const picked = checkoutItems(body as never, Number(left ?? 0));
  if ("error" in picked) return json({ error: picked.error }, 400);

  const stripe = new Stripe(key);
  const prices = await stripe.prices.list({ lookup_keys: picked.items.map((i) => i.lookup_key), active: true });
  const byKey = new Map(prices.data.map((p) => [p.lookup_key, p.id]));
  const missing = picked.items.filter((i) => !byKey.has(i.lookup_key));
  if (missing.length) return json({ error: "That plan isn't set up yet." }, 503);

  const session = await stripe.checkout.sessions.create({
    mode: "subscription",
    line_items: picked.items.map((i) => ({ price: byKey.get(i.lookup_key)!, quantity: i.quantity })),
    payment_method_collection: "always",
    subscription_data: { trial_period_days: TRIAL_DAYS, metadata: { corridor, product: "zoned" } },
    metadata: { corridor, product: "zoned" },
    custom_fields: [{ key: "company", label: { type: "custom", custom: "Company name" }, type: "text" }],
    billing_address_collection: "required",
    success_url: `${SITE}/app/?welcome=1`,
    cancel_url: `${SITE}/pricing/`,
  });
  return json({ url: session.url });
});
