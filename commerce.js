import { z } from "zod";
import { cities, restaurants, dishes } from "./catalog.js";
import { randomUUID } from "node:crypto";

const id = z.string().min(1),
  money = z.number().int().nonnegative(),
  count = z.number().int().min(1).max(50);
const diet = z.enum(["veg", "jain", "eggetarian", "nonveg"]);
const allergens = z.array(z.string().trim().min(1).max(60)).max(50);
const city = z
  .string()
  .trim()
  .transform(
    (s) =>
      cities.find((c) => c.toLowerCase() === s.toLowerCase()) ??
      { bangalore: "Bengaluru", "new delhi": "Delhi" }[s.toLowerCase()] ??
      s,
  )
  .pipe(z.enum(cities));
export const profile = z.object({
  city,
  address: z.string().trim().min(1).max(200).default("City centre"),
  diet,
  allergens,
  budget: money.default(500),
});
const dish = z.object({
  id,
  restaurant_id: id,
  restaurant: id,
  cuisine: id,
  name: id,
  diet,
  jain: z.boolean(),
  allergens,
  price: money,
  prep: z.number(),
  eta: money,
  spice: money,
  rating: z.number(),
});
const cart = z.object({
  items: z.array(dish.extend({ quantity: count })),
  total: money,
  eta: money,
});
const order = cart.extend({
  order_id: id,
  status: id,
  created: z.number(),
  address: id,
  city: id,
});
const confirmation = cart.extend({
  confirmation_id: id,
  expires_at: z.number(),
  requires_second_confirmation: z.boolean(),
  address: id,
  city: id,
});
const filters = {
  query: z.string().optional(),
  cuisine: id.optional(),
  diet: diet.optional(),
  veg: z.boolean().optional(),
  max_price: money.optional(),
  min_rating: z.number().min(0).max(5).optional(),
  max_eta: money.optional(),
  min_spice: money.optional(),
  max_spice: money.optional(),
  exclude_allergens: allergens.optional(),
};
export function check(ok, msg) {
  if (!ok) throw Error(msg);
}
function variants(a) {
  return a
    .toLowerCase()
    .replace(/groundnuts?|moongphali|mungfali|मूंगफली/g, "peanut")
    .replace(/dairy|lactose|दूध/g, "milk")
    .replace(/soya/g, "soy")
    .split(/[^\p{L}\p{M}]+/u)
    .filter(Boolean)
    .map((s) => s.replace(/s$/, ""));
}
export function allowed(d, p) {
  if (p.diet === "jain" && (!d.jain || d.diet !== "veg")) return false;
  if (
    (p.diet === "veg" && d.diet !== "veg") ||
    (p.diet === "eggetarian" && d.diet === "nonveg")
  )
    return false;
  const bad = p.allergens.flatMap(variants);
  const has = d.allergens.flatMap(variants);
  if (
    bad.includes("nut") &&
    has.some((a) => /nut$|almond|cashew|pistachio/.test(a))
  )
    return false;
  return !has.some((a) => bad.includes(a));
}
function valid(u, d) {
  const r = restaurants.get(d?.restaurant_id);
  check(
    r?.city === u.profile.city && r.open,
    "Restaurant closed or unavailable in this city.",
  );
  check(allowed(d, u.profile), "Blocked by your diet or allergens.");
}
function view(u) {
  const items = Object.entries(u.cart).map(([key, quantity]) => ({
    ...dishes.get(key),
    quantity,
  }));
  return {
    items,
    total: items.reduce((sum, d) => sum + d.price * d.quantity, 0),
    eta: Math.max(0, ...items.map((d) => d.eta)),
  };
}
export function invalidate(u) {
  delete u.pending;
  delete u.chatId;
}
export function status(o) {
  if (o.status === "CANCELLED") return o;
  const steps = [
    "PLACED",
    "ACCEPTED",
    "PREPARING",
    "OUT_FOR_DELIVERY",
    "DELIVERED",
  ];
  return {
    ...o,
    status: steps[Math.min(4, Math.floor((Date.now() - o.created) / 15000))],
  };
}
function latest(u, a) {
  const o = a.order_id
    ? u.orders.find((o) => o.order_id === a.order_id)
    : u.orders[0];
  check(o, "No matching order.");
  return o;
}
function tool(description, input, output, run) {
  return { description, input: z.strictObject(input), output, run };
}
export const tools = {
  search_restaurants: tool(
    "Open restaurants with matching safe dishes in your city. Prices INR, ETA minutes, spice 0–5.",
    filters,
    z.object({
      restaurants: z.array(
        z.object({
          restaurant_id: id,
          name: id,
          cuisine: id,
          rating: z.number(),
          dishes: z.array(dish),
        }),
      ),
    }),
    (u, a) => {
      const groups = new Map();
      for (const d of dishes.values()) {
        const r = restaurants.get(d.restaurant_id);
        if (
          !r.open ||
          r.city !== u.profile.city ||
          !allowed(d, u.profile) ||
          !allowed(d, {
            diet: a.veg ? "veg" : a.diet,
            allergens: a.exclude_allergens ?? [],
          })
        )
          continue;
        if (
          d.price > a.max_price ||
          d.eta > a.max_eta ||
          d.rating < a.min_rating ||
          d.spice < a.min_spice ||
          d.spice > a.max_spice
        )
          continue;
        if (
          a.cuisine &&
          !d.cuisine.toLowerCase().includes(a.cuisine.toLowerCase())
        )
          continue;
        if (
          a.query &&
          !a.query
            .toLowerCase()
            .split(/\s+/)
            .every((word) =>
              (d.name + " " + r.name + " " + r.cuisine)
                .toLowerCase()
                .includes(word),
            )
        )
          continue;
        if (!groups.has(r.id))
          groups.set(r.id, {
            restaurant_id: r.id,
            name: r.name,
            cuisine: r.cuisine,
            rating: r.rating,
            dishes: [],
          });
        const list = groups.get(r.id).dishes;
        if (list.length < 5) list.push(d);
      }
      return { restaurants: [...groups.values()] };
    },
  ),
  get_menu: tool(
    "Compatible menu for one restaurant.",
    { restaurant_id: id },
    z.object({ dishes: z.array(dish) }),
    (u, a) => {
      const r = restaurants.get(a.restaurant_id);
      check(r?.city === u.profile.city && r.open, "Restaurant unavailable.");
      return {
        dishes: [...dishes.values()].filter(
          (d) => d.restaurant_id === r.id && allowed(d, u.profile),
        ),
      };
    },
  ),
  add_to_cart: tool(
    "Add quantity or set absolute quantity with set=true (0 removes). replace_id swaps an item.",
    {
      dish_id: id,
      quantity: count.or(z.literal(0)).default(1),
      set: z.boolean().optional(),
      replace_id: id.optional(),
    },
    cart,
    (u, a) => {
      const d = dishes.get(a.dish_id);
      valid(u, d);
      if (a.replace_id) {
        check(Object.hasOwn(u.cart, a.replace_id), "Unknown item.");
        delete u.cart[a.replace_id];
      }
      if (!a.quantity) delete u.cart[d.id];
      else
        u.cart[d.id] = count.parse(
          (a.set ? 0 : (u.cart[d.id] ?? 0)) + a.quantity,
        );
      invalidate(u);
      return view(u);
    },
  ),
  view_cart: tool("Current cart and total in INR.", {}, cart, view),
  preview_order: tool(
    "Review cart and address. Ask for explicit consent before placing. Valid for 5 minutes.",
    {},
    confirmation,
    (u) => {
      const c = view(u);
      check(c.items.length, "Your cart is empty.");
      c.items.forEach((d) => valid(u, d));
      invalidate(u);
      return (u.pending = {
        ...c,
        address: u.profile.address,
        city: u.profile.city,
        confirmation_id: randomUUID(),
        expires_at: Date.now() + 300000,
        requires_second_confirmation: c.total > 2000,
      });
    },
  ),
  place_order: tool(
    "After consent, submit preview ID. Above ₹2000 call once, then ask again and retry with confirm_high_value=true.",
    { confirmation_id: id, confirm_high_value: z.boolean().optional() },
    z.object({ order: order.optional(), ask_again: z.boolean() }),
    (u, a) => {
      const p = u.pending,
        c = view(u);
      check(
        p &&
          p.confirmation_id === a.confirmation_id &&
          p.expires_at > Date.now() &&
          JSON.stringify(c.items) === JSON.stringify(p.items),
        "Preview expired or changed. Please preview again.",
      );
      c.items.forEach((d) => valid(u, d));
      if (
        p.requires_second_confirmation &&
        (!p.asked || !a.confirm_high_value)
      ) {
        p.asked = true;
        return { ask_again: true };
      }
      const o = {
        ...c,
        address: p.address,
        city: p.city,
        order_id: randomUUID(),
        created: Date.now(),
        status: "PLACED",
      };
      u.orders.unshift(o);
      u.cart = {};
      invalidate(u);
      return { order: o, ask_again: false };
    },
  ),
  track_order: tool(
    "Track by ID or latest order.",
    { order_id: id.optional() },
    order,
    (u, a) => status(latest(u, a)),
  ),
  cancel_order: tool(
    "Cancel before preparation starts.",
    { order_id: id.optional() },
    order,
    (u, a) => {
      const o = latest(u, a);
      check(
        ["PLACED", "ACCEPTED"].includes(status(o).status),
        "Cancellation window closed.",
      );
      o.status = "CANCELLED";
      return o;
    },
  ),
};
export function execute(u, name, args) {
  check(Object.hasOwn(tools, name), "Unknown tool.");
  const t = tools[name];
  return t.output.parse(t.run(u, t.input.parse(args)));
}
