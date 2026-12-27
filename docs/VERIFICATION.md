# Phase 2 verification

December 26, 2026, Eastern time. Artifact filenames use UTC. The app is installed on the paired iPhone 12. The local service is running at `http://192.168.1.171:8787`. The [GitHub repository](https://github.com/henry-md/medium-that-isnt-slop) is private.

## Application checks

| Check | Result |
| --- | --- |
| `cd backend && uv run pytest -q` | 7 passed in 2.29 s on the final run. The suite used `mtis_test`, a local HTTP fixture and Uvicorn on an ephemeral port. It exercised the real ONNX model, all 15 SDK tools, both import paths, unauthenticated rejection, pairing and expiry, permissions, ranking, backfill, highlights and webhook validation with four delivery attempts. |
| `npm test` and `make test` | All 3 Node tests and all 7 backend tests passed. The JS tests cover Unicode offsets, repeated quotes and the virtual window across 10,000 rows. |
| `uv run ruff check` and `uv run ruff format --check app scripts tests` | Passed. The three migrations also ran twice without duplicate changes. Local Postgres is 16.0 with pgvector 0.5.0. |
| `uv run python -m scripts.seed` | 39 real pages from `seed_urls.txt`. Initial target 39. The shortest seed has 1,108 words. All 39 have a title, HTML, plain text, 384-dimensional embedding and one to three tags. The BGE model loaded again with `HF_HUB_OFFLINE=1`. A live query about DNS resolvers returned the three Julia Evans networking articles. |
| `uv run python -m scripts.mcp_smoke` | Passed on port 8787 with the real model. Supplied one essay and scraped another by URL. Tagged the new article, created a Writing tag, attached it to 1 article and queued 17 reviews. REST returned the pushed article first (ID 41). Final library has 41 embedded and tagged articles, 19 tags and 1 user. The 41 provisional assignments await agent review. |
| `uv run python -m scripts.webhook_listener` | A second Uvicorn process on 8789 sent the listener on 8790 a raise from 39 to 42 with 41 articles. The listener printed `verified bearer and HMAC` (original signing scheme, later replaced; see the webhook update below). The recorded result was HTTP 204. Both temporary processes stopped. The phone then raised 42 to 43 on port 8787. That instance recorded `skipped` with a null status code. |
| `install-on-phone medium-that-isnt-slop` | Exit 0 on the iPhone 12 over USB. Verified the Debug signature with `codesign --verify --deep --strict`. The phone reached the LAN address without a visible permission prompt. |
| `test-on-phone medium-that-isnt-slop` | Passed in 14 s after the selection fix. Appium confirmed the foreground bundle and visible "Not Slop" StaticText. I inspected `test-artifacts/phone-20261227T042630007Z.png`. |
| `test-ios-app medium-that-isnt-slop` | Passed in 12 s on the headless iPhone 17 simulator. XCTest reported 1 pass and 0 failures. The static wordmark was hittable on the pairing screen. The result is `test-artifacts/20261227T042642268Z/Smoke.xcresult` and the inspected attachment is `test-artifacts/20261227T042642268Z/attachments/E92A0599-A750-47F8-B959-C1E5BF4826B0.png`. |
| Build consistency | Compared every file in `src/` byte for byte with `www/`, the native public directory and the simulator and device app bundles. All matched. |
| `uv run python -m scripts.benchmark` | Loaded 10,000 synthetic articles into `mtis_test`. The 100 keyset pages returned every ID once. Median database page time was 0.16 ms and p95 was 0.38 ms. The separate simulator WebView reached the last row, peaked at 18 rendered rows and measured 60.0 fps over 240 animation frames. This measures programmatic scroll in the simulator. The real phone used the live library. |

## iPhone evidence

I checked `phone --json status` before input. USB, Appium, WebDriverAgent and the XCUITest session were available. I checked the foreground bundle and inspected the screenshots on disk. All files below are relative to `test-artifacts/phase2/` on the Mac. Git ignores screenshots, derived data and local logs.

| Screenshot files | Observation |
| --- | --- |
| `01-first-article.png`, `02-swipe-right.png` | Aeon's consciousness essay rendered with hero art and text. `phone swipe right 310` advanced to a different article about string theory in Quanta. |
| `03-scroll.png`, `04-liked.png` | `phone swipe up 340` moved into the body and the server recorded 5% scroll. Tapping Like filled the thumb. |
| `05-highlight.png`, `06-relaunch.png` | Tapped Highlight mode and a sentence. The yellow mark, Like and reading position survived termination and launch. REST returned reaction 1 and a quote matching article 4 at offsets 292 through 406 inclusive. Both context strings had 48 characters. |
| `07-profile.png`, `08-preferences.png` | Profile showed one like and one highlight. I saved "I like long reads about mathematics, computing and history." GET `/api/me` returned the same text. |
| `09-admin.png`, `10-target-skipped.png` | Admin showed 41 articles, target 42 and a successful previous delivery. The stepper and Raise target changed it to 43. The toast and the database confirmed the skipped webhook. |
| `11-recent.png`, `12-five-recent.png`, `13-view-all-control.png`, `14-all-history.png` | Opened articles with Next and expanded the latest five to seven. Two old publisher thumbnail URLs failed on the first run. |
| `15-thumbnails.png`, `16-reopened.png`, `17-back.png` | Updated the obsolete Quanta image host and added a fallback icon. The thumbnails loaded. Reopening a story showed the full image. A left swipe returned to the previous story. I also removed a stray date from a scraped byline and checked the stored author. |
| `18-body.png`, `19-selection.png`, `20-selection-clear.png` | A one-point swipe over 1,100 ms selected a word. The native Copy menu obscured the first version of the action. After moving the button and reinstalling, both controls were visible. |
| `21-word-mark.png`, `22-offer-remove.png`, `23-remove-and-dislike.png` | The floating control highlighted "diameter" at offsets 327 to 335 (exclusive end). Tapping the mark offered Remove. REST confirmed its deletion and Dislike returned −1. The action bar offered Skip to next. I toggled Dislike off and checked for a null reaction. |
| `24-current-five.png`, `25-all-history.png` | Retested View all with working thumbnails. The API and UI agreed on descending order at capture time, IDs 5, 7, 8, 1, 24, 4 and 11. |
| `26-reader-final.png` | Reopened the liked Quanta article from the expanded list. Reopening it moved it to the front of history. |
| `library-10000.png` | Headless simulator benchmark with the last six list entries visible. |

After restarting the service, I rechecked the live MCP tools and REST state. The preference, one like, one highlight, seven distinct viewed articles, target 43 and skipped delivery persisted. Two more articles would meet the target. No external webhook was sent.

## Local operation and scope

The login-session job `com.henrydeutsch.mtis.dev` launches `/usr/bin/nohup` and `backend/scripts/dev.sh`. The log is `backend/.logs/dev.log`. The initial shell-only job exited when the shell closed. The launchd job stayed reachable through loopback and LAN health checks. To restart this session's job use `launchctl kickstart -k gui/$(id -u)/com.henrydeutsch.mtis.dev`. After logout, `make dev` starts the same service in the foreground.

I updated the parent Mobile Apps README and SKILL and both phone-control guides. No shared executable changed. The offline pipeline checks passed, including 18 Node tests, shell checks, scaffolding and simulated release cases. I excluded the single malformed-name check that invokes the forbidden shipping command from the in-memory test run. The original pipeline file is unchanged.

The Railway JSON passed the published schema. A separate `uv sync --frozen --no-dev --no-build --python-platform x86_64-unknown-linux-gnu` environment installed 75 packages from wheels, including FastEmbed 0.10.0 and ONNX Runtime 1.32.0. I did not build or run a Docker container, sign in to Railway, provision infrastructure, accept Apple agreements or run TestFlight. The [deployment steps](DEPLOY.md) remain for an authorized release.

## Webhook update and live routine test (December 26–27, 2026, Eastern time)

- Signing changed to `X-MTIS-Signature: t=<unix seconds>,v1=<hex HMAC-SHA256(secret, "<t>.<raw body>")>` with no Authorization header on webhook requests. `uv run pytest -q`: 7 passed. Local listener printed `verified HMAC signature` for a 43 → 49 raise.
- Railway: GROKBOT_WEBHOOK_URL set to the Grok Bot routine webhook, redeployed (deployment 044e1cc2, SUCCESS), /healthz 200.
- 11:56 PM: PUT /api/admin/target 41 → 46 (count 41). Delivery ccbc4047-6186-4cb2-8cfa-80df3db1a7fb returned HTTP 200 on the first attempt.
- By the first poll at about 11:57 PM the routine had added 6 articles through MCP (count 47 ≥ target 46): The Mystery at the Heart of Physics That Only Math Can Solve; The Year Mathematics Changed Forever; Who Can Name the Bigger Number?; The Core of Fermat’s Last Theorem Just Got Superpowered; AI Comes for Quantum Field Theory, Partially Solving Yang-Mills Millennium Problem; How to Fold a Julia Fractal.
- iPhone screenshots in test-artifacts/railway/: 05-webhook-launch.png, 06-webhook-next.png, 07-webhook-admin.png (Total articles 47, Target 46, Last webhook Sent, newest article at top), 08-webhook-new-article.png (new acko.net article renders in the reader).

## Queue check and cleanups (December 27, 2026, Eastern time)

- Queue: the routine called set_user_liked_tags (mathematics 1.0 first) and pushed 20 picks for user 1. After relaunch the first swipe showed a stale persisted fallback pick ("Similar to things you liked"), then Grok picks. Root cause: the reader persisted its prefetched next article across relaunch, including fallback picks, so a newer queue was skipped for one swipe. Fix in src/reader.js: keep only consumed Grok picks on relaunch and refresh a fallback prefetch on foreground. After the fix, relaunch plus three swipes showed four Grok picks in a row (test-artifacts/railway/10-fix-launch.png, 11-fix-swipe1..3.png).
- Quanta credit lines: scraper fix plus `rescrape_articles(source_domain="quantamagazine.org")` on Railway: 11 articles changed and re-embedded. No credit line in the first blocks of any Quanta article.
- Deleted smoke-test articles 40 (How to Think for Yourself) and 41 (Writing, Briefly). There was no unsuffixed Writing tag, so `merge_tags` renamed writing-e8bd2f to `writing`. One Writing tag remains.
- Counts: before 47 articles, target 46, 19 tags (incl. writing-e8bd2f), queue 19 remaining. After 45 articles, 19 tags (one `writing`), queue 15 remaining. Target lowered to 45 to match (a lower target sends no webhook). Admin on the phone: 12-fix-admin.png.
- `uv run pytest -q`: 9 passed (new test_credit_lines, test_merge_tag). `npm test`: 3 passed. Local mcp_smoke passed with 18 tools. /healthz 200 after deployment 676134c8.

## December 27 reader and chat batch

### Build, UI and backend

- `make test` passed with 21 Node tests and 31 backend tests. The fake clock exercised 29 seconds with scroll, 30 seconds exactly, 31 seconds without scroll, 31 seconds with scroll, and paused time. Backend tests verified isolation, soft removal and count, one-character and typo-tolerant fuzzy search, semantic search, Read and Recent scopes, comments, callback signing, token scope and expiry, idempotent replies, stage timeouts and retry.
- `npm run build` passed. `node tests/reader-batch-ux.mjs` passed in headless WebKit using a loopback mock service. It exercised left swipe and the incoming-from-right animation, right swipe and history, the collapsed add panel, the mode toggle, both removal buttons, both search modes, all five chat stages, preview links and the visible acknowledgement.
- The headless `test-ios-app medium-that-isnt-slop` smoke test passed, with one XCTest and its WebView PNG. The follow-up run also passed in 21 seconds. Its result is `test-artifacts/20261227T200740872Z/Smoke.xcresult`. This test checks native startup and the WebView wordmark. The feature interactions were tested in WebKit.
- The headless web build connected to production with the fake device token, displayed 20 active articles and rendered all six real author-eval cards. The link targets matched the reply data. The screenshot is `/tmp/mtis-production-cards.png`.
- The scraper passed fixtures for a free Medium page, a locked Medium page, a regular publisher, blocked-page RSS fallback and a preview trim with surviving highlight offsets. The production candidate scanner found 0 Medium or Medium-style article URLs and trimmed 0 rows. Test fixtures verified the backfill update with a locked article.

### Production deployment and eval setup

The initial feature release `06754d9` deployed in Railway as `6639716f-eabc-4c9a-b322-eaede1060660`. The linked production `/healthz` returned `{"ok":true}`. The follow-up adds QA evidence and validation fixes. No phone, TestFlight release or production MCP smoke run was involved.

From `backend/`, I ran:

    uv run python -m scripts.eval_user seed
    uv run python -m scripts.reader_evals --output /tmp/mtis-real-evals.json
    uv run python -m scripts.chat_latency --count 5 --parallel --output /tmp/mtis-latency.json
    uv run python -m scripts.chat_latency --count 2 --parallel --text 'Call the MCP get_status tool now, even if you remember an earlier result. Reply with the exact article_count and mention that you checked it. This is a read-only request.' --output /tmp/mtis-latency-confirm.json

The new non-admin Eval Test User had ID 2. The seed linked 25 articles and saved comments on five likes (3, 13, 15, 18, 27) and two dislikes (42, 45). All three evals used device-authenticated REST, the signed production webhook, a scoped MCP bearer and real callbacks. Each delivery returned HTTP 200 on the first attempt. The routine performed the requested writes for A and B and attached cards for C. The fallback harness was unnecessary.

### Eval A

> scrape 10 more articles, this time more like A toy DNS resolver

Turn `a1aadfe2-8c85-47e0-86ec-6f43b009e5ec` went through received, awake and working before reply. The server recorded 2 working events.

- Before (25) `3, 13, 15, 18, 20, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36, 37, 38, 39, 42, 43, 44, 45, 46, 47`
- After (35) `3, 13, 15, 18, 20, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36, 37, 38, 39, 42, 43, 44, 45, 46, 47, 48, 49, 50, 51, 52, 53, 54, 55, 56, 57`

The routine added all ten articles. Each was tagged as programming or networking. The median cosine similarity to the BGE query for “A toy DNS resolver” was 0.535 (range 0.494 to 0.584). The table lists the underlying titles and tags.


| ID | Added title | Tags | Similarity to DNS title |
| --- | --- | --- | ---: |
| 48 | A data model for Git (and other docs updates) | programming, writing | 0.535 |
| 49 | "Rules" that terminal programs follow | programming | 0.524 |
| 50 | Why pipes sometimes get "stuck": buffering | networking, programming, writing | 0.554 |
| 51 | Using `make` to compile C programs (for non-C-programmers) | programming | 0.494 |
| 52 | Examples for the tcpdump and dig man pages | networking, programming, writing | 0.577 |
| 53 | Learning a few things about running SQLite | business, programming, writing | 0.500 |
| 54 | What's involved in getting a "modern" terminal setup? | design, programming, writing | 0.541 |
| 55 | Standards for ANSI escape codes | mathematics, networking, programming | 0.584 |
| 56 | How to add a directory to your PATH | programming, writing | 0.516 |
| 57 | Some terminal frustrations | programming, psychology, writing | 0.535 |

### Eval B

> delete all articles except the ones I've liked so far, and re-scrape until you reach 20 articles, which should mostly be CS, like the articles I've liked

Turn `f029a07a-3d82-435b-aa62-b596a2d1624a` went through received, awake and working before reply. The server recorded 3 working events.

- Before (35) `3, 13, 15, 18, 20, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36, 37, 38, 39, 42, 43, 44, 45, 46, 47, 48, 49, 50, 51, 52, 53, 54, 55, 56, 57`
- After (20) `3, 13, 15, 18, 27, 58, 59, 60, 61, 62, 63, 64, 65, 66, 67, 68, 69, 70, 71, 72`
- Soft-removed (30) `20, 26, 28, 29, 30, 31, 32, 33, 34, 35, 36, 37, 38, 39, 42, 43, 44, 45, 46, 47, 48, 49, 50, 51, 52, 53, 54, 55, 56, 57`
- Kept the five likes. The routine added 15 articles after removing the other 30. All 20 active articles had at least one CS-related tag. No tombstone returned to the active collection.
- A second DELETE of eval article 48 returned `already_removed` and left the count at 20. Single import, bulk import and recommendation append each returned `removed_by_user` for the same story.

| ID | Added title | Tags | Similarity to DNS title |
| --- | --- | --- | ---: |
| 58 | How to receive a million packets per second | networking | 0.594 |
| 59 | Implementing a toy version of TLS 1.3 | networking | 0.705 |
| 60 | Branch prediction | ai, computer-science, programming | 0.553 |
| 61 | Memory Allocation | computer-science, programming | 0.519 |
| 62 | What even is a container: namespaces and cgroups | business, networking, programming | 0.548 |
| 63 | The HTTP crash course nobody asked for | networking, programming | 0.635 |
| 64 | Regular Expression Matching Can Be Simple And Fast (but is slow in Java, Perl, PHP, Python, Ruby, ...) | computer-science, networking, programming | 0.612 |
| 65 | How statically linked programs run on Linux | networking, programming | 0.532 |
| 66 | Hashing | computer-science, mathematics, programming | 0.561 |
| 67 | The Absolute Minimum Every Software Developer Absolutely, Positively Must Know About Unicode and Character Sets (No Excuses!) | programming | 0.600 |
| 68 | Brendan Gregg's Blog | computer-science, programming, technology | 0.479 |
| 69 | tcpdump is amazing | networking | 0.578 |
| 70 | Load Balancing | networking, programming | 0.585 |
| 71 | Files are hard | networking, programming, writing | 0.578 |
| 72 | The story of one latency spike | networking | 0.643 |

### Eval C

> Do you think I'd like other work from Julia Evans?

Turn `956c048e-024f-48fc-a5e0-b51aa4c1da95` went through received, awake and working before reply. The server recorded 2 working events.

- Before (20) `3, 13, 15, 18, 27, 58, 59, 60, 61, 62, 63, 64, 65, 66, 67, 68, 69, 70, 71, 72`
- After (20) `3, 13, 15, 18, 27, 58, 59, 60, 61, 62, 63, 64, 65, 66, 67, 68, 69, 70, 71, 72`

The routine attached six Julia Evans cards. The exact ID set and count were unchanged. Headless WebKit rendered the same six live links.

- [How to use dig](https://jvns.ca/blog/2021/12/04/how-to-use-dig)
- [Dns doesn t propagate](https://jvns.ca/blog/2021/12/06/dns-doesn-t-propagate)
- [How to find a domain s authoritative nameserver](https://jvns.ca/blog/2022/01/11/how-to-find-a-domain-s-authoritative-nameserver)
- [Confusing git terminology](https://jvns.ca/blog/2023/11/01/confusing-git-terminology)
- [Getting started with ftrace](https://jvns.ca/blog/2017/03/19/getting-started-with-ftrace)
- [You can be a kernel hacker](https://jvns.ca/blog/2014/09/18/you-can-be-a-kernel-hacker)

### Latency

Times are in seconds. “First MCP” means the first tool call, excluding session initialization and listing tools. “Client-visible” measures from client POST to the polling client observing the reply. The client sends a separate visible acknowledgement to the server.

| Eval turn | Received | Awake | First MCP | Awake to reply | Sent to reply | Client-visible |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A | 1.194 | 13.075 | 19.810 | 35.564 | 48.639 | 49.745 |
| B | 1.107 | 12.372 | 31.988 | 63.390 | 75.762 | 77.072 |
| C | 1.067 | 11.556 | 16.940 | 46.096 | 57.652 | 58.401 |

The following read-only latency probes ran separately from the feature evals.

| Message ID | Received | Awake | First MCP | Awake to reply | Sent to reply | Client-visible |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `17105041-5c09-4a4c-a6a2-d739ac52c63f` | 1.054 | 11.984 | 18.824 | 9.805 | 21.789 | 23.088 |
| `db2e9076-a9f7-4416-886d-359b5977f248` | 1.121 | 12.963 | 14.517 | 5.518 | 18.481 | 19.680 |
| `f08cc9b3-35b1-4c03-9f2c-b82634992a0d` | 1.123 | 14.571 | 15.613 | 4.532 | 19.104 | 19.672 |
| `ea9ae0e5-be9c-426c-93cb-cc2b2ad2215b` | 1.069 | 11.220 | 12.354 | 7.210 | 18.431 | 19.598 |
| `0ba546da-9a69-4c00-99f3-d3e90f0b0429` | 1.111 | 13.374 | — | 7.710 | 21.084 | 21.978 |
| `bda07c5e-5592-4f30-a5b7-3986ad454564` | 1.037 | — | — | — | 25.110 | 26.403 |
| `c3dbcba6-b38a-4ba8-b106-299c4786cbc2` | 1.014 | 17.735 | 19.086 | 5.588 | 23.323 | 24.486 |

| Interval | Samples | Median | Max |
| --- | ---: | ---: | ---: |
| Sent to received | 7 | 1.069 | 1.123 |
| Sent to awake | 6 | 13.169 | 17.735 |
| Sent to first MCP tool call | 5 | 15.613 | 19.086 |
| Awake to reply | 6 | 6.399 | 9.805 |
| Sent to reply | 7 | 21.084 | 25.110 |
| Sent to client-visible reply | 7 | 21.978 | 26.403 |

Two read-only replies lacked an MCP tool call, and one of those also lacked `awake` and `working` callbacks. Both still posted a valid reply. The routine should always POST `{"chat_id":"<chat_id>","message_id":"<message_id>","stage":"awake"}` to `status_url` as its first action, then send `stage:"working"` with `text` before tool work. When asked for a count, it should call `get_status` for that turn even if chat history contains a count. Use the webhook's per-message bearer on all callbacks and MCP requests.

The main measured delay was between webhook acceptance and the routine's first callback. Starting the routine sooner after acceptance and moving registration and tool discovery after the first callback would improve perceived latency. The roughly 850 ms active polling window is a smaller part of the elapsed time.

## Reader chat follow-ups

Railway deployed `9111f28` as `3b61236b-5703-4e30-9303-c80d589e070d`. Production `/healthz` returned `{"ok":true}`.

- `make test` passed 21 Node tests and 36 backend tests. The targeted regressions exercised a Postgres-loaded pgvector value through the authenticated author tool, publisher metadata persisted on an external card without a library insert, a stalled publisher, raw urllib JSON callbacks, validation messages with redacted input, and both sequential and concurrent duplicate replies.
- From the repository root, `npm ci && npx playwright install webkit`, `node tests/reader-batch-ux.mjs`, and `npm run build` passed. The headless WebKit test checked the exact publisher title, author, site and excerpt on a card whose URL has a different slug.
- A read-only check before the change returned 45 active articles and zero removals for user 1.

### Follow-up production evals

I reused Eval Test User (ID 2) without reseeding. From `backend/` I ran:

    uv run python -m scripts.reader_evals --cases c --output /tmp/mtis-followups-author.json
    uv run python -m scripts.chat_latency --text 'Read-only check. Call the scoped MCP get_status tool for this turn and report the exact article_count. Leave my library unchanged.' --output /tmp/mtis-followups-probe.json

Both turns used the production webhook and scoped MCP. Each webhook returned HTTP 200 on its first attempt. Railway logged successful `discover_author_articles` and `display_articles_in_chat` calls for author message `b5099170-5b99-47f9-b3eb-24cd55118138`. It replied to “Do you think I'd like other work from Julia Evans?” with four external cards:

- Server-sent events: a simple way to stream events from a server
- Hosting my static sites with nginx
- Monitoring tiny web services
- Reasons I still love the fish shell

The cards had publisher titles, author, site and excerpts. The four pages supplied no preview image. No library article IDs were assigned to these cards. The before and after collections had the same 20 IDs, `[3, 13, 15, 18, 27, 58, 59, 60, 61, 62, 63, 64, 65, 66, 67, 68, 69, 70, 71, 72]`. Headless WebKit checked the exact four rendered titles and links on that turn. The local screenshot is `/tmp/mtis-followups-author-cards.png`.

The read-only probe `58abc087-cb2a-4344-87d1-45e62bdb1d56` returned the correct count of 20.

| Turn | Sent to received | Sent to awake | Sent to first MCP | Awake to reply | Sent to reply | Sent to client-visible reply |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Author | 1.001 s | 15.121 s | 16.468 s | 18.535 s | 33.656 s | 34.088 s |
| Read-only | 1.119 s | 18.409 s | 19.584 s | 4.507 s | 22.916 s | 23.827 s |

After both turns, the read-only master MCP checks `get_status(user_id=1)` and `get_user_signals(user_id=1, limit=1)` confirmed 45 active articles and an empty removal list for user 1. No writes were made to that account.
