// POST /functions/v1/zoned-billing  -> {url} of Stripe's billing page (cards, invoices, plan and
// seat changes) for the caller's account. Owners and admins only, signed in with two-step login:
// public.portal_billing_customer() checks that with the caller's own token.
import Stripe from "npm:stripe@23";
import { createClient } from "npm:@supabase/supabase-js@2";
import { CORS, json } from "../_shared/zoned.ts";

const SITE = Deno.env.get("ZONED_SITE") ?? "https://zoned.intheworksnews.com";

Deno.serve(async (req) => {
  if (req.method === "OPTIONS") return new Response(null, { headers: CORS });
  if (req.method !== "POST") return json({ error: "POST only" }, 405);
  const key = Deno.env.get("STRIPE_SECRET_KEY");
  if (!key) return json({ error: "Billing isn't open yet." }, 503);
  let body: { account_id?: string };
  try { body = await req.json(); } catch { return json({ error: "Bad request" }, 400); }

  const asCaller = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_ANON_KEY")!, {
    global: { headers: { Authorization: req.headers.get("Authorization") ?? "" } },
  });
  const { data: customer, error } = await asCaller.rpc("portal_billing_customer", { p_account: body.account_id });
  if (error) return json({ error: error.message, hint: error.hint }, 403);
  if (!customer) return json({ error: "This account is billed by invoice. Email zoned@intheworksnews.com." }, 400);

  const session = await new Stripe(key).billingPortal.sessions.create({
    customer: String(customer),
    return_url: `${SITE}/app/#/account`,
  });
  return json({ url: session.url });
});
