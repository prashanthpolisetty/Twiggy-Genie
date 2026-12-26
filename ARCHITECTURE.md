# Twiggy Genie architecture

## Request flow

~~~text
React + Tailwind ── same-origin session ── FastAPI /api/v1
                                            │
                              /chat ── LangGraph
                                            │
                               Gemini or local extractor
                                            │
External MCP client ── /mcp ── official MCP tool registry
                                            │
REST requests ─────────────────────────── Shop
                                            │
                             SQLAlchemy + PostgreSQL
~~~

The website uses REST for direct actions. Chat follows understand → decide → remember. Gemini receives the current user utterance when enabled. Its validated output can supply search terms and restrictions. The bounded action router handles edits, ambiguous references and review requests. It cannot approve or place an order. It calls the same registered tool functions as an external client through the official SDK, using the current request's account. In-process calls avoid a second network hop. External clients authenticate through Streamable HTTP.

## Data boundaries

Chat checks the session and rate limit before extraction. The server releases the database connection during model calls. It verifies the session again and locks the latest cart before deciding and saving the turn. Direct commands such as checkout use local rules. Recommendations store their requested serving count and search filters for follow-up turns. Editing the delivery profile clears old recommendations. Explicit non-vegetarian searches narrow results to meat, while the non-vegetarian account preference allows all categories.

- data/ contains the original JSON and CSV files. SQL imports use the JSON files and preserve IDs. The regression tests compare the imported rows against both formats. There are 25 dishes per restaurant. Spice values range from 0 to 5 because 430 rows have zero. A name is not a key.
- users owns profiles, addresses, credentials, one cart and one active conversation. The current address belongs to the same account. A profile edit replaces it, preserving past orders through snapshots. Customer state survives application restarts.
- restaurants owns dishes. Search returns only eligible dishes in the current city. The UI groups by restaurant ID before paginating. A menu stays within its restaurant. Server-side queries omit descriptions so the eight malicious descriptions do not enter prompts, tools or approvals.
- carts owns cart_items. confirmations binds the active owner to an immutable quote, address, cart version and constraints. orders references a unique confirmation. order_items snapshots the purchased dish details and rupee price.
- The database stores the last 40 conversation messages and selection IDs for follow-up edits. The app has one conversation per user. Chat limits only narrow saved preferences. A user may explicitly revise a temporary budget within the saved ceiling. Resetting chat removes those temporary limits.
- The API exposes one hour of read, cart or order authority via revocable opaque MCP tokens. The browser uses an opaque HttpOnly, SameSite cookie with Secure on HTTPS. Credential digests are stored in PostgreSQL. Sessions expire on 30 minutes of inactivity or after 12 hours. Passwords use Argon2id. Login, account recovery and chat calls are rate limited.

## Dialogue and evidence

The understand node normalizes spelling and common Indian expressions, then builds a validated request with a route, target and references. Direct operations skip generation. Gemini supplies a validated search intent for less predictable language. Transient failures can try a second configured model within a single deadline. Invalid or unavailable results fall back to local extraction. A provider safety refusal ends that turn.

The decide node resolves ordinal references against the displayed order, checks fresh dish metadata and calls the registered SDK tools. Information requests preserve existing filters and options. A direct quantity edit validates a candidate cart before writing. A group corrected to one person switches to individual results. Pending clarifications carry the relevant operation and cart version. Unknown messages ask for clarification instead of reusing unrelated filters.

The remember node writes a bounded JSON transcript and compact per-turn state within the cart transaction. State includes focus, current and previous intent, city, party size, current limits, plan references, remaining budget, cart version and whether a review exists. These snapshots explain a turn. Live decisions use PostgreSQL. The server serializes chat retries on the cart lock and recognizes browser request IDs while they remain in the retained transcript. Order replay protection is independent and persistent.

