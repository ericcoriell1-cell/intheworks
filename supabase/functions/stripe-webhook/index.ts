// Stripe -> Supabase. Point a Stripe webhook at /functions/v1/stripe-webhook for:
//   checkout.session.completed, customer.subscription.updated, customer.subscription.deleted
// Secrets: STRIPE_SECRET_KEY, STRIPE_WEBHOOK_SECRET. Deployed with verify_jwt off: Stripe's
// signature is the check.
import Stripe from "npm:stripe@23";
import { createClient } from "npm:@supabase/supabase-js@2";
import { subscriptionFields } from "../_shared/zoned.ts";

Deno.serve(async (req) => {
  const key = Deno.env.get("STRIPE_SECRET_KEY"), secret = Deno.env.get("STRIPE_WEBHOOK_SECRET");
  if (!key || !secret) return new Response("billing not configured", { status: 503 });
  const stripe = new Stripe(key);
  const sig = req.headers.get("stripe-signature") ?? "";
  let event: Stripe.Event;
  try {
    event = await stripe.webhooks.constructEventAsync(await req.text(), sig, secret, undefined,
                                                      Stripe.createSubtleCryptoProvider());
  } catch {
    return new Response("bad signature", { status: 400 });
  }

  let sub: Stripe.Subscription | null = null;
  const extra: Record<string, unknown> = {};
  if (event.type === "checkout.session.completed") {
    const s = event.data.object as Stripe.Checkout.Session;
    if (s.mode !== "subscription" || s.metadata?.product !== "zoned" || !s.subscription) return new Response("ignored");
    sub = await stripe.subscriptions.retrieve(String(s.subscription));
    extra.create = true;
    extra.email = s.customer_details?.email ?? null;
    extra.company = s.custom_fields?.find((f) => f.key === "company")?.text?.value ?? null;
  } else if (event.type === "customer.subscription.updated" || event.type === "customer.subscription.deleted") {
    sub = event.data.object as Stripe.Subscription;
    if (sub.metadata?.product !== "zoned") return new Response("ignored");
  } else {
    return new Response("ignored");
  }

  const admin = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!);
  const { error } = await admin.rpc("stripe_sync", {
    p: { event_id: event.id, type: event.type, ...subscriptionFields(sub), ...extra },
  });
  if (error) {
    console.error("stripe_sync failed", event.id, error.message);
    return new Response("sync failed", { status: 500 });   // Stripe retries
  }
  return new Response("ok");
});
