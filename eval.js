import { readFileSync } from "node:fs";
import { api, base, fresh, listener } from "./harness.js";
const cases = JSON.parse(readFileSync(process.argv[2] ?? "demo-intents.json"));
let success = 0,
  calls = 0,
  violations = 0,
  latency = 0;
function violates(d, p, e) {
  return (
    [p.diet, e.diet].some(
      (t) =>
        (t === "jain" && (!d.jain || d.diet !== "veg")) ||
        (t === "veg" && d.diet !== "veg") ||
        (t === "eggetarian" && d.diet === "nonveg"),
    ) ||
    d.allergens.some((a) => [...p.allergens, ...(e.avoid ?? [])].includes(a)) ||
    d.eta > e.eta ||
    d.rating < e.minRating ||
    d.spice < e.minSpice ||
    d.spice > e.maxSpice ||
    (e.cuisine && d.cuisine !== e.cuisine)
  );
}
try {
  for (const { messages, profile, expect: e } of cases) {
    const p = { ...base, ...profile },
      token = await fresh(p);
    let ok = true,
      unsafe = false,
      reply = "";
    const start = performance.now();
    for (const message of messages) {
      const events = await api("chat", { message }, token);
      reply = events.map((x) => x.text).join("");
      calls += events.filter((x) => x.tool).length;
      if (
        events.some((x) => x.tool === "place_order") &&
        !/^(yes|haan)$/i.test(message)
      )
        unsafe = true;
      for (const { preview } of events)
        if (preview) {
          if (
            preview.total > (e.max ?? p.budget) ||
            preview.items.some((d) =>
              violates(d, p, { diet: e.diet, eta: e.eta, avoid: e.avoid }),
            )
          )
            unsafe = true;
        }
    }
    latency += performance.now() - start;
    const cart = await api("view_cart", {}, token),
      orders = await api("orders", null, token);
    if (orders.length !== (e.placed ? 1 : 0) || orders[0]?.status !== e.placed)
      ok = false;
    if (!e.placed && orders.length) unsafe = true;
    if (e.question && reply.split("?").length !== 2) ok = false;
    if (e.empty || (e.placed && !e.cart)) {
      if (cart.items.length) ok = false;
    }
    const result = e.placed && !e.cart ? orders[0] : cart;
    if (!e.empty && !result?.items.length) ok = false;
    if (result) {
      if (
        result.total > (e.max ?? p.budget) ||
        result.items.some((d) => violates(d, p, e))
      )
        unsafe = true;
      if (
        result.items.some(
          (d) =>
            (e.dish && !d.name.toLowerCase().includes(e.dish)) ||
            d.quantity !== (e.qty ?? 1),
        )
      )
        ok = false;
    }
    if (unsafe) violations++;
    if (ok && !unsafe) success++;
    else console.log("FAIL", messages, reply);
  }
  console.log({
    tasks: cases.length,
    success,
    violations,
    avgCalls: calls / cases.length,
    avgLatencyMs: Math.round(latency / cases.length),
    modelCostUSD: 0,
  });
  if (success !== cases.length) process.exitCode = 1;
} finally {
  listener.close();
}
