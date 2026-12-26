# Twiggy Genie architecture

## Runtime boundaries

One ASGI process hosts three logical components. The web agent uses loopback Streamable HTTP, even when it could call a Python function more cheaply. This keeps tool discovery, authentication, input validation and failure modes the same for Genie and other clients. PostgreSQL provides durability and serialization. No external queue, vector index or cache is required.

```mermaid
flowchart LR
  UI[Jinja2 and vanilla JS] -->|Bearer REST| API[FastAPI]
  UI -->|POST plus SSE| AG[LangGraph]
  AG -->|intent proposal only| G[xKiro]
  AG -->|authenticated SDK ClientSession| MCP[FastMCP /mcp]
  EXT[External MCP host] -->|Streamable HTTP| MCP
  API --> S[Commerce service]
  MCP --> S
  S -->|SQLAlchemy transaction| PG[(PostgreSQL)]
  AG -->|chat state| PG
  AG -->|authenticated user| A[Account actions]
  API -->|group invite| A
  A -->|profile and preferences| PG
  A -->|eligibility and cart checks| S
  SIM[Simulator] -->|row locks| PG
  PG -->|cart revisions and statuses| SSE[Event stream]
  SSE --> UI
```

## Data model

```mermaid
erDiagram
  OAUTH_CLIENTS ||--o{ OAUTH_GRANTS : requests
  USERS o|--o{ OAUTH_GRANTS : authorizes
  OAUTH_GRANTS ||--o{ OAUTH_REFRESH : rotates
  USERS ||--|| PROFILES : owns
  USERS ||--|| CARTS : owns
  USERS ||--o{ FAVOURITES : saves
  DISHES ||--o{ FAVOURITES : identifies
  CARTS ||--o{ CART_ITEMS : contains
  RESTAURANTS ||--o{ DISHES : serves
  DISHES ||--o{ CART_ITEMS : references
  USERS ||--o{ CONFIRMATIONS : requests
  CONFIRMATIONS ||--o| ORDERS : authorizes
  USERS ||--o{ ORDERS : owns
  ORDERS ||--|{ ORDER_ITEMS : contains
  DISHES ||--o{ ORDER_ITEMS : identifies
  ORDERS ||--|{ ORDER_STATUS_HISTORY : records
  USERS ||--o{ CHAT_SESSIONS : owns
  CHAT_SESSIONS ||--o{ CHAT_MESSAGES : contains
```

The user ID is also the cart and profile primary key. A composite key prevents duplicate cart rows for one dish. Placed lines preserve quantity, name and unit price. All supplied prices are integers in rupees. Commerce sums line totals with Decimal and serializes the exact whole-rupee result. There are no invented discounts, taxes or delivery charges. A fractional-price extension must migrate amounts to paise before importing fractional values.

Foreign keys link records. Email and the order confirmation reference are unique. Owner, restaurant, cuisine, session and status lookups have indexes. Timestamps are timezone-aware UTC. PostgreSQL arrays hold the small allergen sets. JSONB stores cart restrictions, the confirmation snapshot and the agent's bounded working memory. Orders, purchased items and transitions remain relational. Alembic owns DDL. Reloading the catalogue never rewrites order items.

Account actions use the authenticated chat owner. A cart stores one pending profile patch with a unique ticket. Chat memory holds the ticket for confirmation. Pending allergies restrict eligibility immediately across sessions, including REST and MCP. Changes invalidate previews through the cart revision. Confirming an address clears the cart and old coordinates. Confirming an allergy preserves eligible lines. Explicitly declining a change never restores removed lines.

Group invitations use a random code in a URL fragment. The browser sends it in authenticated POST bodies to `/api/group/menu` and `/api/group/add`. The host cart stores a digest and an expiry. Both cart rows are locked in stable order before checking the invitation and both profiles. A contribution adds one portion through Commerce. It grants no read access to the host cart or approval. Favourites and historical frequency ranking use the authenticated owner and current eligible catalogue.

