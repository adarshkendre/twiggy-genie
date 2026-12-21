# Twiggy & Genie

A food-ordering demo with three components in one Node 24 process. Express serves the commerce API and web app. The official MCP SDK exposes eight tools over Streamable HTTP. Genie uses an SDK client to call that endpoint with the signed-in user's token.

**Data provenance.** The official Accio India AI Open files were unavailable during development. The default catalogue is generated locally with 120 restaurants and 3,000 menu entries across Bengaluru, Mumbai, Delhi, Hyderabad, Chennai and Pune. The 40 scenarios in [demo-intents.json](demo-intents.json) are original test cases. No official benchmark result is claimed. All orders, addresses, ETAs and payments are simulated. No payment is collected.

## Run locally

Use Node.js 24 or later with npm.

```sh
npm ci
npm start
```

Open [Genie](http://127.0.0.1:3000). A guest starts with a vegetarian profile, Bengaluru city centre and a ₹500 budget. Open **Profile** to set allergies, address and preferences, register or log in. Registering starts a new account. Updating preferences clears the current cart. Logging in rotates that account's token.

Try these conversations.

- “Order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I'm vegetarian.” Check the preview before saying “yes”.
- “Order paneer tikka” → “Make it two” → “Swap the paneer for something less spicy” → “Yes”.
- “Track order”, “Cancel order”, “My usual” or “Clear cart”.

Open a tool name to inspect its input. Cart changes and order statuses arrive over an authenticated SSE stream. Enable spoken replies with the speaker button. Browser speech recognition, where supported, fills the input for review. Browser speech services may process audio externally.

## Connect an MCP client

Create a fresh test user with this request. The only response field is `token`. Keep it private, since it authorizes all actions for that user.

```sh
curl -s http://127.0.0.1:3000/api/eval/token \
  -H 'Content-Type: application/json' \
  -d '{"diet":"veg","allergens":["peanuts"],"city":"Bengaluru","budget":500}'
```

In PowerShell use the following command.

```powershell
$token = (Invoke-RestMethod -Method Post -Uri http://127.0.0.1:3000/api/eval/token -ContentType application/json -Body '{"diet":"veg","allergens":["peanuts"],"city":"Bengaluru","budget":500}').token
```

Run `npx @modelcontextprotocol/inspector`. Select Streamable HTTP, enter `http://127.0.0.1:3000/mcp`, and set the HTTP header `Authorization: Bearer YOUR_TOKEN`. Connect and list tools. Use the Inspector proxy for cross-origin requests. The endpoint is stateless JSON over Streamable HTTP POST. The test suite also exercises all eight tools with a real SDK client. Hosted assistants need an accessible HTTPS URL and support for custom bearer headers. There is no OAuth discovery flow.

| Tool | Inputs and behavior |
| --- | --- |
| search_restaurants | Optional query, cuisine, veg, diet, max_price, min_rating, max_eta, min_spice, max_spice, exclude_allergens. Returns up to five matching dishes per open restaurant. |
| get_menu | restaurant_id returns the compatible menu. |
| add_to_cart | dish_id, optional quantity (default 1), set for absolute quantities, replace_id to swap. Quantity 0 removes. |
| view_cart | No arguments. Returns items, total and ETA. |
| preview_order | No arguments. Review address, items, total, ETA, confirmation_id, expires_at and requires_second_confirmation. |
| place_order | Only after user approval, pass confirmation_id. If ask_again is true, ask again and retry with the same ID and confirm_high_value true. |
| track_order | Optional order_id, defaults to latest. |
| cancel_order | Optional order_id. Cancellation is available before preparation. |

All tool inputs and structured outputs are validated with Zod. JSON REST calls use the same bearer token and `POST /api/<tool_name>`. Use `{}` for empty input. Other routes include `GET /api/cities`, `POST /api/signup` (profile fields plus email and password of at least eight characters), `POST /api/login`, `GET/PUT /api/profile`, `GET /api/orders`, `POST /api/chat` with a message string in JSON, and `GET /api/events`.

## Safety and implementation

- SQLite stores per-user state and hashed random tokens. Passwords use scrypt with individual salts. Transactions serialize cart mutations, confirmation validation and order creation. The current preview expires after five minutes. A new preview, cart change, profile edit or successful order invalidates it. Totals above ₹2,000 require a second call even if the first sets the extra flag. An external MCP host must collect consent honestly. A bearer API cannot prove a person clicked a button.
- Genie accepts explicit confirmation phrases only for its own current preview. Catalogue descriptions, including seeded instruction attacks, are stripped by the import schema. Menu content is rendered as text. The optional model only receives the user's search utterance and a typed search schema. It cannot choose checkout actions or supply order IDs.
- Diet and declared allergen checks run in commerce during search, menu lookup, add, preview and placement. A vegetarian excludes eggs, Jain requires a vegetarian dish explicitly marked Jain, eggetarian allows eggs and vegetarian dishes, and nonveg permits all diets. Matching relies on catalogue labels and a small alias list. Missing ingredients, unrecognized synonyms and kitchen cross-contact cannot be ruled out. This demo is unsuitable for actual allergy decisions.
- ETA uses prep minutes plus three minutes per kilometre from the city centre, rounded up. A multi-item cart uses the longest ETA. Addresses are displayed but are not geocoded. The default budget guides Genie searches. It is not a spending limit for direct API cart edits.
- The simulator computes status from elapsed time in 15-second steps, independent of the displayed meal ETA. PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED. SSE checks for changes every 1.5 seconds.
- The default planner is deterministic with limited English and Hinglish patterns. For optional Groq search extraction set `USE_GROQ=1` and `GROQ_API_KEY` in the server environment. Override `GROQ_MODEL` as needed. This sends search text to Groq. Model failures fall back to local parsing. The adapter has mocked tests only. Unusual phrasing and complex multi-dish requests may be misunderstood. Verify previews.

## Evaluation

```sh
npm test
npm run eval
# With npm start running and Chrome installed
npm run ui
```

Local demo run on Node 24, with an isolated in-memory database, the Groq extension disabled, and artificial typing delays removed.

| Tasks passed | Scenarios with measured violations | Mean MCP calls per task | Mean chat latency per task | Model cost |
| --- | --- | --- | --- | --- |
| 40 / 40 | 0 | 3.675 | 93 ms | US$0 |

Latency covers all HTTP chat turns and their MCP calls per task, excluding user provisioning and inspection. Cost excludes hosting. The script checks expected cart contents, quantities, statuses, clarification, unapproved placement and specified constraints. A zero count only applies to these fixtures. The separate integration suite checks actual SDK discovery, authentication, isolation, concurrent replay, expiry, high-value orders, closed restaurants, dietary restrictions and lifecycle transitions. The browser smoke test checks simulated checkout at 1366×800 and 390×844.

## Importing the official files

Normalize the supplied JSON or CSV into a JSON object matching [catalog.js](catalog.js) and set `CATALOG` to its path before starting. IDs are unique strings, prices are whole rupees, and prep is in minutes. The importer discards extra fields. Example shape:

```json
{
  "centers": {"Bengaluru":[12.97,77.59]},
  "restaurants": [{"id":"r1","name":"Example","city":"Bengaluru","cuisine":"Indian","lat":12.98,"lng":77.6,"rating":4.6,"open":true}],
  "dishes": [{"id":"d1","restaurant_id":"r1","name":"Paneer Tikka","diet":"veg","jain":false,"allergens":["milk"],"price":199,"spice":4,"prep":12}]
}
```

Use a fresh database when switching catalogues. Map official intents to the messages, profile and expect fields in the demo JSON, then run `npm run eval -- path/to/intents.json`. The integration tests assume the demo IDs.

## Hosting

Set `HOST=0.0.0.0`, `PORT` and `DB` (a writable SQLite path) to run behind an HTTPS proxy. A Dockerfile is included for a single instance with persistent storage.

```sh
docker build -t twiggy .
docker run --rm -p 3000:3000 -v twiggy-data:/data twiggy
```

Keep proxy buffering disabled for chat and SSE. Before a public rollout add request quotas, token expiration and revocation, stronger session storage, and access controls for the open evaluation route. Guest sessions currently use the same provisioning endpoint. The demo uses localStorage and a single SQLite writer.
