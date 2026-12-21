const $ = (id) => document.getElementById(id);
const node = (tag, parent, text, cls) => {
  const el = document.createElement(tag);
  if (text) el.textContent = text;
  if (cls) el.className = cls;
  parent.append(el);
  return el;
};
function button(parent, text, fn, cls) {
  const el = node("button", parent, text, cls);
  el.type = "button";
  el.onclick = fn;
  return el;
}
function icons() {
  document
    .querySelectorAll("[data-i]")
    .forEach((i) =>
      i.style.setProperty("--icon", "url(/icons/" + i.dataset.i + ".svg)"),
    );
}
icons();
let token = localStorage.twiggy,
  profile,
  cities,
  busy = false,
  speak = false,
  lastStatus = "";
async function api(path, body, method = body ? "POST" : "GET") {
  const r = await fetch("/api/" + path, {
    method,
    headers: {
      authorization: "Bearer " + token,
      "Content-Type": "application/json",
    },
    body: JSON.stringify(body),
  });
  if (!r.ok) throw Error((await r.json()).error);
  return ["chat", "events"].includes(path) ? r : await r.json();
}
function login(t, guest = false) {
  localStorage.twiggy = t;
  localStorage.guest = guest;
  location.reload();
}
function renderCart(c) {
  const root = $("cart");
  root.replaceChildren();
  const n = c.items.reduce((n, d) => n + d.quantity, 0);
  $("count").textContent = n + (n === 1 ? " item" : " items");
  $("mobileCount").textContent = n;
  if (!n) {
    const el = node("div", root, "", "empty");
    node("img", el).src = "/bag.svg";
    node("h3", el, "Your cart is empty");
    node("p", el, "Tell Genie what you’re craving to start adding dishes.");
    return;
  }
  for (const d of c.items) {
    const line = node("div", root, "", "line");
    node("strong", line, d.name);
    node("p", line, d.restaurant + " · " + d.eta + " min");
    const row = node("div", line, "", "row");
    node("strong", row, "₹" + d.price * d.quantity);
    const controls = node("div", row, "", "row");
    const change = async (delta) => {
      try {
        renderCart(
          await api("add_to_cart", {
            dish_id: d.id,
            set: true,
            quantity: d.quantity + delta,
          }),
        );
      } catch (e) {
        alert(e.message);
      }
    };
    button(controls, "−", () => change(-1));
    node("b", controls, String(d.quantity));
    button(controls, "+", () => change(1));
  }
  const total = node("div", root, "", "line row");
  node("strong", total, "Total");
  node("strong", total, "₹" + c.total);
  button(root, "Preview order", () => ask("Preview order"), "primary");
}
function modal(title) {
  $("title").textContent = title;
  $("body").replaceChildren();
  $("dialog").showModal();
  return $("body");
}
$("close").onclick = () => $("dialog").close();
$("mobileCart").onclick = () =>
  document.querySelector("aside").classList.add("open");
$("closeCart").onclick = () =>
  document.querySelector("aside").classList.remove("open");
$("orders").onclick = async () => {
  const root = modal("Your orders"),
    list = await api("orders");
  if (!list.length) node("p", root, "No orders yet.");
  for (const o of list) {
    const row = node("div", root, "", "line");
    node("b", row, o.items.map((d) => d.quantity + " × " + d.name).join(", "));
    node("p", row, "₹" + o.total + " · " + o.status.replaceAll("_", " "));
    if (["PLACED", "ACCEPTED"].includes(o.status))
      button(row, "Cancel order", async () => {
        try {
          await api("cancel_order", { order_id: o.order_id });
          $("orders").click();
        } catch (e) {
          alert(e.message);
        }
      });
  }
};
function settings(mode = "profile") {
  const root = modal(
    { profile: "Your profile", signup: "Create account", login: "Log in" }[
      mode
    ],
  );
  const form = node("form", root);
  const field = (name, label, values, type = "text") => {
    const l = node("label", form, label);
    const el = node(values ? "select" : "input", l);
    if (values)
      for (const value of values) node("option", el, value).value = value;
    else el.type = type;
    el.name = name;
    el.required = name !== "allergens";
    el.value = profile[name] ?? "";
    return el;
  };
  if (mode !== "profile") {
    field("email", "Email", null, "email");
    field("password", "Password", null, "password").minLength = 8;
  }
  if (mode !== "login") {
    field("city", "City", cities);
    field("address", "Delivery address");
    field("diet", "Diet", ["veg", "jain", "eggetarian", "nonveg"]);
    field("allergens", "Allergens, separated by commas");
    field("budget", "Default budget (₹)", null, "number").min = 0;
    if (mode === "profile")
      node("p", form, "Saving preferences clears your cart.");
  }
  const error = node("p", form);
  node(
    "button",
    form,
    { profile: "Save preferences", login: "Log in", signup: "Sign up" }[mode],
    "primary",
  );
  form.onsubmit = async (e) => {
    e.preventDefault();
    const data = Object.fromEntries(new FormData(form));
    if (mode !== "login") {
      data.budget = Number(data.budget);
      data.allergens = data.allergens
        .split(",")
        .map((a) => a.trim())
        .filter(Boolean);
    }
    try {
      const result = await api(mode, data, mode === "profile" ? "PUT" : "POST");
      if (mode === "profile") location.reload();
      else login(result.token);
    } catch (e) {
      error.textContent = e.message;
    }
  };
  if (localStorage.guest === "true") {
    node(
      "p",
      root,
      "You’re trying Genie as a guest. Accounts start with a new cart.",
    );
    if (mode !== "login") button(root, "Log in", () => settings("login"));
    if (mode !== "signup")
      button(root, "Create account", () => settings("signup"));
  } else
    button(root, "Log out", () => {
      localStorage.removeItem("twiggy");
      location.reload();
    });
}
for (const key of ["account", "edit", "locationBtn"])
  $(key).onclick = () => settings();