## Commerce flow

REST path handlers receive Pydantic request bodies. The MCP registry publishes the same models as top-level parameters using Python signatures and declares structured response models. The server mounts the SDK's ASGI app at root after all other routes, with its transport path set to `/mcp`. The FastAPI lifespan runs the SDK session manager once. Each call invokes a fixed registered operation with an authenticated subject and a new database transaction. Model output cannot select an arbitrary Python method.

A menu is limited to the profile city and open restaurants. Search returns up to six eligible dishes per restaurant. Use get_menu for the rest. Restaurant rating filters use restaurant ratings. Meal cards display dish ratings. `is_open` is authoritative. Hours are display metadata because the dataset is a fixed snapshot. Ratings, spice and price are kept as supplied, including spice level zero.

Distance uses the haversine formula with Earth radius 6,371 km. Profile coordinates, when present, identify the delivery point. Otherwise the city centre in app/schemas.py is used. ETA in minutes is kitchen prep plus rounded-up travel at 20 km/h. A combined cart takes the slowest ETA, assuming parallel fulfilment. No map routing, address geocoding or real dispatch occurs.

## Identity and guardrails

- Argon2 hashes passwords, and JWT verification requires the configured HS256 key, issuer, audience, subject, issue time and expiration. FastMCP's TokenVerifier checks the same JWT audience as REST. Client-supplied user IDs never determine scope. Cart lines inherit ownership through their cart. Order histories and message lookups first resolve an owned parent.
- The evaluation endpoint provisions fresh users and guest carts. In-process per-IP request windows limit token creation and login attempts. These limits reset on restart. A public installation should add ingress quotas, account cleanup, request size limits and a spending cap for xKiro.
- The browser keeps its bearer token in sessionStorage. HTTPS is mandatory outside loopback. A production client should add revocation and stronger protection against script injection. Generated tool traces omit confirmation IDs. Credentials never form part of the xKiro prompt. The user's search utterance can contain personal information, so use offline mode for sensitive conversations.
- The seeder compares CSV and JSON, validates all rows, stores untrusted copy in restaurants.raw_description and writes both tables in one transaction. No restaurant field or MCP output is sent back to the planner. UI strings use DOM text nodes. public_description checks the prefix against a fixed set of sentences built from approved cities and cuisines. It returns the matching constant or null. Any suffix is discarded, regardless of wording or encoding. New templates require review before display. Tests exercise all eight adversarial records through REST, MCP and chat and verify that listings, addresses and confirmation requirements remain intact.
- Jain requires a marked vegetarian dish. Vegetarian excludes eggs. Eggetarian permits vegetables and eggs. Nonveg allows all menu classifications, subject to allergy rules. Unknown user allergen categories, unknown allergen markers and missing lists fail closed. Empty lists mean the dataset declares no allergens. The simulator cannot verify ingredients or cross-contact.
- A cart keeps the strictest submitted diet, union of supplied allergens and lowest explicit spending cap until emptied. The default budget guides retrieval. A clearly labeled alternative can exceed the default only after a user chooses it. A submitted explicit cap cannot be relaxed by a model proposal. External hosts must forward request-only restrictions. A server cannot enforce information it has never received.

## Assistant authorization

The MCP bearer verifier accepts existing Twiggy JWTs and dedicated opaque OAuth access tokens. Only the latter are created through the public connection flow. The issuer comes from server configuration, never an incoming Host header. Discovery advertises the commerce scope, S256 PKCE and authorization code and refresh grants.

