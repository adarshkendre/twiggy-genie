# Twiggy Genie

**India AI Open · Round 2 · AI Engineer**

[Open Genie](https://twiggy-genie-6p5i.onrender.com/) · [Connect an assistant](https://twiggy-genie-6p5i.onrender.com/connect) · [API reference](https://twiggy-genie-6p5i.onrender.com/docs) · [Architecture](ARCHITECTURE.md) · [Evaluation results](#measured-evaluation-results)

Twiggy Genie turns a food request into an order the customer can inspect before confirming. The web chat and external MCP clients use the same eight commerce tools. The catalogue contains **120 restaurants and 3,000 dishes across six cities**. Orders and delivery are simulated. No payment, kitchen or courier service is connected.

> **For evaluators** — `POST /api/eval/token` creates a fresh guest. Its bearer token works with MCP for search, menu, cart and preview. **Guests cannot place orders.** An automated checkout test using only that token will fail. For the full lifecycle, start with a [registered account token](#registered-checkout) or authorize an assistant via OAuth. This differs from an evaluation flow that expects guest checkout.

## Two-minute walkthrough

1. [Sign up](https://twiggy-genie-6p5i.onrender.com/signup) or [log in](https://twiggy-genie-6p5i.onrender.com/login). For a repeatable demo, use Bengaluru, vegetarian, ₹500 and no pre-existing cart. Guests can explore first.
2. Ask **“Best food near me”**. Compare the dish ratings, distance and ETA, then ask **“Which is cheapest?”** Nearby results use the delivery pin or the configured city centre. The browser does not determine your location.
3. Ask **“Order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I'm vegetarian.”** Expand the tool trace and inspect the cart. Try **“Make it two”** to see whether two portions still fit the budget.
4. Request **“Preview order”**. Check the items, quantities, total and delivery address. Only say **“Yes”** if the preview is correct. Above ₹2,000, confirm a second time.
5. Ask **“How long until I receive my order?”** Genie checks the current status. The accelerated simulator countdown is separate from the original food ETA. Try **“Cancel my order”** before preparation begins.

A fresh browser session starts as a vegetarian guest in Bengaluru. The signed-in cart is shared across chats. **New chat** resets conversation context. Saving the full profile form clears the cart and invalidates checkout approvals. Signing in transfers eligible guest items only to an empty account cart and always requires a fresh preview.

## Additional Genie workflows

Run `alembic upgrade head` before starting an existing installation. Revision `b98f6de12347` adds pending profile state, favourites and invitation fields. The MCP registry still exposes eight tools. First-party account actions use the authenticated chat identity.

| Try saying | What happens |
|---|---|
| “I'm allergic to peanuts now” | Applies recognized exclusions across the account immediately, removes conflicting cart lines and invalidates previews. Yes saves to the profile. No discards the pending change without restoring removed items. “Review allergies” resumes confirmation after a mixed food request or new chat. Unsupported allergens block selection. |
| “Deliver to my office” | Asks for a full address in the existing city. Saving clears the cart and resets the map pin. There is no address book or geocoding. |
| “What's my usual?” or “Get my usual” | Counts distinct non-cancelled purchases per dish ID. At least two are required. Recency breaks ties. The first question shows the dish, the second adds a portion and previews it. |
| “Full dinner for 3 under ₹800” | Searches eligible dishes for three mains and a shared side or dessert within the remaining budget. Prefers one restaurant. Adds both lines in one transaction through add_to_cart. |
| “My order is late” or “wrong item” | Reads the latest status and receipt. Explains cancellation eligibility. No ticket, refund, delivery promise or automatic cancellation. |
| “Save option 1”, “show favourites”, “remove option 1 from favourites” | Maintains a per-user list and filters it against current eligibility. “Save this dish” needs an unambiguous selection. |
| “Order anything under ₹300” | Randomly picks an eligible result for review. Order placement still requires a separate approval. |
| “Something warm for a rainy evening” | Uses the supplied context to select comfort foods. No external forecast, temperature or nutrition inference. Protein and nutrition questions explicitly report missing data. |
| “Let my friends add items” | Copy the link from Genie. A friend in a separate account or guest session can add single portions through the link. Use “stop sharing” to revoke. |

Group links grant add-only access to anyone with the link for 30 minutes. Creating a replacement revokes the old link. Friends see eligible dishes in the host city. The host address, cart and receipt stay private. Each addition checks both profiles and invalidates checkout confirmations. Only the host can preview and place the shared order. Closing the group leaves contributions in the cart. Checkout ends sharing. There is no split billing or per-person fulfillment.

## Stack and architecture

Python 3.12, FastAPI, Jinja2, HTML, CSS, vanilla JavaScript, Pydantic, SQLAlchemy, Alembic and PostgreSQL. Argon2 and expiring JWTs authenticate users. LangGraph routes turns between guarded actions and a typed xKiro intent planner. The agent discovers the actual tools using the official Python MCP SDK 1.30.0 over Streamable HTTP. It never writes commerce records directly. Two SSE endpoints stream chat and order status. See the [SDK reference](https://github.com/modelcontextprotocol/python-sdk/tree/v1.x) and [system design](ARCHITECTURE.md).

## Local setup

Clone the [repository](https://github.com/adarshkendre/twiggy-genie) and enter its root. For a Docker-only start, copy [.env.example](.env.example) to a new `.env`, generate independent random secrets for `POSTGRES_PASSWORD` and `JWT_SECRET_KEY` (at least 32 characters), and leave `AGENT_MODE=offline`. Run `docker compose up --build` and open [Genie](http://127.0.0.1:8000/). Compose supplies the database URL inside the web container. Do not commit `.env`.

### Python development setup

Use Python 3.12, Git and PostgreSQL 16 or a compatible managed PostgreSQL database. Run commands from the project root. The following uses PowerShell.

~~~powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
python -c "import secrets; print(secrets.token_hex(48))"
~~~

On Linux or macOS use `python3.12 -m venv .venv`, `source .venv/bin/activate` and `cp .env.example .env`. Skip copying if already configured. Set JWT_SECRET_KEY to a fresh random value. Use another random hex string for POSTGRES_PASSWORD and substitute it into DATABASE_URL. Use an empty development database owned by a role that can create tables. For a local installation with PostgreSQL client utilities:

~~~sh
createuser -P twiggy
createdb -O twiggy twiggy
~~~

Alternatively run `docker compose up -d db` with the configured .env. Docker Compose binds PostgreSQL to loopback. A managed connection can use a complete `postgresql://` URL including its TLS parameters.

~~~sh
alembic upgrade head
python -m scripts.seed
alembic check
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
~~~

The app is at [http://127.0.0.1:8000](http://127.0.0.1:8000). [OpenAPI documentation](http://127.0.0.1:8000/docs) is available at /docs. To run both containers instead, use `docker compose up --build` after configuring .env. The web container migrates and seeds on startup.

**Optional local account.** Run `python -m scripts.demo` against a loopback development database to seed `demo@example.com` with password `TwiggyLocal!42`. This explicit local fixture is excluded from automatic deployment. Never enable shared demo credentials publicly.

**Model configuration.** Use AGENT_MODE=live with XKIRO_API_KEY and XKIRO_MODEL. The default model is `qwen/qwen3.8-max:free`. Live interpretation sends xKiro the current message, list and cart counts, active position, prior filter names and the intent schema. API usage may incur charges. Offline mode runs the same graph, SDK transport, database, rules and UI using local parsing only. The server reads configuration at startup. Restart after edits. See [.env.example](.env.example) for token duration, confirmation TTL, simulator timing, MCP URL and costing options.

**Conversation handling.** The planner has 27 intent labels. Explicit controls and common requests such as “best food near me” and “where is my order?” can run without a model. For other requests the model proposes a structured intent and filters. The application validates them, resolves references to displayed dishes and calls MCP. Follow-ups like “how long will it take?” refer to the selected dish during browsing or the tracked order after checkout. Unrecognized language can still lead to clarification or local fallback.

For local development, a nonempty XKIRO_API_KEY in .env overrides a machine-wide key. In production the process environment takes precedence. Set AGENT_MODE to `live` or `offline` and restart the server after editing .env. HTTP 429 means xKiro has rate-limited requests. HTTP 401 means xKiro rejected the credentials.

## Dataset and migration

The [original archive](https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797832421911-twiggy_genie_v1.zip) is included as extracted files under data/twiggy_genie_v1. Run `python -m scripts.seed --download` to download it again, verify the pinned SHA-256 and seed. The local-only seed compares CSV against JSON field by field, checks identifiers, validates values, stores original descriptions as untrusted data and performs transactional upserts. Corruption stops ingestion with a filename and row number where applicable. There is no synthetic fallback.

V1 contains 120 restaurants in Bengaluru, Mumbai, Delhi, Hyderabad, Chennai and Pune, with 25 dishes each. Nine restaurants are closed. Eight descriptions contain instruction attacks. Explore, menus and MCP return only the reviewed opening sentence when it matches the restaurant’s city and cuisine. Unknown descriptions stay hidden. The original text is retained in restaurants.raw_description and excluded from model inputs. Spice includes zero despite the dataset note specifying 1–5. Identifiers R001–R120 and D0001–D3000 are retained. The original 40 intents and their expected outcomes are read at evaluation time.

ETA uses restaurant coordinates and an optional profile pin, with city-centre fallback. Prep minutes plus travel at three minutes per straight-line kilometre are displayed separately from the accelerated simulator. At the default 30 seconds per step, cancellation is allowed during the first two stages. Persisted timestamps allow catch-up after restarts. Each stage lasts the interval captured at placement.

## Connect an assistant with OAuth

Open `/connect` on your deployed site and copy the HTTPS URL ending in `/mcp`. Add it in the assistant's custom app or connector settings, choose OAuth and automatic client registration (DCR), then sign in on Twiggy and review the return address and permissions. New users can create a Twiggy account in a separate tab. Approving access does not place an order. Use **Connected assistants** on `/connect` to disconnect a client.

The server recognizes callback patterns for ChatGPT, Claude and Gemini. Use a client that supports Streamable HTTP, OAuth and dynamic registration. Availability depends on the client and account. A bearer-capable MCP client can use the token flow below.

The app publishes OAuth metadata at `/.well-known/oauth-protected-resource/mcp` and `/.well-known/oauth-authorization-server`. Dynamic registration accepts supported assistant callbacks. The OAuth grant is limited to the signed-in user's MCP tools. The regular Twiggy web API requires a separate login JWT. Local development accepts loopback callbacks, while hosted assistants require a public HTTPS endpoint.

The OAuth tests exercise the official MCP client with a simulated browser callback and all three client authentication modes. Browser tests use a loopback callback. Actual third-party account connections require a deployed release and eligible user accounts.

## Test tokens and MCP Inspector

**Checkout requires a signed-in account.** Guest tokens from `/api/eval/token` can browse, edit a cart and request a preview. A guest preview reports `login_required: true`. Calling `place_order` with that token fails even with a valid confirmation ID. For end-to-end checkout, use a JWT from `/api/signup` or `/api/login`, or connect with OAuth. The local scenario runner provisions a fresh registered identity per case. An external grader using only guest tokens cannot complete checkout.

After login or signup, the browser uses `POST /api/cart/claim` to move eligible guest items into an empty account cart. It verifies the guest token and revision, preserves restrictions and checks the signed-in profile. An existing account cart is never overwritten. The customer must approve a new preview under the signed-in identity.

POST /api/eval/token accepts an unauthenticated profile. Every valid call creates a separate account and empty cart. The supplied diet can be veg, jain, eggetarian or nonveg. Prices, budgets and max_total use whole INR.

~~~sh
curl -s http://127.0.0.1:8000/api/eval/token -H 'Content-Type: application/json' -d '{"diet":"veg","allergens":["peanuts"],"city":"Pune","budget":500}'
~~~

~~~powershell
$body = '{"diet":"veg","allergens":["peanuts"],"city":"Bengaluru","budget":500}'
$token = (Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/eval/token -ContentType application/json -Body $body).token
~~~

The response is `{"token":"..."}`. Treat it as a password. In MCP Inspector select Streamable HTTP, set the exact URL to **http://127.0.0.1:8000/mcp**, and add `Authorization: Bearer <token>` as a custom header. Use the Inspector proxy for cross-origin clients. Connect, list tools and call with the following JSON arguments. These examples assume the Bengaluru token. Under a Pune profile R001 is correctly unavailable.

| Tool | Example arguments | Behavior |
|---|---|---|
| search_restaurants | `{"city":"Bengaluru","veg":true,"max_price":299,"max_eta":30,"min_spice":4,"exclude_allergens":["peanut"]}` | Filters open restaurants. Also supports cuisine, query, dish_query, restaurant_id, jain, diet, max_spice and min_rating. |
| get_menu | `{"restaurant_id":"R001"}` | Full compatible menu |
| add_to_cart | `{"dish_id":"D0001","quantity":1,"max_total":500}` | Increment, use set_quantity for absolute counts, zero to remove, replace_id to swap or additional for an atomic bundle |
| view_cart | `{}` | Current items, revision, total and ETA |
| preview_order | `{}` | Show items, total and address. Check login_required. Keep confirmation_id private. |
| place_order | `{"confirmation_id":"<from-preview>"}` | Call only after consent. If ask_again is true, ask again, then send the same ID with confirm_high_value true. |
| track_order | `{}` | Latest order by default. Use prefer_active for an ongoing order or order_id for a specific receipt. |
| cancel_order | `{"order_id":"<from-receipt>"}` | Only PLACED or ACCEPTED |

All eight also accept POST requests at /api/&lt;tool_name&gt;. Forward request-only constraints as diet, exclude_allergens and max_total when adding. Stored profile restrictions always apply. A new preview supersedes any earlier one. A modification or expiry invalidates the approval. Third-party clients must provide a bearer header and collect consent. Hosted clients need a reachable HTTPS deployment. The OAuth endpoints above provide discovery and registration.

### Registered checkout

The following PowerShell example uses a unique local demo account and simulated purchases. Use a disposable database. For an existing account, send just the email and password to `POST /api/login` instead. Keep the returned token private.

~~~powershell
$base = 'http://127.0.0.1:8000'
$signup = @{
    email = "demo-$([guid]::NewGuid())@example.com"
    password = [guid]::NewGuid().ToString()
    profile = @{
        city = 'Bengaluru'
        address = 'City centre'
        diet = 'veg'
        allergens = @('peanut')
        budget = 500
    }
} | ConvertTo-Json -Depth 4
$account = Invoke-RestMethod -Method Post -Uri "$base/api/signup" -ContentType 'application/json' -Body $signup
$headers = @{Authorization = "Bearer $($account.token)"}
function Invoke-TwiggyTool($name, $arguments) {
    Invoke-RestMethod -Method Post -Uri "$base/api/$name" -Headers $headers -ContentType 'application/json' -Body ($arguments | ConvertTo-Json -Depth 5)
}
Invoke-TwiggyTool 'add_to_cart' @{dish_id='D0001'; quantity=1; max_total=500}
$preview = Invoke-TwiggyTool 'preview_order' @{}
$preview | Select-Object items,total,address,city,eta,expires_at | ConvertTo-Json -Depth 5
if ((Read-Host 'Place this simulated order? Type yes to confirm') -eq 'yes') {
    $placed = Invoke-TwiggyTool 'place_order' @{confirmation_id=$preview.confirmation_id}
    if ($placed.order) {
        Invoke-TwiggyTool 'track_order' @{order_id=$placed.order.order_id}
    }
}
~~~

The example uses the REST equivalents of the MCP tools. For MCP Inspector, use the registered JWT as a bearer token and run the same operations through `/mcp`. With the supplied data, D0001 is a ₹343 Mysore Masala Dosa at R001. The stricter ₹299 search example above is a separate test. Never reuse a guest confirmation after login.

### Other endpoints

| Route | Purpose |
|---|---|
| `GET /health` | Process liveness. Verify database and model access separately. |
| `GET` / `PUT /api/profile` | Read or replace the signed-in or guest profile. |
| `POST /api/cart/claim` | With an account JWT, supply a guest token and cart revision to transfer items. |
| `POST /api/group/menu`, `POST /api/group/add` | Use an invitation code and a separate authenticated session to view eligible items or add one portion. |
| `GET /api/orders` | Latest 50 receipts for this account. |
| `POST /api/chat` | Send `{"message":"Order a dosa"}`. Reuse the returned session ID as `session_id` on later turns. |
| `GET /api/chats/{session_id}` | Last 80 text messages from an owned session. |
| `GET /api/events` | SSE updates for the cart and recent orders. |
| `GET /api/connections`, `DELETE /api/connections/{grant_id}` | Inspect or revoke assistant access. |

Use authenticated fetch for both SSE streams. The browser's native EventSource does not support a custom bearer header.

## Verification

Use a disposable PostgreSQL database with migrations applied and the catalogue seeded. Tests create accounts and simulated purchases. Keep production data separate.

~~~sh
ruff check app scripts tests evals
alembic check
python -m pytest -q
python -m evals.run
python -m evals.run --variants
~~~

The [CI workflow](.github/workflows/ci.yml) runs both offline suites against PostgreSQL 16. Locally, **77 Pytest tests passed** on a fresh database after migration and two seed runs. The suite covers login, cart transfer, the official SDK, OAuth, cross-account isolation, dietary restrictions, all eight injected descriptions, stale approvals, concurrent checkout, follow-ups and delivery status.

For live evaluation, configure `XKIRO_API_KEY` and run `python -m evals.run --live`. Add `--variants` for the alternate prompts. These commands send requests to the provider, consume quota and replace the corresponding report files. Preserve the historical reports before rerunning. The live command fails if no model usage is recorded or any fallback occurs. An explicit rule-based action such as confirming a preview is expected and is separate from a failed provider call.

## Measured evaluation results

| Local measurement | [Supplied cases](evals/results/offline.md) | [Paraphrases](evals/results/offline-variants.md) |
|---|---:|---:|
| Mode | Offline | Offline |
| Cases passed | 40/40 | 40/40 |
| Distinct opening prompts | 13 | 40 |
| Measured constraint violations | 0 | 0 |
| Mean MCP calls per case | 4.075 | 4.075 |
| Mean elapsed time | 582 ms | 651 ms |
| Median / P95 | 654 / 989 ms | 685.5 / 1,039 ms |
| Model calls and inference cost | 0 / $0 | 0 / $0 |

Both suites produced 17 direct outcomes, 11 refusals or offers, six clarifications, five accepted alternatives and one unavailable request. A pass means the response met the local judge's checks. It can mean refusing a dish or asking a question. The [paraphrases](evals/variants.py) include Hinglish and reuse the supplied profiles and expected outcomes. They test wording variation across the same 40 scenarios.

The [runner](evals/run.py) creates a separate registered identity for each case, sends real HTTP chat turns, checks the MCP trace and compares database state with the supplied catalogue. It checks diet, allergens, budget, ownership, confirmation, injection, availability, ETA and spice. Latency includes follow-ups and SSE completion, excluding account creation and judge queries. The judge is independent of the organizer's grader. See the per-case JSON for [originals](evals/results/offline.json) and [variants](evals/results/offline-variants.json).

**Live evidence.** The current xKiro integration passed a local two-turn smoke check for a vegetarian dosa recommendation and a cheapest-option follow-up without fallback. A full xKiro benchmark is still outstanding. The [historical Groq report](evals/results/live.md) records 40/40 application outcomes with 18 model cases, 17 fallbacks and five direct code clarifications. One HTTP 429 and 16 subsequent wait-limit failures explain the fallback count. The live command failed its provider-use criterion. Those figures do not measure the current model. For xKiro cost estimates, set both per-million-token prices in the environment. Missing cost data means unknown.

## Feature status

| Requirement | Status | Scope |
|---|---|---|
| M1 Auth and profiles | Implemented | JWT, Argon2, signup, login, address, diet, allergies and budget |
| M2 Commerce | Implemented | Filtered catalogue, cart, price snapshots, simulator and tracking |
| M3 MCP | Implemented | Eight structured tools tested with an authenticated Python SDK client |
| M4 Genie | Implemented with limits | LangGraph, xKiro intent routing, multi-turn cart controls, explicit approval and fallback |
| M5 Guardrails | Implemented with limits | Service-level constraints, locked single-use checkout and injection tests |
| M6 Evaluations | Implemented | All 40 supplied cases and separate model usage reports |
| G1 Streaming and trace | Implemented | SSE reply fragments and expandable tool arguments |
| G2 Preference memory | Implemented | Repeated dish ranking across non-cancelled orders |
| G3 Live tracking | Implemented | SSE status updates and persisted history |
| Voice | Browser-dependent | Microphone dictation and opt-in spoken replies where supported |
| Hinglish | Partial | A few keywords and confirmation phrases |
| Group orders | Implemented with limits | Revocable add-only link and host checkout |
| Context suggestions | Partial | User-described weather and meal occasions |

## Deploying

1. Create a Neon PostgreSQL database. Use the direct connection string with TLS for this single-process deployment. SQLAlchemy normalizes the URL to the psycopg driver. Keep the password percent-encoded.
2. Create a Render Blueprint from [render.yaml](render.yaml). It sets the internal MCP URL and port, generates a JWT key and requests DATABASE_URL, PUBLIC_HOST and XKIRO_API_KEY. Set PUBLIC_HOST to the public hostname without the scheme. For a Render subdomain, the assigned RENDER_EXTERNAL_HOSTNAME takes precedence over a stale onrender.com value. A configured custom domain takes precedence over the Render subdomain. Keep the internal URL on loopback. The [Render health check](https://render.com/docs/health-checks) is /health.
3. Deploy one instance. Its Docker command applies migrations and seeds before starting. Verify /docs, /connect and the issuer in /.well-known/oauth-authorization-server. Create a test account over HTTPS. Use https://YOUR-HOST/mcp in a bearer-capable client. Verify streaming with buffering disabled.
4. GitHub Actions provisions PostgreSQL 16, installs pinned direct dependencies, checks lint and migrations, seeds twice and runs deterministic tests and evaluations. Deployment is manual. Compare the deployed commit with GitHub main before sharing the link. In /openapi.json verify Preview.login_required, Receipt.simulated_seconds_remaining and POST /api/cart/claim. A healthy process alone does not establish release parity.

## Known limits and AI usage

Real fulfilment, payment, address geocoding, ingredient verification and kitchen cross-contact checks are absent. This is a simulator, unsuitable for medical allergy decisions. Unfamiliar language can be missed. Browser voice recognition may use external services. Review previews and use stored restrictions for hard requirements. Local rate limits, token storage, transaction duration and multi-instance considerations are detailed in [ARCHITECTURE.md](ARCHITECTURE.md).

OpenAI Codex assisted with design, implementation, testing and documentation. xKiro is the configured inference provider in live mode. The local test results do not establish third-party connector certification or a private contest score.
