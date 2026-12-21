import express from "express";
import { DatabaseSync } from "node:sqlite";
import {
  randomBytes,
  scryptSync,
  createHash,
  timingSafeEqual,
} from "node:crypto";
import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { StreamableHTTPServerTransport } from "@modelcontextprotocol/sdk/server/streamableHttp.js";
import { z } from "zod";
import { cities } from "./catalog.js";
import {
  profile,
  tools,
  execute,
  check,
  invalidate,
  status,
} from "./commerce.js";
import { chat } from "./genie.js";

const db = new DatabaseSync(process.env.DB ?? "twiggy.db");
db.exec(
  "CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY,email TEXT UNIQUE,password TEXT,token TEXT UNIQUE,state TEXT)",
);
const secret = () => randomBytes(32).toString("hex");
const hash = (t) => createHash("sha256").update(t).digest("hex");
const app = express();
app.use(express.json({ limit: "24kb" }));
app.use(express.static("public"));
app.use("/icons", express.static("node_modules/lucide-static/icons"));
app.use(
  "/fonts",
  express.static("node_modules/@fontsource-variable/manrope/files"),
);
app.get("/api/cities", (req, res) => res.json(cities));
const credentials = z.object({
  email: z.email().toLowerCase(),
  password: z.string().min(8).max(200),
});
app.post(["/api/signup", "/api/eval/token"], (req, res) => {
  const p = profile.parse(req.body.profile ?? req.body),
    token = secret();
  let email = null,
    password = null;
  if (req.path === "/api/signup") {
    const c = credentials.parse(req.body);
    email = c.email;
    const salt = secret();
    password = salt + ":" + scryptSync(c.password, salt, 64).toString("hex");
  }
  const state = { profile: p, cart: {}, orders: [] };
  const result = db
    .prepare(
      "INSERT OR IGNORE INTO users(email,password,token,state) VALUES(?,?,?,?)",
    )
    .run(email, password, hash(token), JSON.stringify(state));
  check(result.changes, "Email already registered.");
  res.json({ token });
});
app.post("/api/login", (req, res) => {
  const { email, password } = credentials.parse(req.body);
  const row = db
    .prepare("SELECT id,password FROM users WHERE email=?")
    .get(email);
  const [salt, key] = row?.password.split(":") ?? [];
  check(
    row &&
      timingSafeEqual(scryptSync(password, salt, 64), Buffer.from(key, "hex")),
    "Invalid login.",
  );
  const token = secret();
  db.prepare("UPDATE users SET token=? WHERE id=?").run(hash(token), row.id);
  res.json({ token });
});
app.use((req, res, next) => {
  const token = req.headers.authorization?.match(/^Bearer (\S+)$/i)?.[1];
  const row =
    token && db.prepare("SELECT id FROM users WHERE token=?").get(hash(token));
  if (!row) return res.status(401).json({ error: "Sign in again." });
  req.token = token;
  req.update = (fn) => {
    db.exec("BEGIN IMMEDIATE");
    try {
      const u = JSON.parse(
        db
          .prepare("SELECT state FROM users WHERE id=? AND token=?")
          .get(row.id, hash(token)).state,
      );
      const result = fn(u);
      db.prepare("UPDATE users SET state=? WHERE id=?").run(
        JSON.stringify(u),
        row.id,
      );
      db.exec("COMMIT");
      return result;
    } catch (e) {
      db.exec("ROLLBACK");
      throw e;
    }
  };
  next();
});
app.get("/api/profile", (req, res) => res.json(req.update((u) => u.profile)));
app.put("/api/profile", (req, res) =>
  res.json(
    req.update((u) => {
      u.profile = profile.parse(req.body);
      u.cart = {};
      invalidate(u);
      delete u.filters;
      return u.profile;
    }),
  ),
);
app.get("/api/orders", (req, res) =>
  res.json(req.update((u) => u.orders.map(status))),
);
app.post("/api/:name", (req, res, next) => {
  if (req.params.name === "chat") return next();
  res.json(req.update((u) => execute(u, req.params.name, req.body ?? {})));
});
app.post("/mcp", async (req, res) => {
  const server = new McpServer({ name: "twiggy", version: "1.0.0" });
  for (const [name, t] of Object.entries(tools)) {
    server.registerTool(
      name,
      {
        description: t.description,
        inputSchema: t.input,
        outputSchema: t.output,
      },
      (args) => {
        const value = req.update((u) => execute(u, name, args));
        return {
          structuredContent: value,
          content: [{ type: "text", text: JSON.stringify(value) }],
        };
      },
    );
  }
  const transport = new StreamableHTTPServerTransport({
    sessionIdGenerator: undefined,
    enableJsonResponse: true,
  });
  res.on("close", () => server.close());
  await server.connect(transport);
  await transport.handleRequest(req, res, req.body);
});
app.all("/mcp", (req, res) => res.set("Allow", "POST").sendStatus(405));
const active = new Set();
app.post("/api/chat", async (req, res) => {
  const message = z.string().trim().min(1).max(1000).parse(req.body.message);
  check(!active.has(req.token), "Please wait for the current reply.");
  active.add(req.token);
  res.type("application/x-ndjson").set("Cache-Control", "no-store");
  const send = (value) => res.write(JSON.stringify(value) + "\n");
  try {
    const reply = await chat(message, req, send);
    for (const part of reply.match(/\S+\s*/g) ?? []) {
      send({ text: part });
      if (!process.env.FAST)
        await new Promise((resolve) => setTimeout(resolve, 24));
    }
  } catch (e) {
    send({ text: e.message });
  } finally {
    active.delete(req.token);
    res.end();
  }
});
app.get("/api/events", (req, res) => {
  res.set({ "Content-Type": "text/event-stream", "Cache-Control": "no-cache" });
  res.flushHeaders();
  let last = "";
  const timer = setInterval(() => {
    try {
      const value = req.update((u) =>
        JSON.stringify({
          cart: execute(u, "view_cart", {}),
          order: u.orders[0] && status(u.orders[0]),
        }),
      );
      if (value !== last) {
        res.write("data: " + value + "\n\n");
        last = value;
      } else res.write(": heartbeat\n\n");
    } catch {
      clearInterval(timer);
      res.end();
    }
  }, 1500);
  res.on("close", () => clearInterval(timer));
});
app.use((err, req, res, next) =>
  res
    .status(400)
    .json({
      error: err instanceof z.ZodError ? err.issues[0].message : err.message,
    }),
);
export const listener = app.listen(
  Number(process.env.PORT ?? 3000),
  process.env.HOST ?? "127.0.0.1",
  () => console.log("Twiggy http://127.0.0.1:" + listener.address().port),
);