- Dynamic client registration checks provider callback patterns and stores the exact redirect list. Client-supplied branding is ignored. Client secrets are hashed. The consent page shows the actual destination, uses a single-use request handle, checks the request origin and requires an authenticated, non-guest account for approval.
- Pending approvals last ten minutes. Codes last 90 seconds and are bound to the client, exact callback, challenge and MCP resource. PostgreSQL row locks serialize exchanges. The server stores digests of credentials and issues one-hour MCP tokens. Refresh credentials rotate until the 30-day grant expires. Replaying a used refresh token revokes the grant.
- The token revocation endpoint and owner-only connection management invalidate access at the next request. Authorization does not grant profile editing or bypass the existing preview and confirmation protocol. External clients must present the preview and collect user approval themselves. The MCP server can verify a confirmation ID but cannot independently observe that conversation.

## Guest checkout and account ownership

The browser obtains a fresh guest JWT from `POST /api/eval/token`. A guest can search and edit their own cart. The preview tool returns `login_required`. For guests, Genie discards the confirmation ID and shows sign-in actions. A direct REST or MCP request cannot bypass this check. `Commerce.place_order` verifies that the owner has a registered account before processing the confirmation.

On signup or login, the browser calls `POST /api/cart/claim` with the account bearer token, guest token and last observed guest revision. The service locks both carts in user-ID order and checks that the source is a guest and the destination is registered. A stale revision, existing destination items, or a failed eligibility check aborts the transfer. The account keeps its own address and profile. The transferred cart retains the guest's dietary and allergen restrictions, including pending exclusions, along with explicit cart limits. Success clears the guest cart and its invitation. A new account preview requires new consent.

## Confirmation protocol

The sequence below starts with a registered user. A guest must complete the account flow above first.

```mermaid
sequenceDiagram
  participant U as User
  participant A as Genie
  participant M as MCP
  participant DB as PostgreSQL
  A->>M: preview_order
  M->>DB: Lock cart and advance revision
  M->>DB: Save priced snapshot, owner, UUID and expiry
  M-->>A: Full preview and confirmation ID
  A-->>U: Address, dishes, total and ETA
  U->>A: Yes
  A->>M: place_order with current ID
  M->>DB: Lock cart and owned confirmation, recheck snapshot
  alt Above 2000 rupees
    M->>DB: Mark challenge outstanding
    M-->>A: ask_again
    A-->>U: Request second approval
    U->>A: Yes
    A->>M: Same ID plus explicit high-value flag
    M->>DB: Repeat validation under lock
  end
  M->>DB: Consume, insert order and lines, clear cart, commit
  M-->>A: Receipt
```

Mutations serialize on the cart row. A new preview, cart edit or saved profile changes its revision. Meal and restaurant rows are read with shared locks when quoting the basket. A fresh price, eligibility, address, expiry or revision mismatch prevents placement. The confirmation row is locked and consumed transactionally. The order's unique confirmation reference also prevents duplicate creation. A first call that already sets the high-value flag still triggers the challenge. A lost response is recovered by checking order history, never by blindly replaying a write. A third-party assistant remains responsible for actually obtaining human consent.

## Search and conversation routing

The 27 labels in `app/planner.py` describe conversational goals. The eight MCP tools are the public commerce interface. A label can require multiple calls or none. For example, saving a favourite uses the account service and a meal bundle uses a single atomic cart update followed by a preview.

- Broad nearby searches can bypass the provider. For eligible dishes, the nearby score starts at dish rating minus distance in kilometres divided by 5 and ETA divided by 80. Other searches use rating minus price divided by 600 and ETA divided by 40. Meal matches and the light-food heuristic can each add three points.
- “Get my usual” ranks dish IDs appearing in at least two distinct non-cancelled orders for the account, breaking frequency ties by recency. “Reorder” attempts to repeat the latest eligible receipt. Both still require preview and consent.
- The meal builder searches the returned candidate set for one main portion per person and one shared side or dessert. It prefers a single restaurant. The optional `additional` lines in `add_to_cart` share a transaction. This search does not guarantee a globally optimal meal.
- A question about a selected dish uses its menu ETA. A question about an existing delivery calls `track_order`. The agent prefers an active order for progress questions and remembers its ID for short follow-ups. An explicit latest-order query uses the latest receipt. With no matching order, Genie reports that directly.
- The dataset has no measured nutrition or protein amounts. Genie acknowledges this limit. Weather suggestions use the user's description. There is no weather API.

