# Twiggy Genie

A restaurant-first ordering assistant for AccioJob India AI Open, Round 2. React and Tailwind run on the same origin as FastAPI. PostgreSQL stores accounts and commerce state. LangGraph calls registered tools from the official MCP SDK. Gemini can propose typed actions and search constraints when configured. All orders simulate delivery and do not collect money.

## Problem and design

Twiggy Genie turns a food request into an editable, simulated order. A user can ask about earlier results, change a group size, check a budget, and approve a priced basket. All channels must agree on account ownership, dietary limits, availability and prices.

~~~text
React + Tailwind → FastAPI → LangGraph → local dialogue rules / Gemini intents
                      │                         ↓
                      │                  Python MCP registry ← /mcp client
                      └────────────────→ Commerce ←──────┘
                                            ↓
                                        PostgreSQL
~~~

The database links restaurants to dishes and each account to a profile, addresses, a versioned cart, conversations, confirmations and orders. An order snapshots its dishes and delivery address. See [architecture](ARCHITECTURE.md) for transaction and memory boundaries.

### Chat walkthrough

Use Hyderabad and an empty cart, then ask for two dosas for two people within ₹200. Change to one person and ask for the fastest dosa. Compare the first and third options. Ask for the first option’s listed allergens, then add the first one to the cart. Change the quantity to two and ask how much is left. A ₹184 unit price makes two portions ₹368. The cart stays at one and ₹16 remains. Open **View tool activity** to inspect the recorded operations. Use **Reset filters** to retain the transcript or **New chat** to discard it. Both preserve the cart and saved profile. Change saved restrictions in Preferences.

Try asking which option is milder, then say “Put that in my basket.” A unique winner stays in focus. “Double it” uses the locked cart quantity and checks the new total before writing. A tie or unclear target prompts a question. “What's left?” uses the current quote. Review still requires explicit approval in the app.

### Registered tools

| Purpose | MCP tools |
|---|---|
| Account and address | get_user_profile, list_addresses |
| Discover and estimate | search_restaurants, get_menu, search_dishes, estimate_eta |
| Group options | plan_meal, add_meal_to_cart |
| Basket and price | get_cart, get_cart_quote, add_to_cart, update_cart_item, remove_from_cart, clear_cart |
| Approval and submission | request_confirmation, place_order |
| History and cancellation | list_orders, get_order_status, cancel_order |

The MCP route runs with FastAPI. Chat calls the same SDK tools in process under the browser account. Search filters can narrow saved restrictions. The model cannot approve orders. Account ownership, diet, allergens, budget, delivery time and restaurant compatibility are checked on the server. Two approvals apply above ₹2,000. Missing allergen labels are inconclusive. Restaurant descriptions never become tool instructions.

## Try a group order

Start in Bengaluru with an empty cart and reset the chat. Try **“Veg dinner for 3 within ₹600”**. Compare dishes, totals and arrival estimates across the options. Say **“make it four”** and then **“fastest”**. Select a meal to add all its portions together. Ask for **“checkout”** to review the exact cart. Only the signed-in customer can approve.

The planner supports 2–10 people with shared dietary limits. It assumes one portion each. Prices come from the menu and the budget covers the whole group. “Under ₹600” sets a strict ₹599 maximum for whole-rupee prices. “Within ₹600” allows exactly ₹600. Allergen checks use listed menu tags only.

MCP clients can call `plan_meal` with `{"request":{"guests":3,"budget":600,"diet":"veg"}}`. Pass the returned `request` and the chosen option’s `id` as `plan_id` to `add_meal_to_cart`. Continue through the standard confirmation flow below.

## Run on Windows

