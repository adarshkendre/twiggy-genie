import { once } from "node:events";
Object.assign(process.env, {
  DB: ":memory:",
  PORT: "0",
  FAST: "1",
  HOST: "127.0.0.1",
});
delete process.env.USE_GROQ;
export const { listener } = await import("./server.js");
if (!listener.listening) await once(listener, "listening");
export const url = "http://127.0.0.1:" + listener.address().port;
export const base = {
  city: "Bengaluru",
  address: "City centre",
  diet: "veg",
  allergens: [],
  budget: 500,
};
export async function api(path, body, token) {
  const r = await fetch(url + "/api/" + path, {
    method: body ? "POST" : "GET",
    headers: {
      authorization: "Bearer " + token,
      "content-type": "application/json",
    },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!r.ok) throw Error((await r.json()).error);
  if (path === "chat")
    return (await r.text())
      .trim()
      .split("\n")
      .map((line) => JSON.parse(line));
  return r.json();
}
export const fresh = async (p) =>
  (await api("eval/token", { ...base, ...p })).token;
