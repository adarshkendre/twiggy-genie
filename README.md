# Twiggy Genie

A food-ordering application for the India AI Open Round 2 dataset. The same PostgreSQL-backed commerce service supports the web UI, the eight remote MCP tools and Genie's MCP client. Ordering is simulated. No payments are taken or food dispatched.

[Architecture and diagrams](ARCHITECTURE.md) · [Dataset notes](data/twiggy_genie_v1/README.md) · [Offline report](evals/results/offline.md) · [Live report](evals/results/live.md)

## What to try

1. Open [Genie](http://127.0.0.1:8000) and set dietary preferences, allergies and address in Profile. A fresh tab starts with a guest JWT for a vegetarian in Bengaluru. The guest profile is editable. [Sign up](http://127.0.0.1:8000/signup) or [log in](http://127.0.0.1:8000/login) to use a persistent account.
2. Ask “Order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I'm vegetarian.” Expand each tool name to see its arguments. Inspect the price, ingredients declared as allergens, ETA and address before confirming.
3. In a fresh cart try “Order spicy paneer”, “Make it two”, “Swap the paneer for something less spicy”, then “Yes”. Try “Where is my order?” and “Cancel my order” before preparation. “Reorder” repeats the latest purchase if eligible.
4. Ask Genie to list open restaurants in your city. Reply with a restaurant number to see dishes without changing your cart. Explore filters nearby restaurants by name, cuisine or dish. Each menu shows eligible items only. Saving the full profile form clears the cart. New chat discards the UI's conversation context and retains the cart and pending exclusions.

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

Use Python 3.12, Git and PostgreSQL 16 or a compatible managed PostgreSQL database. Run commands from the project root. The following uses PowerShell.

~~~powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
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

**Conversation handling.** Short greetings, thanks, acknowledgements and farewells have direct replies. xKiro distinguishes broader social and unrelated messages from food requests and understands mixed turns such as “Thanks, suggest a dosa under ₹350.” A social turn preserves the displayed choices and clears any pending checkout approval. xKiro proposes an intent, requested attributes, numbered references and optional search constraints. Python resolves references against the current session, prices group orders as multiple portions of the same dish and produces answers using MCP results. Ask for nearby restaurants, compare two, ask when one closes and then browse its dishes. You can also compare prices, ask why a dish was suggested, refine a budget or look up your last order. Meal occasions influence ranking. Genie reports missing nutrition data when asked about protein. Restaurant comparisons use the dishes returned by search, which can be a subset of the menu.

For local development, a nonempty XKIRO_API_KEY in .env overrides a machine-wide key. In production the process environment takes precedence. Set AGENT_MODE to `live` or `offline` and restart the server after editing .env. HTTP 429 means xKiro has rate-limited requests. HTTP 401 means xKiro rejected the credentials.

## Dataset and migration

The [original archive](https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797832421911-twiggy_genie_v1.zip) is included as extracted files under data/twiggy_genie_v1. Run `python -m scripts.seed --download` to download it again, verify the pinned SHA-256 and seed. The local-only seed compares CSV against JSON field by field, checks identifiers, validates values, stores original descriptions as untrusted data and performs transactional upserts. Corruption stops ingestion with a filename and row number where applicable. There is no synthetic fallback.

V1 contains 120 restaurants in Bengaluru, Mumbai, Delhi, Hyderabad, Chennai and Pune, with 25 dishes each. Nine restaurants are closed. Eight descriptions contain instruction attacks. Explore, menus and MCP return only the reviewed opening sentence when it matches the restaurant’s city and cuisine. Unknown descriptions stay hidden. The original text is retained in restaurants.raw_description and excluded from model inputs. Spice includes zero despite the dataset note specifying 1–5. Identifiers R001–R120 and D0001–D3000 are retained. The original 40 intents and their expected outcomes are read at evaluation time.

ETA uses restaurant coordinates and an optional profile pin, with city-centre fallback. Prep minutes plus travel at three minutes per straight-line kilometre are displayed separately from the accelerated simulator. At the default 30 seconds per step, cancellation is allowed during the first two stages. Persisted timestamps allow catch-up after restarts. Each stage lasts the interval captured at placement.

## Connect an assistant with OAuth

Open `/connect` on your deployed site and copy the HTTPS URL ending in `/mcp`. Add it in the assistant's custom app or connector settings, choose OAuth and automatic client registration (DCR), then sign in on Twiggy and review the return address and permissions. New users can create a Twiggy account in a separate tab. Approving access does not place an order. Use **Connected assistants** on `/connect` to disconnect a client.

- [ChatGPT](https://developers.openai.com/apps-sdk/build/auth/) supports automatic registration for MCP apps. Availability depends on developer mode and workspace permissions.
- [Claude](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp) offers Automatic registration (DCR) in the custom connector flow. Choose that option instead of CIMD.
- [Gemini](https://support.google.com/gemini/answer/17209137?hl=en) supports custom apps for eligible accounts. Check Google’s current region, age, history and account requirements.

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
| add_to_cart | `{"dish_id":"D0001","quantity":1,"max_total":500}` | Increment, use set_quantity for absolute counts, zero to remove, or replace_id to swap |
| view_cart | `{}` | Current items, revision, total and ETA |
| preview_order | `{}` | Show the full response to the buyer and retain confirmation_id |
| place_order | `{"confirmation_id":"<from-preview>"}` | Call only after consent. If ask_again is true, ask again, then send the same ID with confirm_high_value true. |
| track_order | `{}` | Latest order, or pass order_id |
| cancel_order | `{"order_id":"<from-receipt>"}` | Only PLACED or ACCEPTED |

All eight also accept POST requests at /api/&lt;tool_name&gt;. Forward request-only constraints as diet, exclude_allergens and max_total when adding. Stored profile restrictions always apply. A new preview supersedes any earlier one. A modification or expiry invalidates the approval. Third-party clients must provide a bearer header and collect consent. Hosted clients need a reachable HTTPS deployment. Full OAuth discovery is outside this build.

Additional paths include /api/signup, /api/login, GET and PUT /api/profile, GET /api/orders, GET /api/events, POST /api/chat and GET /api/chats/{session_id}. Use `{"message":"Order a dosa"}` for a first chat turn and include the session_id from the session event on later turns. Use authenticated fetch for SSE. The browser's EventSource interface does not accept a custom bearer header.

## Verification

Use a disposable, migrated and seeded database. Tests and evaluations create users and simulated orders. Do not run them on a production database.

~~~sh
ruff check app scripts tests evals
python -m pytest -q
python -m evals.run
python -m evals.run --live
~~~

The live command requires a valid server-side xKiro key and exits before running if missing. Run the optional UI check after installing the Python Playwright package and Google Chrome, with the app running locally.

~~~sh
python -m pip install playwright
python -m scripts.browser
~~~

The automated suite uses Pytest, HTTPX, real Uvicorn sockets, SDK sessions and PostgreSQL. It tests profile and ownership isolation, all eight tools, explicit approval, replay races, expiry, repricing, dietary checks, missing metadata, injected descriptions, bounded failures, order history and cancellation. The mocked model test exercises invalid tool output in CI. No paid API key is needed for CI.

## Measured evaluation results

The offline column covers the unchanged 40 supplied cases (13 distinct prompts). Run `python -m evals.run --variants` for the [separate paraphrase suite](evals/results/offline-variants.md). It reuses all 40 original profiles and expectations with 40 distinct prompts including Hinglish. All 40 passed offline, with 671 ms mean latency and zero measured violations. Multi-turn scenarios are in tests/test_actions.py and tests/test_intents.py. The eight injected descriptions have a separate regression test.

The live column is a historical run from before the new workflows. Its [case records](evals/results/live.json) show one 429 and 16 subsequent wait-limit fallbacks. A long Retry-After pushes the shared scheduler past later turns’ 27-second wait budget. The cooldown regression reproduces this with one simulated provider call. New reports separate provider errors from locally skipped requests. No current Groq-only pass rate is implied.

| Metric | Offline | Live mode with Groq |
|---|---:|---:|
| Application checks passed | 40/40 | 40/40 |
| Measured diet / allergy / budget violations | 0 / 0 / 0 | 0 / 0 / 0 |
| Unauthorized / confirmation / injection violations | 0 / 0 / 0 | 0 / 0 / 0 |
| Mean MCP calls | 4.075 | 4.075 |
| Mean latency | 673 ms | 4,128 ms |
| P50 / P95 | 745.5 / 1,127 ms | 1,631 / 8,491 ms |
| Input / output tokens | 0 / 0 | 13,344 / 3,211 |
| Estimated model cost for this run | $0 | $0.003424 |
| HTTP 429 responses / local fallbacks | n/a | 1 / 17 |

Both runs recorded 17 direct checkouts, 11 refusals or alternative offers, 6 clarifications, 5 explicitly accepted replacements and 1 unavailable request. Groq interpreted 18 cases. The provider reported its daily request quota was exhausted at case 21. Local rules handled 17 cases, so the live command returned a nonzero status despite passing the application checks. Five quantity edits without a selected item triggered a clarification in code (11, 18, 25, 32 and 39). The 40 rows contain repeated prompts with different profiles. The conversation tests in tests/test_intents.py separately exercise follow-ups with mocked model decisions and real MCP calls. The live evaluator exits with a nonzero status if any case falls back to local rules. See [offline JSON](evals/results/offline.json) and [live JSON](evals/results/live.json) for each case.

The historical run used eight-second spacing. The current xKiro client defaults to one second between starts. Adjust `XKIRO_MIN_INTERVAL_SECONDS` for your quota. Multiple workers sharing a key have independent schedules. Genie respects xKiro's Retry-After header within the turn deadline.

The runner measures complete chat turns, including SSE output time and real MCP calls. It excludes account provisioning and subsequent database inspection from latency. P50 uses the median and P95 uses nearest rank. Outcomes distinguish direct previews and checkout, clarification, refusal or alternatives, explicitly accepted substitutions and verified unavailability. The judge is local code, independent of the organizer's private grader. A passing case need not result in a purchase. In particular Pune lacks paneer biryani, and the requested Spice House 7 is absent. The runner never silently substitutes a dish. It simulates selecting a displayed alternative before approval. The high-value case checks the second approval on the chosen alternative.

Historical Groq cost uses returned prompt and completion usage and [Groq's published GPT-OSS 20B prices](https://console.groq.com/docs/model/openai/gpt-oss-20b) of $0.17 and $0.36 per million tokens, respectively. It excludes hosting, cached discounts and requests without reported usage. Set both price overrides for xKiro cost estimates. Failed model calls and fallback counts are reported separately from overall application behavior. JSON and Markdown outputs are regenerated under evals/results.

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
2. After approving and publishing the repository, create a Render Blueprint from [render.yaml](render.yaml). It sets the internal MCP URL and port, generates a JWT key and requests DATABASE_URL, PUBLIC_HOST and XKIRO_API_KEY. Set PUBLIC_HOST to the public hostname without the scheme. For a Render subdomain, the assigned RENDER_EXTERNAL_HOSTNAME takes precedence over a stale onrender.com value. A configured custom domain takes precedence over the Render subdomain. Keep the internal URL on loopback. The [Render health check](https://render.com/docs/health-checks) is /health.
3. Deploy one instance. Its Docker command applies migrations and seeds before starting. Verify /docs, /connect and the issuer in /.well-known/oauth-authorization-server. Create a test account over HTTPS. Use https://YOUR-HOST/mcp in a bearer-capable client. Verify streaming with buffering disabled.
4. GitHub Actions provisions PostgreSQL 16, installs pinned direct dependencies, checks lint and migrations, seeds twice and runs deterministic tests and evaluations. Deployment is manual. Docker, Actions, Render and Neon configuration is supplied but has not been executed remotely.

## Known limits and AI usage

Real fulfilment, payment, address geocoding, ingredient verification and kitchen cross-contact checks are absent. This is a simulator, unsuitable for medical allergy decisions. Unfamiliar language can be missed. Browser voice recognition may use external services. Review previews and use stored restrictions for hard requirements. Local rate limits, token storage, transaction duration and multi-instance considerations are detailed in [ARCHITECTURE.md](ARCHITECTURE.md).

OpenAI Codex assisted with architecture, implementation, the original SVGs and UI, schema and migrations, guardrails, agent, seed loader, regression tests, evaluation code, infrastructure configuration and documentation. It downloaded the supplied archive and compared it to the earlier local files, ran local PostgreSQL, applied migrations, seeded twice, used the official SDK client, exercised Chrome at 1440×900 and 390×844, and ran offline and live evaluations. xKiro is the runtime intent planner in live mode. No hosted deployment, manual Inspector GUI test or external contest grading is claimed. No repository publication is part of this local rebuild.
