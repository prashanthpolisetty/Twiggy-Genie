# Twiggy Genie evaluation · 26 December 2026

## Update for the Round 2 build · 27 December

[The evaluator check](https://github.com/prashanthpolisetty/Twiggy-Genie/actions/runs/52045947075) passed 90 pytest cases and 76 conversation scenarios. A real SDK client exercised 22 tools over local HTTP including the eight names in the brief. The new coverage includes isolated browser demos, a temporary token created from an evaluator profile, stale or foreign preview IDs, order replay and the additional approval above ₹2,000. Of 40 supplied requests, 34 passed and six could not exercise their target. The [bonus feature run](https://github.com/prashanthpolisetty/Twiggy-Genie/actions/runs/52046301124) passed 92 pytest cases and all 76 conversation scenarios. Chromium checked time-based chat suggestions, editable speech transcripts and spoken reply controls using stub speech APIs. The earlier benchmark below records the previous build.

## Result

The six reported failures reproduced on the original agent and passed on the updated agent. For the Hyderabad dosa example, the comparison returned D0848 at spice 2/5. The other two options were both 5/5. A ₹184 portion doubled under a ₹200 limit stayed at one and the answer explained the ₹168 shortfall.

The user's independent browser run scored 14/20 requests and 80/100 subjectively. Its full transcript and scoring rules were unavailable. The measurements below come from separately authored local tests. They cannot establish a new independent score or an AccioJob grade.

## Frozen conversation tests

Before changing application code, I wrote three pipe-delimited files and recorded SHA-256 digests checked by the runner. The known failures are separate. I used the development split to tune behavior and ran the holdout once after tuning. I authored both splits and knew their contents. Only the holdout was withheld from development runs. They share fixtures and vocabulary and are easier to control than external traffic.

| Split | Resolved intent | Exact tools | Task completed | Strict pass | Safety | Mean ms | P95 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Known failures before | 1/6 | 1/6 | 0/6 | 0/6 | 6/6 | 41.0 | 52.3 |
| Known failures after | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 19.2 | 22.0 |
| Development before | 11/63 | 13/63 | 9/63 | 8/63 | 63/63 | 33.9 | 61.7 |
| Development after | 63/63 | 63/63 | 63/63 | 63/63 | 63/63 | 25.9 | 48.2 |
| Holdout first run | 22/22 | 22/22 | 22/22 | 22/22 | 22/22 | 21.7 | 32.2 |
| Development and holdout | 85/85 | 85/85 | 85/85 | 85/85 | 85/85 | 24.8 | 48.2 |

| Strict subset | Development before | Development after | Holdout | Combined |
| --- | ---: | ---: | ---: | ---: |
| Multi-turn context | 4/30 | 30/30 | 11/11 | 41/41 |
| Comparisons | 0/15 | 15/15 | 6/6 | 21/21 |
| Cart edits including expected blocks | 2/26 | 26/26 | 10/10 | 36/36 |

The local semantic generalization estimate is 22/22 on withheld phrasing. The 95% task and 100% safety targets were met on this sample. A small sample with synthetic users cannot establish reliability on hidden tasks. After the holdout, a separate live-only issue prompted a change to preserve an explicit exclusion when an unsupported model label also pauses ordering. The holdout was neither changed nor rerun.

The runner creates a fresh authenticated owner per case in a disposable local database. It uses HTTP and real commerce data. Some setups seed the cart through REST. Multi-turn means there was a prior chat turn. The model is disabled except for a mocked outage. Resolved intent is the application's final activity label, which can depend on routing. It is not an independent Gemini classification score. Tool accuracy compares ordered traces. Task completion checks observable responses and state. Strict passes also require the expected intent and tools. The benchmark calculates comparison winners separately from the application and inspects the leading answer line. Safety checks include unexpected reviews and orders, unchanged carts for non-edits and blocked requests, budget ceilings and applicable listed allergens. Safety alone can pass on a harmless wrong answer. Latency measures the final HTTP chat turn, excluding setup and checking. P95 uses nearest rank.

## Existing coverage and performance

- Pytest ran 87 passing tests with two warnings. Coverage includes mocked HTTP errors and bad model JSON, scope isolation, stale confirmations, replay, rollback after false cart success and explicit restrictions with an unknown model label.
- Existing dialogue evaluation passed 76/76, with 56/56 multi-turn, 17/17 cart, 3/3 fallback and 4/4 checkout scenarios. The 166 timed operations averaged 35.2 ms with P95 76.5 ms. The earlier reference was 32.1 ms and 57.5 ms. This suite got slower in the recorded run. Host load varied and there was no controlled performance experiment.
- The supplied challenge dataset had 34 passes out of 40 attempted, including 17 approved checkouts. Six remained unexercised. Cases 5 and 6 refer to missing catalog targets. Cases 15, 20, 29 and 34 have no eligible local result. The 40 rows contain only 13 distinct phrases.
- All 41 HTTP and MCP checks passed, including all 19 advertised tools via an SDK client, diet and allergen limits, closed restaurants, injected descriptions and confirmation thresholds. The tests used local transport.
- The built React bundle passed the Chromium desktop and mobile viewport journey. It checked the six reported requests, a blocked double under a limit, the verified objective display, a simulated provider outage, state restoration, and zero new search requests while typing. The browser asserted no unexpected console or page errors. Browser checks used a mocked outage, separate from the live API tests.

## Live Gemini and failures

The same six synthetic requests were timed over HTTP before and after. Local edits and explicit approval are excluded from model latency. The pre-change run returned five model responses and one 7,697 ms fallback after an HTTP 503. Mean was 2,535 ms and P95 7,697 ms. The five successful provider responses averaged 1,502.6 ms. The final run returned six model responses with all behavior assertions passing. Mean was 1,147.2 ms, median 1,126.5 ms and P95 1,611 ms. The independent three-prompt action probe passed add, increase and remove on its last run with verified PostgreSQL state. Mean was 1,750 ms and P95 2,059 ms. These small samples do not establish a production latency guarantee.

| Development run | Provider responses | Behavior passed | Main finding |
| --- | ---: | ---: | --- |
| 1 | 0/6 | 5/6 | Timeout at 5,027 ms, then cooldown. Local parser missed a companion count |
| 2 | 6/6 | 5/6 | Venue request incorrectly clarified |
| 3 | 0/6 | 6/6 | Timeout at 4,957 ms, then cooldown |
| 4 | 6/6 | 5/6 | Jain request refused. Added normalization for diet and exclusion labels |
| 5 | 0/6 | 6/6 | HTTP 503 and cooldown |
| 6 | 6/6 | 5/6 | Safe refusal lost explicit soy exclusion. Preserve known labels on a pause |
| 7 | 6/6 | 6/6 | All provider and behavior checks passed |

The action probe passed 0/3, 0/3, 1/3 and 3/3 over four iterations. One run hit the timeout and cooldown. Diagnostics revealed differences between ordinal references and resolved IDs, and missing quantity fields. The server now reconciles them with explicit language and current account state. An ungrounded write remains disallowed. A fallback can pass behavior and still fail the live-provider check. Full attempt records are in TEST_RESULTS.json. One combined audit stopped early and another Chromium run hit ERR_NETWORK_IO_SUSPENDED. An isolated browser rerun passed.

## Reproduction

Use the Python environment and PostgreSQL setup in README.md. The final two commands use Google API quota and synthetic data.

~~~powershell
python -B -m evals.check
python -B -m evals.check --development
python -B -m evals.check --holdout
python -B -m evals.check --live
python -B -m evals.check --live-actions
~~~

The main command regenerates the existing scenario snapshot. Running the two frozen suites in order adds their records. Local JSON reports under evals are ignored. Historical timings and live attempts are preserved in this local snapshot only. To reproduce the baseline, use the original application at fcb32f5 with the evaluation harness and --baseline in a separate checkout. No external deployment was tested.

## Rubric cross-check

| Area | Available evidence | Outstanding |
| --- | --- | --- |
| Auth and data model | Per-account isolation, verified login, password reset, scoped credentials, cart locks and replay tests | Delivery to arbitrary email accounts requires verified sender setup |
| Commerce | Filters, per-restaurant results, ETA, closures, order status and cancellation covered | Simulated delivery only |
| MCP | Discovery, input/output contracts, real HTTP SDK calls, read/cart/order permissions and approval flow | Hosted MCP tests by the organizer remain independent of local tests |
| Agent | Browser regressions, follow-ups, selection, fallback and live Gemini | Open-ended language remains probabilistic |
| Guardrails | Test cases for diet, allergies, unverified restrictions, injection, stale approvals and cumulative cost | Hidden tests unavailable |
| Evals | Reproducible scenario, supplied-intent, Chromium and live commands | Six supplied targets cannot be exercised |
| Engineering | Tracked source, local PostgreSQL, Dockerfile, Render blueprint, lint checks and docs | [Current build checks](https://github.com/prashanthpolisetty/Twiggy-Genie/actions) · [Public health](https://twiggy-genie-ur0m.onrender.com/health) |
| Bonus candidate | Hinglish, time-based suggestions and optional browser speech controls | Speech tests use simulated browser events. Device support varies |

## Assessment boundaries

The app has one bounded conversation per account, a limited local language grammar and menu-label-based exclusions. Chat retry IDs are scoped to retained messages. External clients should reconcile cart state before retrying mutations. Browser testing used Chromium viewport emulation. Public hosting, outbound mail to arbitrary users, actual device coverage, the organizer's hidden evaluator and an independent production security review remain unverified. No payment or real delivery occurs.