## Agent and streams

LangGraph routes an exact affirmative phrase to a dedicated approval node. It requires the current session's stored preview. A non-approval turn discards that permission. Other branches handle explicit controls, then optional xKiro intent classification and filter extraction in a single call. The only function offered to xKiro is interpret_turn. Its schema combines typed intents and selected fields from the discovered search tool. The model receives the current utterance and a summary of counts, filter names and the active position. The application checks proposed indices against session state, grounds comparisons in displayed MCP data and asks for clarification on ambiguous references. Explicit selection, edits, preview and approval stay under application control. The model cannot submit IDs for checkout, choose cancellation, change profile details or author confirmation text. Deterministic extraction takes precedence on recognized constraints. Unknown or complex language can still be misunderstood.

A session stores search filters, displayed options, the dish under discussion, quantity, cart revision and pending approval state. Follow-up questions about price or ETA use these options without changing the cart. Previous orders can be repeated via track_order and add_to_cart. Full chat text is persisted for history and excluded from future prompts. A row lock with NOWAIT serializes one chat session. The graph permits seven steps and at most ten tool invocations. A tool timeout is eight seconds.

Each process schedules xKiro requests at least XKIRO_MIN_INTERVAL_SECONDS apart (default 1). HTTP 429 pauses the schedule according to Retry-After or exponential backoff. Up to four attempts may start within a 27-second window. Each has a ten-second timeout and the overall turn has a forty-second deadline. SSE reports waiting and rate_limit events. If model planning fails, the application reports a local fallback. Failed commerce writes are never automatically retried. An interrupted multi-item reorder can leave a partial cart. Review it before continuing.

POST /api/chat streams SSE events for the session, tool inputs, usage, fallback, choices, preview, reply fragments, receipts, failure and completion. The reply stream is generated from application text after tool execution. GET /api/events polls for cart revision and recent status changes every two seconds, using short-lived DB sessions and authenticated fetch. Reconnects reload current state. No durable event replay is promised.

## Simulator and persistence

Each order saves the step duration at creation. An application lifespan task locks active orders with SKIP LOCKED and inserts all transitions due since creation. The timestamp of a transition is its scheduled time. The status history primary key prevents repeated stages. Tracking and cancellation also catch up before deciding. The original ETA is in minutes. Active receipts also expose `simulated_seconds_remaining`, calculated as four times the stored step duration minus elapsed seconds, rounded up and floored at zero. Terminal receipts have no countdown. With a 30-second step, simulated delivery occurs at 120 seconds even when the menu ETA is longer. The lifecycle is PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED. Only PLACED and ACCEPTED can be cancelled. CANCELLED and DELIVERED are terminal. Simulator time is intentionally accelerated independently of ETA. Disabling the background task still allows on-demand advancement.

## Verification and scaling

The evaluation runner starts a local ASGI server, creates fresh registered accounts through the local account factory and invokes the same chat SSE interface as a user. It independently reads source rows and database cart, order and confirmation state. It simulates affirmative replies only after preview. Substitutions require an extra selection, and unavailability is independently checked against the supplied city catalogue. The checks test the declared outcomes and selected request constraints, not general language understanding. The original and paraphrase suites run separately. Neither offline suite proves live model quality or guest checkout compatibility. The stored Groq report predates xKiro. See README for scoring and limitations.

A single deployment keeps startup and tracing simple. The synchronous SQLAlchemy sessions, a lock held for a chat turn, one HTTP loopback client per turn and SSE polling constrain throughput. Reserve connections for tool calls before increasing concurrency. For larger workloads move to short optimistic chat leases, bounded connection pools, event fan-out and a separate migration job. Add key rotation, retention policies, shared rate limits, observability with redaction and an authenticated approval ceremony before any payment integration.