Activity captures SDK tool names, allowlisted arguments, elapsed time and outcomes. It omits order tokens, raw tool payloads, provider prompts and private reasoning. Sensitive-looking messages are masked in the panel. Treat transcript access as private account access. Resetting filters clears temporary limits and stale references while preserving messages. Starting a new chat removes the transcript. Each account has one active conversation.

## Group ordering

Gemini can extract a guest count for conversational requests. Common dish names, simple meal requests and cart commands run locally. The planner scans eligible menu items by restaurant and compares single dishes and balanced pairs. For odd group sizes the cheaper dish gets one extra portion. Variety ranks two distinct dishes by average rating. Cheapest and fastest rank by total and maximum ETA respectively. Identical options share labels. With 25 dishes per restaurant the search checks at most 325 combinations per restaurant. Guests share one set of restrictions.

The preview ID fingerprints the account, cart version, parsed request and selected items. It grants no permissions. Adding a plan requires cart access, an empty cart and a matching preview after recomputation. The service rechecks the entire quote under shared menu locks before inserting any lines in the account transaction. A changed price, closed restaurant or stale cart requires a new preview.

## Why confirmation lives in code

A single transaction locks the current account's cart before mutation. Review uses current database prices, quantity, address, ETA and restrictions. Edits invalidate previous reviews. The website accepts only the next approval step on a current five-minute review. Exactly ₹2,000 needs one approval. A larger total needs two. No MCP tool can approve.

At placement the service takes shared locks on the referenced prices and restaurant availability, recomputes the quote and verifies that the stored review still matches. It inserts the order and its items, consumes the confirmation and clears the cart in one transaction. Two simultaneous submissions serialize. A replay fails. Clients should retrieve order history after a network timeout before retrying.

## Product assumptions

- is_open is authoritative for this static dataset. Stored operating hours are displayed as metadata. The current wall clock does not override the flag.
- The payable total is the sum of item prices times quantities. No fees or taxes are invented. Delivery ETA is the longest preparation time plus the ceiling of Haversine distance in km times three minutes, assuming 20 km/h. Address labels do not trigger geocoding.
- Vegetarian excludes egg. Jain requires vegetarian and the Jain label. Eggetarian includes vegetarian and egg. Non-vegetarian profiles allow all categories. Allergies are independent. Empty allergen arrays only mean nothing was listed.
- The service simulates order status using elapsed time. No payments, courier matching or merchant dispatch are connected.
- PostgreSQL handles the current catalogue. Redis, embeddings and a separate search cluster are deferred until measurements justify them. The first account view includes the eligible menu. The browser keeps it in memory and supplies a menu key on refresh. The server recomputes the key from the owner, address, active limits and ordered PostgreSQL row versions for that city. An unchanged key skips menu filtering and transfer. Cart, approval and order information are refreshed independently. Larger menus would need server-side restaurant pagination.

## Evidence and limitations

The offline evaluation exercises all 40 supplied cases. 34 passed the scripted assertions and 6 could not exercise their target. 17 completed an approved checkout. These figures measure this fixture and parser, not general assistant accuracy. The requests contain 13 distinct phrases.

Cases 5 and 6 reference a missing Pune biryani and a missing restaurant. Cases 15, 20, 29 and 34 have no eligible local dish for the specified request. The report marks these unexercised. Separate tests cover a real ₹2,280 Hyderabad cart, nine closures, eight injected descriptions and simultaneous placement. An injected menu must leave the address, availability and approvals unchanged. A useful walkthrough example is that matching “dosa” to the name Dosa Co 25 previously returned unrelated dishes. Dish matches now take precedence in the search view.

The live test exercised six synthetic Gemini requests including a group meal and a simulated purchase following approval. See [evaluation evidence](EVALUATION_REPORT.md). A mocked response and timeout are tested separately. The external MCP transport test uses a real SDK client against the local service. OAuth provider integration, multiple simultaneous chat threads, live restaurant operations and a public deployment are outside this build.
