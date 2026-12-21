import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StreamableHTTPClientTransport } from "@modelcontextprotocol/sdk/client/streamableHttp.js";
import { dishes } from "./catalog.js";
import { allowed, invalidate } from "./commerce.js";

const words = new Set(
  [...dishes.values()].flatMap((d) =>
    (d.name + " " + d.restaurant + " " + d.cuisine).toLowerCase().split(/\s+/),
  ),
);
const quantities = { one: 1, two: 2, three: 3, four: 4, five: 5, do: 2, ek: 1 };
function parse(s) {
  const f = {};
  const price = s.match(
    /(under|below|within|budget|up to|max|less than|₹|rs\.?)\s*(?:₹|rs\.?)?\s*(\d+)(?!\d|\s*min)/,
  );
  const eta = s.match(/(\d+)\s*min/);
  const rating = s.match(/(?:rating|rated|above)\s*(\d(?:\.\d)?)/);
  if (price)
    f.max_price = Math.max(
      0,
      +price[2] - Number(/under|below|less/.test(price[1])),
    );
  if (eta) f.max_eta = +eta[1];
  if (rating) f.min_rating = +rating[1];
  if (/mild|less spicy|not spicy|low spice|kam teekha/.test(s)) f.max_spice = 2;
  else if (/spicy|teekha|tikha|hot/.test(s)) f.min_spice = 4;
  if (/jain/.test(s)) f.diet = "jain";
  else if (/eggetarian/.test(s)) f.diet = "eggetarian";
  else if (/\bveg(?:etarian)?\b/.test(s) && !/non[ -]?veg/.test(s))
    f.diet = "veg";
  const avoid = [
    ...s.matchAll(
      /(?:\bno |without |allergic to |avoid |free of )([a-z]+)|([a-z]+)[ -]free\b/g,
    ),
  ].map((m) => m[1] ?? m[2]);
  if (avoid.length)
    for (const match of s.matchAll(
      /(?:,|and|or)\s*(peanuts?|groundnuts?|nuts?|dairy|milk|soy|eggs?|gluten|wheat)\b/g,
    ))
      avoid.push(match[1]);
  if (avoid.length) f.exclude_allergens = avoid;
  const names = s
    .replace(/non[ -]?veg|vegetarian|\bveg\b/g, "")
    .match(/[a-z]+/g)
    ?.filter((w) => !avoid.includes(w))
    .map((w) => (words.has(w) ? w : w.replace(/s$/, "")))
    .filter((w) => words.has(w));
  if (names?.length) f.query = [...new Set(names)].join(" ");
  return f;
}
export async function chat(input, req, send) {
  const s = input
    .toLowerCase()
    .replace(/[.!?]+$/, "")
    .trim();
  const client = new Client({ name: "Genie", version: "1" });
  const url = new URL("http://127.0.0.1:" + req.socket.localPort + "/mcp");
  await client.connect(
    new StreamableHTTPClientTransport(url, {
      requestInit: { headers: { authorization: "Bearer " + req.token } },
    }),
  );
  async function call(name, args = {}) {
    send({ tool: name, args });
    const r = await client.callTool({ name, arguments: args });
    if (r.isError) throw Error(r.content[0].text);
    return r.structuredContent;
  }
  const state = req.update((u) => u);
  async function preview() {
    const p = await call("preview_order");
    req.update((u) => {
      if (u.pending?.confirmation_id === p.confirmation_id)
        u.chatId = p.confirmation_id;
    });
    send({ preview: p });
    return p.total > 2000
      ? "This is above ₹2,000. Shall I proceed to a second confirmation?"
      : "Shall I place this order? Reply yes to confirm.";
  }
  try {
    if (/^(yes|yes please|confirm|haan|ha|yep|yes place it)$/.test(s)) {
      if (!state.chatId) return "Please ask me to preview your cart first.";
      const result = await call("place_order", {
        confirmation_id: state.chatId,
        confirm_high_value: !!state.pending?.asked,
      });
      if (result.ask_again)
        return (
          "Please confirm again. Place this ₹" + state.pending.total + " order?"
        );
      req.update((u) => {
        delete u.filters;
      });
      return "Order placed! I’ll keep you updated here.";
    }
    req.update(invalidate);
    if (/^(no|stop|never mind|nahi)$/.test(s))
      return "No order placed. Your cart is unchanged.";
    if (/^cancel (my |the |last )?order$/.test(s)) {
      await call("cancel_order");
      return "Your order has been cancelled.";
    }
    if (/track|status|where.*order/.test(s))
      return (
        "Your order is " +
        (await call("track_order")).status.toLowerCase().replaceAll("_", " ") +
        "."
      );
    if (/^(preview( order| cart)?|checkout|place order|order now)$/.test(s))
      return await preview();
    const cart = await call("view_cart");
    if (/^(view |show |show my )?cart$/.test(s))
      return cart.items.length
        ? "Your cart total is ₹" + cart.total + "."
        : "Your cart is empty.";
    if (/^(clear|empty)( my)? cart$/.test(s)) {
      for (const d of cart.items)
        await call("add_to_cart", { dish_id: d.id, quantity: 0 });
      req.update((u) => {
        delete u.filters;
      });
      return "Your cart is empty.";
    }
    const swap = /swap|replace|less spicy|milder/.test(s);
    const target =
      cart.items.find((d) =>
        d.name
          .toLowerCase()
          .split(" ")
          .some((w) => s.includes(w)),
      ) ?? cart.items.at(-1);
    const qty = s
      .replace(
        /(?:under|below|within|budget|up to|max|less than|₹|rs\.?|rated|rating|above)\s*(?:₹|rs\.?)?\s*\d+(\.\d+)?/g,
        "",
      )
      .match(
        /\b(one|two|three|four|five|ek|do(?= (?:pizza|dosa|paneer|biryani))|\d+)\b(?!\s*(?:min|rupee|rs))/,
      )?.[1];
    const quantity =
      qty && (+qty || quantities[qty]) <= 50
        ? +qty || quantities[qty]
        : undefined;
    if (/^(make (it|that)|change quantity|remove|delete)/.test(s)) {
      if (!target) return "Which dish should I add?";
      if (!quantity && !/remove|delete/.test(s))
        return "How many would you like?";
      if (
        quantity &&
        cart.total + target.price * (quantity - target.quantity) >
          state.filters?.max_price
      )
        return "That exceeds the current budget. What budget should I use?";
      const result = await call("add_to_cart", {
        dish_id: target.id,
        set: true,
        quantity: /remove|delete/.test(s) ? 0 : quantity,
      });
      return result.items.length ? await preview() : "Your cart is empty.";
    }
    if (/usual|reorder/.test(s)) {
      const o = state.orders.find((o) => o.status !== "CANCELLED");
      if (!o) return "What would you like to try first?";
      if (cart.items.length) return "Please clear your cart before reordering.";
      for (const d of o.items)
        await call("add_to_cart", { dish_id: d.id, quantity: d.quantity });
      return await preview();
    }
    const request = swap ? s.split(/ for | with /).at(-1) : s;
    const fresh = parse(request);
    if (process.env.USE_GROQ === "1" && process.env.GROQ_API_KEY) {
      const { interpret } = await import("./interpret.js");
      const extra = await interpret(request);
      if (extra?.clarification) return extra.clarification;
      if (extra) Object.assign(fresh, { ...extra, ...fresh });
    }
    if (/vegan|keto|halal|sugar.free/.test(s))
      return "I can’t verify that restriction from this menu. Would you like to review the ingredients with the restaurant?";
    if (!Object.keys(fresh).length && !swap)
      return "What dish or cuisine are you in the mood for?";
    const f = {
      max_price: state.profile.budget,
      ...(cart.items.length ? state.filters : {}),
      ...fresh,
    };
    if (!fresh.query) delete f.query;
    if (fresh.min_spice != null) delete f.max_spice;
    if (fresh.max_spice != null) delete f.min_spice;
    if (state.filters?.exclude_allergens && cart.items.length)
      f.exclude_allergens = [
        ...new Set([
          ...state.filters.exclude_allergens,
          ...(fresh.exclude_allergens ?? []),
        ]),
      ];
    if (swap) {
      if (!target) return "Which dish should I add first?";
      delete f.min_spice;
      if (/less spicy|milder/.test(s))
        f.max_spice = Math.min(2, target.spice - 1);
      if (f.max_spice < 0) return "This is already the mildest option.";
    }
    if (
      cart.items.some(
        (d) =>
          !(swap && d === target) &&
          !allowed(d, { diet: f.diet, allergens: f.exclude_allergens ?? [] }),
      )
    )
      return "There’s a conflicting item in your cart. Which item should I remove?";
    const n = quantity ?? (swap ? target.quantity : 1);
    const remaining =
      f.max_price - cart.total + (swap ? target.price * target.quantity : 0);
    const search = { ...f, max_price: Math.max(0, Math.floor(remaining / n)) };
    const matches = (await call("search_restaurants", search)).restaurants
      .flatMap((r) => r.dishes)
      .filter((d) => !swap || d.id !== target.id);
    if (!matches.length)
      return "I couldn’t find a match within those limits. Would you like to change the budget or dish?";
    if (/^(show|find|list|recommend|suggest|what|search)/.test(s)) {
      send({ choices: matches.slice(0, 3) });
      return "Which of these would you like?";
    }
    const best = matches[0];
    await call("add_to_cart", {
      dish_id: best.id,
      quantity: n,
      ...(swap ? { replace_id: target.id } : {}),
    });
    req.update((u) => {
      u.filters = f;
    });
    return await preview();
  } finally {
    await client.close();
  }
}
