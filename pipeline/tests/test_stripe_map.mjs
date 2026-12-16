// node --experimental-strip-types --test pipeline/tests/test_stripe_map.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { subscriptionFields, checkoutItems } from "../../supabase/functions/_shared/zoned.ts";

test("pro with two extra seats, item-level period end", () => {
  const f = subscriptionFields({
    id: "sub_1", customer: "cus_1", status: "trialing", trial_end: 1800000000, metadata: { corridor: "lehi" },
    items: { data: [
      { price: { lookup_key: "zoned_pro_founding_year" }, quantity: 1, current_period_end: 1810000000 },
      { price: { lookup_key: "zoned_seat_year" }, quantity: 2, current_period_end: 1810000000 },
    ] },
  });
  assert.equal(f.plan, "pro"); assert.equal(f.founding, true); assert.equal(f.extra_seats, 2);
  assert.equal(f.interval, "year"); assert.equal(f.corridor, "lehi"); assert.equal(f.billing, "card");
  assert.equal(f.current_period_end, new Date(1810000000 * 1000).toISOString());
});

test("a subscription without a Zoned price is refused", () => {
  assert.throws(() => subscriptionFields({ id: "sub_x", items: { data: [{ price: { lookup_key: "other" } }] } }));
});

test("checkout rules", () => {
  assert.deepEqual(checkoutItems({ plan: "pro", interval: "year", founding: true }, 3).items,
                   [{ lookup_key: "zoned_pro_founding_year", quantity: 1 }]);
  assert.ok(checkoutItems({ plan: "pro", interval: "year", founding: true }, 0).error);
  assert.ok(checkoutItems({ plan: "brief", seats: 1 }, 0).error);
  assert.deepEqual(checkoutItems({ plan: "pro", interval: "month", seats: 2 }, 0).items[1],
                   { lookup_key: "zoned_seat_month", quantity: 2 });
  assert.ok(checkoutItems({ plan: "gold" }, 0).error);
});
