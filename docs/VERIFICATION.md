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
