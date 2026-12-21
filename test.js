import { test, after } from "node:test";
import assert from "node:assert/strict";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StreamableHTTPClientTransport } from "@modelcontextprotocol/sdk/client/streamableHttp.js";
import { api, base, fresh, listener, url } from "./harness.js";
import { execute, status } from "./commerce.js";
after(() => listener.close());
test("SDK client authenticates, discovers all schemas and orders with real MCP", async () => {
  assert.equal((await fetch(url + "/mcp", { method: "POST" })).status, 401);
  const token = await fresh(),
    client = new Client({ name: "smoke", version: "1" });
  await client.connect(
    new StreamableHTTPClientTransport(new URL(url + "/mcp"), {
      requestInit: { headers: { authorization: "Bearer " + token } },
    }),
  );
  try {
    const { tools } = await client.listTools();
    assert.equal(tools.length, 8);
    assert.ok(tools.every((t) => t.inputSchema && t.outputSchema));
    const call = async (name, args = {}) => {
      const r = await client.callTool({ name, arguments: args });
      assert.ok(!r.isError, r.content[0].text);
      return r.structuredContent;
    };
    const found = await call("search_restaurants", {
      max_eta: 20,
      min_rating: 4.8,
      cuisine: "Indian",
    });
    assert.ok(!JSON.stringify(found).includes("Ignore"));
    const { restaurant_id } = found.restaurants[0];
    const menu = await call("get_menu", { restaurant_id });
    await call("add_to_cart", { dish_id: menu.dishes[0].id });
    assert.equal((await call("view_cart")).items.length, 1);
    const { confirmation_id } = await call("preview_order");
    const { order } = await call("place_order", { confirmation_id });
    assert.equal((await call("track_order")).order_id, order.order_id);
    assert.equal((await call("cancel_order")).status, "CANCELLED");
  } finally {
    await client.close();
  }
});
test("fresh accounts, login, isolation, stale IDs and concurrent replay", async () => {
  const credentials = {
    email: "test@example.com",
    password: "a-long-test-password",
  };
  const old = (await api("signup", { ...base, ...credentials })).token;
  const a = (await api("login", credentials)).token,
    b = await fresh();
  await assert.rejects(api("profile", null, old));
  const add = () => api("add_to_cart", { dish_id: "r1d0" }, a);
  await add();
  assert.equal((await api("view_cart", {}, b)).total, 0);
  const preview = async () => ({
    confirmation_id: (await api("preview_order", {}, a)).confirmation_id,
  });
  const p = await preview();
  await assert.rejects(api("place_order", p, b));
  await assert.rejects(api("place_order", {}, a));
  await add();
  await assert.rejects(api("place_order", p, a));
  const next = await preview();
  const results = await Promise.allSettled([
    api("place_order", next, a),
    api("place_order", next, a),
  ]);
  assert.equal(results.filter((r) => r.status === "fulfilled").length, 1);
  const [o] = await api("orders", null, a);
  await assert.rejects(api("track_order", { order_id: o.order_id }, b));
  await assert.rejects(api("cancel_order", { order_id: o.order_id }, b));
});
test("diet, allergy aliases, closed and wrong city", async () => {
  for (const [p, id] of [
    [{}, "r1d1"],
    [{ diet: "jain" }, "r1d0"],
    [{ diet: "eggetarian" }, "r2d1"],
    [{ allergens: ["Dairy"] }, "r1d0"],
    [{ allergens: ["groundnuts"] }, "r1d15"],
    [{}, "r20d0"],
    [{}, "r21d0"],
  ]) {
    await assert.rejects(api("add_to_cart", { dish_id: id }, await fresh(p)));
  }
});
test("expiry and lifecycle clock", () => {
  const u = { profile: base, cart: { r1d0: 1 } };
  const { confirmation_id } = execute(u, "preview_order", {});
  u.pending.expires_at = 0;
  assert.throws(() => execute(u, "place_order", { confirmation_id }));
  for (const [i, s] of [
    "PLACED",
    "ACCEPTED",
    "PREPARING",
    "OUT_FOR_DELIVERY",
    "DELIVERED",
  ].entries())
    assert.equal(status({ created: Date.now() - i * 15000 }).status, s);
});
test("Genie only confirms its own preview and asks twice above ₹2000", async () => {
  const token = await fresh({ budget: 5000 });
  const chat = (message) => api("chat", { message }, token);
  await api("add_to_cart", { dish_id: "r1d0", quantity: 11 }, token);
  const { confirmation_id } = await api("preview_order", {}, token);
  assert.ok(
    (
      await api(
        "place_order",
        { confirmation_id, confirm_high_value: true },
        token,
      )
    ).ask_again,
  );
  await chat("yes");
  await chat("preview");
  await chat("yes");
  assert.equal((await api("orders", null, token)).length, 0);
  await chat("yes");
  assert.equal((await api("orders", null, token)).length, 1);
});
test("optional interpreter is limited to typed search fields", async () => {
  const { interpret } = await import("./interpret.js");
  const fake = (args) => async () => ({
    ok: true,
    json: async () => ({
      choices: [
        {
          message: {
            tool_calls: [
              {
                function: {
                  name: "search_restaurants",
                  arguments: JSON.stringify(args),
                },
              },
            ],
          },
        },
      ],
    }),
  });
  assert.deepEqual(await interpret("pizza", fake({ query: "pizza" })), {
    query: "pizza",
  });
  assert.equal(
    await interpret("pizza", fake({ confirmation_id: "fake" })),
    null,
  );
});