function showChat() {
  $("welcome").hidden = true;
  $("scroll").scrollTop = $("scroll").scrollHeight;
}
function display(event, trace) {
  if (event.tool) {
    const t = node("details", trace);
    node("summary", t, event.tool.replaceAll("_", " "));
    node("code", t, JSON.stringify(event.args));
  }
  if (event.preview) {
    const p = event.preview,
      box = node("div", trace, "", "preview");
    for (const d of p.items) {
      node(
        "strong",
        box,
        d.quantity + " × " + d.name + " · ₹" + d.price * d.quantity,
      );
      node(
        "p",
        box,
        d.restaurant + " · " + d.diet + " · Spice " + d.spice + "/5",
      );
      node("p", box, "Listed allergens: " + (d.allergens.join(", ") || "none"));
    }
    node("b", box, "₹" + p.total + " total · " + p.eta + " min");
    node("p", box, p.address + ", " + p.city);
  }
  for (const d of event.choices ?? [])
    button(
      trace,
      d.name + " · " + d.restaurant + " · ₹" + d.price,
      () => ask("Order " + d.name + " from " + d.restaurant),
      "choice",
    );
}
async function read(response, callback) {
  let buffer = "";
  for await (const chunk of response.body.pipeThrough(
    new TextDecoderStream(),
  )) {
    const lines = (buffer + chunk).split("\n");
    buffer = lines.pop();
    for (const line of lines)
      if (line && !line.startsWith(":"))
        callback(JSON.parse(line.replace(/^data: /, "")));
  }
}
async function ask(message) {
  if (busy || !message.trim()) return;
  busy = $("send").disabled = true;
  $("message").value = "";
  $("closeCart").click();
  const root = $("messages");
  node("div", root, message, "user");
  const trace = node("div", root),
    reply = node("div", root, "…", "bot");
  let text = "";
  showChat();
  try {
    await read(await api("chat", { message }), (event) => {
      display(event, trace);
      if (event.text) reply.textContent = text += event.text;
      showChat();
    });
    renderCart(await api("view_cart", {}));
    if (text.includes("Shall I") || text.includes("confirm again"))
      button(
        reply,
        "Yes, confirm",
        (e) => {
          e.target.disabled = true;
          ask("Yes");
        },
        "choice",
      );
    if (speak) speechSynthesis.speak(new SpeechSynthesisUtterance(text));
  } catch (e) {
    reply.textContent = e.message;
  }
  busy = $("send").disabled = false;
  showChat();
}
$("composer").onsubmit = (e) => {
  e.preventDefault();
  ask($("message").value);
};
document
  .querySelectorAll("[data-prompt]")
  .forEach((b) => (b.onclick = () => ask(b.dataset.prompt)));
$("reset").onclick = async () => {
  if (busy) return;
  await api("chat", { message: "no" });
  $("messages").replaceChildren();
  $("welcome").hidden = false;
};
$("sound").onclick = () => {
  speak = !speak;
  $("sound").firstChild.dataset.i = speak ? "volume-2" : "volume-x";
  icons();
  if (!speak) speechSynthesis.cancel();
};
const Speech = window.SpeechRecognition || window.webkitSpeechRecognition;
if (!Speech) $("mic").hidden = true;
$("mic").onclick = () => {
  const rec = new Speech();
  rec.lang = "en-IN";
  rec.start();
  $("mic").style.color = "orange";
  rec.onend = () => ($("mic").style.color = "");
  rec.onresult = (e) => {
    $("message").value = e.results[0][0].transcript;
    $("message").focus();
  };
};
async function stream() {
  while (true) {
    try {
      await read(await api("events"), ({ order, cart }) => {
        renderCart(cart);
        if (order) {
          const key = order.order_id + order.status;
          if (
            key !== lastStatus &&
            (lastStatus || !["DELIVERED", "CANCELLED"].includes(order.status))
          ) {
            node(
              "div",
              $("messages"),
              "Order · " + order.status.replaceAll("_", " "),
              "tracking",
            );
            showChat();
          }
          lastStatus = key;
        }
      });
    } catch {}
    await new Promise((r) => setTimeout(r, 3000));
  }
}
cities = await api("cities");
if (!token)
  login(
    (
      await api("eval/token", {
        city: cities[0],
        diet: "veg",
        allergens: [],
        budget: 500,
      })
    ).token,
    true,
  );
else {
  try {
    profile = await api("profile");
  } catch {
    localStorage.removeItem("twiggy");
    location.reload();
  }
  $("city").textContent = profile.city;
  for (const tag of [
    profile.diet === "veg" ? "Vegetarian" : profile.diet,
    ...profile.allergens.map((a) => "No " + a),
    "₹" + profile.budget + " budget",
  ])
    node("span", $("tags"), tag);
  renderCart(await api("view_cart", {}));
  stream();
}