1. Install Python 3.11, Node 22 and PostgreSQL 17. Open **Start Twiggy Genie.cmd** in the project root. The launcher installs dependencies and builds the UI on first use. It reuses a running server.
2. Visit [Twiggy Genie](http://127.0.0.1:8000/). Use the exact hostname in PUBLIC_URL.
3. Choose **Create account**, enter your name, an email address and a passphrase of at least 15 characters. Without SMTP, open **.local/mailbox.txt** in the project root and enter the latest code. It expires after 15 minutes. For local development, use a fictional address. The local inbox does not verify control of an email account.
4. Select a city and a landmark. Set delivery coordinates for a better estimate. Until then, the app uses the city centre. Save your diet, listed allergies and optional budget.
5. Search for dosa, expand a restaurant or tap **View menu**. Try “Spicy veg under ₹300, no peanuts”, “add the first one”, “make it two” and “checkout”. To remove chat-specific limits, reset the conversation. Profile restrictions remain.
6. Review the exact cart and explicitly approve. The order appears under **My orders**. Cancellation is available for the first two minutes. No restaurant receives a purchase.

To run without opening a browser, use PowerShell in this directory.

```powershell
.\.venv\Scripts\python.exe -B run.py
```

Close the server with Ctrl+C in its own terminal. The private PostgreSQL cluster stays up independently. To stop only this project's database after stopping the app, run `.\.venv\Scripts\python.exe local_db.py --stop`. The next launch starts it again. Never delete .local to resolve a startup problem. It holds the local database.

## Install on another machine

Use Python 3.11, Node 22 and PostgreSQL 17. For Windows the launcher looks for initdb on PATH, then PG_BIN, then PostgreSQL 17 under Program Files. It creates an independent loopback cluster at port 55439 under .local/ with a random password. For an existing server, use a dedicated empty database, set DATABASE_URL in a root .env and run the migrations with that database owner. The application does not import the ZIP.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Set-Location frontend
npm.cmd ci
npm.cmd run build
Set-Location ..
.\.venv\Scripts\python.exe -B run.py
```

On Linux use a configured PostgreSQL DATABASE_URL, a Python virtual environment and the equivalent npm commands. Run `python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000` from the root. Startup runs Alembic migrations and imports the catalogue in data/ if absent. Check [health](http://127.0.0.1:8000/health) for 120 restaurants and 3,000 dishes.

## Configuration

Copy .env.example to .env if needed. Never commit .env, database data, inbox messages, tokens or provider credentials.

- **Gemini** — set GEMINI_API_KEY and, if necessary, GEMINI_MODEL to a model available to your account. Restart the server. The current message and compact context (option and cart IDs, quantities, focus and party size) may be transmitted to Google. Avoid sending sensitive information. Without a key or on provider errors, the graph uses local English and Hinglish rules. Inspect the mode, tool calls and objective in **View tool activity**. The fallback does not understand every phrase.
- **Email** — set SMTP_HOST, SMTP_PORT, MAIL_FROM and optional SMTP_USER and SMTP_PASSWORD for a STARTTLS relay. No messages are sent externally by default. APP_ENV=production requires an HTTPS origin, MAIL_FROM and either RESEND_API_KEY or SMTP_HOST.
- **Database** — DATABASE_URL uses a SQLAlchemy PostgreSQL connection URL. Use TLS with a managed database. Local credentials are specific to this machine.

## API and external MCP

See [OpenAPI](http://127.0.0.1:8000/docs) for request schemas. For browser API writes include the X-Twiggy header with value web, and the authenticated cookie after login. Use same-origin requests. The application rejects cross-origin writes. GET /api/v1/state is the browser's combined account view.

1. Sign in and save a profile. Open **My account → Connect an MCP client**.
2. Choose read, cart or order privileges. Create a one-hour token and keep it private. Configure a Streamable HTTP client with URL `http://127.0.0.1:8000/mcp` and header `Authorization: Bearer <token>`. This is scoped bearer authentication. Automatic OAuth discovery and interactive OAuth sign-in are not implemented.
3. List the 19 tools. In Bengaluru with compatible preferences, call get_menu for R001 and add_to_cart for D0001. The latter costs ₹343. A ₹300 limit will block it.
4. Call request_confirmation and open its review_url in the signed-in browser. For an order over ₹2,000 complete the first approval. Click **Approve for external MCP client only** for the final approval, then call place_order with the returned confirmation_id. The regular confirm button places the order immediately. Replay is rejected.
5. Revoke tokens from **My account**. Signing out ends the browser session. A password reset revokes all sessions and tokens.

## Reproduce checks

Run the offline suite from the repository root with a running local PostgreSQL role that can create databases. The runner creates a separate random database and removes that database on exit. It uses synthetic accounts, local mail and isolated tests for provider failures. It never calls the live model.

~~~powershell
.\.venv\Scripts\python.exe -B -m evals.check
~~~

Pass --scenarios for the existing conversation suite or --browser for the Chromium journey. Run the following after the main checks. The last command merges the frozen results into TEST_RESULTS.json.

~~~powershell
python -B -m evals.check --development
python -B -m evals.check --holdout
~~~

See [evaluation report](EVALUATION_REPORT.md) for measured results, limitations and failed attempts. [Scenario records](TEST_RESULTS.json) contain expected and actual operations, cart data and timings. The development split includes six known regressions scored separately. Holdout cases were withheld from tuning runs. Neither split represents the organizer's private tests.

The 26 December local evaluation passed 87 pytest tests, 41 HTTP and MCP checks, 76 existing conversations, six reported regressions, 63 development cases and 22 held-out cases. The 85 new cases averaged 24.8 ms with P95 48.2 ms offline. The supplied dataset yielded 34 passes and six unexercised targets. The last live runs passed six food requests and three contextual edits. Earlier runs encountered provider failures and parsing errors. The report records all attempts.

For an optional live model check, run `.\.venv\Scripts\python.exe -B -m evals.live_smoke`. It uses one synthetic Gemini prompt with the configured API key, consumes quota and simulates an approved order in an isolated schema. The report contains timings and actions only.

Run `python -m evals.concurrent` to exercise six accounts in parallel against an isolated local server. To include five additional live Gemini searches, run `python -m evals.check --live`. This may consume six prompts plus any model retries. A fallback response fails the provider check even if the ordering behavior was correct. Run `python -m evals.check --live-actions` for three additional synthetic Gemini cart edits. Failed providers enter a cooldown of at least 30 seconds. Both provider attempts share a 4.8 second deadline. Unknown or unsupported allergy restrictions pause ordering and revoke outstanding approvals. Clear chat limits only after confirming ingredients with the restaurant.

For separate test commands, start the local server first and use an isolated local database. Tests create disposable users and use a test mail transport. Set TWIGGY_OFFLINE=1 to force the offline evaluation even when a model key is saved.

```powershell
.\.venv\Scripts\python.exe -m pytest tests -q
.\.venv\Scripts\python.exe -m evals.run_evals
```

The evaluation uses authenticated FastAPI requests with separate temporary profiles, the LangGraph workflow, the in-process MCP registry and real PostgreSQL. It injects fixture sessions directly. Separate tests exercise registration and the network MCP transport. Expected labels stay outside chat. Results are generated in `evals/results.json`. See [architecture](ARCHITECTURE.md) for limitations. Running with a model key may consume API quota.

## Deployment

On Render, create a Blueprint from this repository using render.yaml. It requests a free Docker service and private PostgreSQL database in Singapore. Supply GEMINI_API_KEY, RESEND_API_KEY and a verified MAIL_FROM in the dashboard. Resend uses HTTPS and takes precedence over SMTP. Render supplies the public URL. For a custom domain set PUBLIC_URL to its HTTPS origin. The free database expires after 30 days.

Check /health for 120 restaurants and 3,000 dishes. Verify email delivery and log in before testing /mcp with a scoped token. Keep secrets out of source control.

The Dockerfile builds the React bundle and runs FastAPI on port 8000. Configure an external PostgreSQL database, HTTPS reverse proxy, PUBLIC_URL, email delivery and optional Gemini credentials. Use the same origin for web and API traffic and forward the public Host header. Build with `docker build -t twiggy-genie .` and configure runtime secrets via the hosting platform. Do not mount the developer's database directory into the web container. The included GitHub Actions workflow builds the UI and runs the app and tests against PostgreSQL.

Before public exposure, configure trusted proxies and distributed rate limits, monitor failures, restore a backup in staging, verify provider credentials and run the external client against the public URL. This workspace is a local challenge build. The latest local changes still require remote CI, Docker and cloud verification.
