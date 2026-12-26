# Twiggy Genie evaluation · 26 December 2026

## What ran

These are local measurements on Windows with PostgreSQL. Every new run used a fresh randomly named test database, isolated schemas, synthetic users and a local HTTP server. The browser never sent external email. The six opt-in Gemini calls used synthetic food requests. The submitted challenge data stayed unchanged.

| Suite | Measured outcome | Interpretation |
| --- | --- | --- |
| Pytest | 82 passed, 0 failed, 2 warnings | Unit, integration, isolation, concurrency, authorization, regression and mocked dependency tests |
| HTTP and MCP probes | 41/41 checks | Includes 19 independently invoked SDK tools, discovery with input and output schemas, and 15 independently written ordering tasks |
| Original intents | 40 attempted, 34 passed, 6 unexercised | 17 simulated purchases after approval. Other valid outcomes include clarification and refusal |
| New deterministic conversations | 73/73 | No external model |
| Dependency fault injection | 3/3 | Timeouts and rate limits with real cart, tools and persisted state |
| Live Gemini | 6/6 | gemini-3.1-flash-lite, 1050–2629 ms, median 1423 ms. One separately approved simulated checkout |
| Chromium | Passed | Desktop and mobile viewport. Includes registration, login, preferences, menus, comparisons, party correction, cart edits, rejection, budget, activity, review, order, cancellation, reload, password reset, MCP token lifecycle and timeout fallback |

These suites overlap. Adding them together would overstate coverage. Six unavailable fixture targets (5, 6, 15, 20, 29, 34) remain unverified. See ARCHITECTURE.md for the data gaps. The organizer's hidden tests and exact mandatory eight-tool list were unavailable.

## Conversation metrics

[TEST_RESULTS.json](TEST_RESULTS.json) records expected and actual operations, constraints, responses, state summaries, per-turn elapsed milliseconds and failure details. Each row uses a separate authenticated owner. The main task score requires the scenario assertions plus final recognized intent and exact ordered tool sequence. Intent means the resolved application action, including local rules. It does not independently measure Gemini classification. Only the last operation is scored for intent and tool accuracy. Browser approval and replay are REST operations.

| Measure | Result |
| --- | --- |
| Overall task success | 76/76 (100%) |
| Final intent | 76/76 (100%) |
| Final tool sequence or operation | 76/76 (100%) |
| Multi-turn task success | 56/56 (100%) |
| Budget cases | 6/6 (100%) |
| Allergy cases | 5/5 (100%) |
| Dietary cases | 3/3 (100%) |
| Cart cases | 17/17 (100%) |
| Fallback cases | 3/3 (100%) |
| Checkout cases | 4/4 (100%) |
| Availability and injection cases | 2/2 (100%) |
| Mean and nearest-rank P95 | 32.1 ms and 57.5 ms over 166 timed operations |

Category rates are whole-task pass rates on tagged cases. Reported timings include local HTTP and database access, exclude fixture provisioning and include the replay and account-switch steps. They do not measure cloud latency. Browser samples were 194 ms for mobile chat and 279 ms for the group planner. Typing dosa generated 0 search requests.

## Failure analysis

The initial run of the new suite passed 71/76 cases. Remaining-budget phrasing was routed to search, two intent labels were wrong, and an alternative lost its prior filters. A fifth failure was a fixture error. Both test dishes belonged to R034. The corrected cross-restaurant test uses D0827 and D0076. This comparison is a debugging history, not a controlled before-and-after benchmark of the original application.

The initial network rerun also caught optional cart fields serialized as null under an integer schema. Separate response contracts now describe each operation. All 19 tools were checked again through the SDK. The live model run preceded that final schema correction.

The seven manual regressions are covered by C01–C08. In Hyderabad the eligible ₹184 dosa fits a ₹200 cap for one person. Two portions cost ₹368, so the rejected edit leaves ₹16 available. Comparison and allergen responses use actual IDs from the displayed list. Missing allergen labels cannot prove safety. Model-driven filters never authorize a purchase.

## Reproduction

Run from the project root after installing the documented dependencies, building the frontend and installing Chromium. The local PostgreSQL role needs database creation rights. The runner drops only its own generated database.

~~~powershell
.\.venv\Scripts\python.exe -B -m evals.check
.\.venv\Scripts\python.exe -B -m evals.check --live
~~~

The second command uses live Gemini quota. Generated auxiliary reports under evals/ are local. The scenario snapshot is TEST_RESULTS.json. A fresh run replaces it with new timings.

## Rubric cross-check

| Area | Available evidence | Outstanding |
| --- | --- | --- |
| Auth and data model | Per-account isolation, verified login, password reset, scoped credentials, cart locks and replay tests | Delivery to arbitrary email accounts requires verified sender setup |
| Commerce | Filters, per-restaurant results, ETA, closures, order status and cancellation covered | Simulated delivery only |
| MCP | Discovery, input/output contracts, real HTTP SDK calls, read/cart/order permissions and approval flow | Check exact required names against the full assignment and run against public HTTPS |
| Agent | Seven browser regressions, follow-ups, selection, fallback and live Gemini | Open-ended language remains probabilistic |
| Guardrails | Test cases for diet, allergies, unverified restrictions, injection, stale approvals and cumulative cost | Hidden tests unavailable |
| Evals | Reproducible scenario, supplied-intent, Chromium and live commands | Six supplied targets cannot be exercised |
| Engineering | Tracked source, local PostgreSQL, Dockerfile, Render blueprint, lint checks and docs | Latest local changes have no remote CI or public deployment evidence |
| Bonus candidate | Group meal comparison and dedicated tool activity panel run locally | Organizer determines eligibility and scoring |

## Changed areas

- backend/agent.py, dialogue.py and language.py handle dialogue, references and activity. commerce.py, tools.py, contracts.py and main.py implement pricing, schemas, session boundaries and filter reset.
- frontend/ui.jsx, account.jsx, style.css and audit.cjs implement the updated chat, cards, activity panel and browser coverage.
- evals/check.py, browser.py, scenarios.py, probe.py and audit.py provide the runner, separate test database and black-box checks. The regression tests are in tests/test_app.py.
- The README, architecture notes, .env.example, CI workflow, evaluation report and machine-readable results document reproduction and assumptions.

## Assessment boundaries

The app has one bounded conversation per account, a limited local language grammar and menu-label-based exclusions. Chat retry IDs are scoped to retained messages. External clients should reconcile cart state before retrying mutations. Browser testing used Chromium viewport emulation. Public hosting, outbound mail to arbitrary users, actual device coverage, the organizer's hidden evaluator and an independent production security review remain unverified. No payment or real delivery occurs.
