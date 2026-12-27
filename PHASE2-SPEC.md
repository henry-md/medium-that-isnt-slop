# medium-that-isnt-slop — build spec (Phase 2)

You are Codex on Henry Deutsch's Mac. Work autonomously until every deliverable below is done and verified. Do not ask questions; make reasonable decisions and record them in docs/DECISIONS.md.

Project folder (already scaffolded with \`new-ios-app medium-that-isnt-slop --local-only\`, bundle id com.henrydeutsch.mediumthatisntslop):
  ~/Developer/Mobile Apps/medium-that-isnt-slop
Read first: ~/Developer/Mobile Apps/README.md, SKILL.md, PHASE1-VERIFICATION.md, phone-control/README.md and phone-control/SKILL.md. Use those commands (install-on-phone, test-ios-app, test-on-phone, phone ...).

## HARD RULES
- Never open Xcode's GUI or Simulator window, never take focus on the Mac, no Chrome remote debugging.
- Never print secrets (shared secret, ASC key, passcode). Read the shared secret from ~/.config/medium-that-isnt-slop/shared-secret (chmod 600) by path only; never echo/cat it into logs.
- Do not delete Henry's files outside this project. Do not contact anyone. Do not accept any Apple agreement. Do not run ship-ios-app (TestFlight is blocked; skip it).
- Do not touch other databases on the local Postgres; create your own databases \`mtis\` and \`mtis_test\`.
- No third-party API keys anywhere (no OpenAI etc). No Docker (not installed).
- Railway: the CLI is NOT logged in. Do not try to log in or create accounts. Just prepare deploy files (see Deploy).

## Repo layout (one git repo at the project folder root)
- Capacitor app at the root as scaffolded (src/, www/, ios/, package.json). Keep the template build flow (npm build copies src -> www; tooling runs cap sync). You may add a bundler only if you keep \`npm run build\` producing www/ and keep install-on-phone working; plain ES modules + hand-written CSS is preferred (no build step needed).
- backend/ : Python 3.12 service (use uv; \`uv python install 3.12\` if needed): FastAPI + uvicorn, psycopg 3 (pool), pgvector, fastembed (BAAI/bge-small-en-v1.5, 384 dims, ONNX, local), trafilatura (+ lxml/httpx) for scraping, nh3 for HTML sanitizing, official \`mcp\` Python SDK (FastMCP) for the MCP server over streamable HTTP. pytest test suite.
- backend/Dockerfile (Railway deploy; pre-download the embedding model at build time so the container starts offline-capable), backend/railway.json or railway.toml, backend/.env.example.
- docs/: ARCHITECTURE.md, API.md (REST), MCP.md (tools + webhook contract), DECISIONS.md, VERIFICATION.md (what you ran, results, screenshot paths).
- .gitignore must exclude node_modules, www build output if regenerated, ios build dirs (.build-*, test-artifacts, .ios-builds may stay per template docs), .venv, __pycache__, .env, any secrets.
- GitHub: create PRIVATE repo \`medium-that-isnt-slop\` under henry-md with \`gh repo create henry-md/medium-that-isnt-slop --private --source . --push\` (gh is logged in). Commit and push regularly at milestones with clear messages.

## Backend

Config via env: DATABASE_URL, SHARED_SECRET (or SHARED_SECRET_FILE for local), GROKBOT_WEBHOOK_URL (empty = disabled, log + record delivery as skipped), PUBLIC_BASE_URL (used to build mcp_url in webhook), PORT, EMBED_MODEL (default BAAI/bge-small-en-v1.5).
On startup: CREATE EXTENSION IF NOT EXISTS vector; run idempotent SQL migrations (backend/migrations/*.sql applied in order, tracked in a schema_migrations table).

### Data model (Postgres + pgvector)
- users(id, display_name, is_admin, device_token_hash, preferences_text, created_at, updated_at). Auth: app calls POST /api/auth/register on first launch -> returns device token (random 32 bytes, store only sha256 hash). The FIRST registered user becomes admin (Henry). Later devices: POST /api/auth/register with a pairing code that an existing user generates in Profile (POST /api/auth/pairing-code, 10 min expiry) links to that same user. Also allow REST auth with the shared secret as bearer + header X-User-Id for admin/automation. App stores token in localStorage (Capacitor Preferences plugin optional).
- articles(id, url unique (canonicalized), source_domain, title, author, published_at, image_url, excerpt, content_html (sanitized), content_text, word_count, reading_minutes, embedding vector(384), status, scraped_at, created_at, added_by ('seed'|'agent'|'admin'), tag_status ('untagged'|'tagged'|'needs_review')). HNSW index on embedding (vector_cosine_ops). Full-text tsvector too (optional) for hybrid search.
- tags(id, slug unique, name, description, embedding vector(384), created_at) — the single source of truth. Seed broad tags: science, computer-science, networking, economics, business, technology, ai, mathematics, history, philosophy, psychology, health, politics, culture, design, programming, startups, security.
- article_tags(article_id, tag_id, confidence real, source ('embedding'|'agent'|'admin'), primary key(article_id, tag_id)). Enforce 1–3 tags per article when set via set_article_tags.
- tag_backfill_queue(id, tag_id, article_id, similarity, status ('pending'|'done'|'skipped'), created_at, resolved_at).
- reactions(user_id, article_id, value smallint (+1 like / -1 dislike), updated_at, pk(user_id, article_id)).
- highlights(id, user_id, article_id, quote text, prefix, suffix, start_offset, end_offset, note, created_at) — anchored to content_text offsets plus quote/prefix/suffix (text-quote selector) so they re-render robustly.
- views(user_id, article_id, first_viewed_at, last_viewed_at, view_count, max_scroll_pct, pk(user_id, article_id)).
- user_liked_tags(user_id, tag_id, weight real, reason text, updated_at) — written by the agent (AI-derived).
- recommendations(id, user_id, article_id, position int, reason text, batch_id, created_at, consumed_at) — per-user ordered queue pushed by the agent.
- settings(key, value jsonb) — holds target_count.
- webhook_deliveries(id, event, payload jsonb, status_code, ok, error, created_at).

### Embeddings
fastembed TextEmbedding(bge-small-en-v1.5), loaded once (lazy, thread-safe), run in a threadpool. Article embedding text = title + excerpt + first ~1500 words. Query embeddings use the bge query prefix where appropriate. Tag embedding = name + ": " + description. Tests can use a deterministic fake embedder via env EMBED_FAKE=1 to stay fast, but at least one test (marked) must exercise the real model.

### Scraper (server-side)
scrape(url): httpx GET with a normal browser UA, timeout, size limit; trafilatura extract with output html + metadata (title, author, date, image via og:image/twitter:image fallback, sitename). Sanitize HTML with nh3 (allow p, h1-h4, blockquote, ul/ol/li, pre/code, em/strong, a[href], img[src,alt], figure/figcaption, br, hr). Make relative URLs absolute. Compute content_text, word_count, reading_minutes, excerpt. Reject pages with < 150 words. Canonicalize URL (strip utm_*, fragments, trailing slash rules).

### Tagging
- First-pass auto-tags on add when the caller gives none: cosine similarity of article embedding vs each tag embedding; take top 1–3 above a threshold (relative to the best match); source='embedding', tag_status='needs_review' so the agent can confirm.
- create_tag (REST admin + MCP): insert tag, embed it, then BACKFILL: compute similarity of the new tag vs all articles; for articles above threshold, if they have < 3 tags auto-attach (source='embedding') else enqueue; enqueue all candidates above a lower threshold into tag_backfill_queue for the agent to review; return counts. Run synchronously for small corpora (it's a single SQL query with pgvector) — must be fast.

### Recommendations / next article
GET /api/next?after_article_id=… returns the next best-guess article for the user: first the head of the user's unconsumed recommendations queue (skip articles already viewed or disliked; mark consumed when served), else a fallback ranking computed in SQL: user taste vector = normalized mean of embeddings of liked articles + embedding of preferences_text (+ liked tags embeddings) minus disliked, ranking unseen articles by cosine similarity, light recency/diversity jitter. Include "reason" in response ("Picked by Grok: …" from the queue, or "Similar to things you liked").
Also GET /api/feed (list of upcoming cards, e.g. 10) for a home/list view.

### REST API for the app (JSON, bearer device token)
auth/register, auth/pairing-code, me (GET/PATCH preferences_text & display_name), next, feed, articles/{id} (full content + user's reaction + highlights + tags), articles/{id}/reaction (PUT value / DELETE), articles/{id}/highlights (GET/POST), highlights/{id} (DELETE), articles/{id}/view (POST with scroll pct), recently-viewed?limit=&offset= (most→least recent by last_viewed_at), tags, me/liked-tags, search?q= (semantic), admin/* (admin only): admin/articles?cursor=&limit= (keyset pagination, lightweight fields only, for a virtualized list of thousands), admin/stats (total count, target, untagged count, backfill pending, last webhook delivery), admin/target (PUT {target_count}), admin/articles (POST {url} -> server scrape), admin/tags (POST create_tag).  GET /healthz (no auth). CORS: allow capacitor://localhost, ionic://localhost, http://localhost.

### Raise-target webhook (exact contract — document it in docs/MCP.md)
When PUT /api/admin/target sets a target greater than the previous target (and greater than current count), POST to GROKBOT_WEBHOOK_URL (if non-empty), timeout 10 s, 3 retries with backoff, in a background task, and record each attempt in webhook_deliveries. Body (JSON, UTF-8, compact, sorted keys not required):
{"event":"target_raised","delivery_id":"<uuid4>","sent_at":"<ISO8601 UTC>","target_count":N,"previous_target":N,"current_count":N,"needed":N,"mcp_url":"<PUBLIC_BASE_URL>/mcp","app":"medium-that-isnt-slop"}
Headers: Content-Type: application/json; Authorization: Bearer <SHARED_SECRET>; X-MTIS-Timestamp: <unix seconds>; X-MTIS-Signature: sha256=<hex HMAC-SHA256(SHARED_SECRET, "<timestamp>.<raw body bytes>")>; X-MTIS-Event: target_raised; X-MTIS-Delivery: <delivery_id>.
Provide backend/scripts/webhook_listener.py: a local listener that verifies both bearer and HMAC (constant-time, 5-min timestamp window) and prints verified/invalid plus the payload (never the secret). Use it in verification.

### MCP server (streamable HTTP at /mcp, same FastAPI process)
Protected by bearer = SHARED_SECRET (constant-time compare; 401 otherwise). Stateless HTTP mode is fine. Tools (clear docstrings + typed params; return JSON-able dicts):
- get_status() -> {article_count, target_count, needed, untagged_count, needs_review_count, backfill_pending, users, tags_count}
- list_users_preferences() -> [{user_id, display_name, preferences_text, is_admin}]
- get_user_signals(user_id, limit=50) -> {preferences_text, likes:[{article_id,title,url,tags}], dislikes:[…], highlights:[{article_id,title,quote,note}], recently_viewed:[…], liked_tags:[{slug,weight,reason}], queue_remaining}
- list_tags() -> [{slug,name,description,article_count}]
- create_tag(slug, name, description) -> {tag, backfill:{auto_attached, queued}}
- add_article(url, title=None, author=None, content_html=None, content_text=None, image_url=None, published_at=None, excerpt=None, tags=None) -> scrapes server-side when content not provided (url-only fallback); dedupes by canonical url; embeds; auto-tags if tags missing; returns {article_id, created, title, tags, word_count}
- add_articles_bulk(urls:[...]) -> per-url results (server-side scraping, bounded concurrency)
- set_article_tags(article_id, tags:[slug] (1–3), confidence=None) -> replaces tags, marks tagged, resolves pending backfill items for that article
- list_untagged_or_backfill_queue(limit=50) -> {untagged:[{article_id,title,excerpt,current_tags}], needs_review:[…], backfill:[{queue_id,tag,article_id,title,similarity}]}
- resolve_backfill_item(queue_id, accept: bool)
- set_user_liked_tags(user_id, tags:[{slug, weight, reason}]) -> replaces list
- push_recommendations(user_id, items:[{article_id, reason}], replace=True) -> ordered queue
- search_articles(query, limit=10, exclude_viewed_by_user_id=None) -> semantic results with similarity
- get_article(article_id, include_content=False), list_articles(cursor=None, limit=50)
Write an MCP client test (pytest, using the mcp SDK's streamable HTTP client against a live uvicorn on a random port) that: lists tools, add_article (with provided content, and url-only scraping against a local static HTTP fixture server), set_article_tags, create_tag and verifies backfill counts, push_recommendations then GET /api/next returns the pushed article first, get_status, auth failure without bearer.
Also backend/scripts/mcp_smoke.py: a real MCP client run against a given base URL (reads secret from file) doing the same end-to-end flow against the real DB with real URLs; used later against Railway.

### Seed
backend/scripts/seed.py: scrape ~40 real, high-quality, freely readable long-form article URLs across varied topics (e.g. paulgraham.com essays, danluu.com, jvns.ca, martinfowler.com, quantamagazine.org, aeon.co, blog.cloudflare.com, lilianweng.github.io, simonwillison.net, gwern.net, acoup.blog, Wikipedia featured articles are acceptable as a last resort). Verify each URL actually scrapes (>150 words, title); replace failures until there are at least 36 articles. Store the list in backend/seed_urls.txt. Auto-tag via embeddings. Set target_count default = article count after seed.

## iOS app (Capacitor WebView, mobile-first, polished, feels like Medium)
Typography-focused reading UI (serif body, ~18px, generous line-height, light theme with optional dark via prefers-color-scheme), safe-area insets, no zoom, smooth 60fps gestures with transforms. Bottom tab bar: Read, Recent, Profile, Admin (Admin only if is_admin). Backend base URL: a constant in src/config.js (default to the local Mac LAN URL for development, http://192.168.1.171:8787 — detect at build time if you prefer via a generated config), overridable from a hidden "Server" field in Profile (persisted). iOS ATS: allow http to local network (NSAllowsLocalNetworking + an exception for the LAN IP if needed) for dev; production will use https. Add NSLocalNetworkUsageDescription. If iOS shows a Local Network permission prompt on first run, accept it with phone-control (that is part of the test app, allowed).
- Read tab (main screen): shows one article full-screen: hero image, title, author, source domain, reading time, tags chips, then content. Vertical scroll = "swipe down continues reading". Swipe RIGHT (finger moves left→right, horizontal dominant, >80px or fast flick) animates to the NEXT best-guess article from /api/next (prefetch the next one so it's instant); swipe LEFT goes back to the previously read article (history stack). Also a small "Next →" button for accessibility. Show the recommendation reason subtly. Record a view on open and scroll depth periodically.
- Like / dislike buttons (thumbs, toggle, filled state) in a sticky bottom action bar in the reader; accessible labels "Like" and "Dislike". Disliking offers "Skip to next".
- Highlights: selecting text then tapping a floating "Highlight" button saves it; ALSO a "Highlight mode" toggle (pen icon, accessible label "Highlight mode") where tapping a sentence/paragraph highlights that sentence — this makes highlighting testable with taps. Highlights render with a yellow mark and persist (reload restores them using quote/prefix/suffix anchoring). Tapping an existing highlight offers Remove.
- Recent tab: "Recently viewed" section showing the latest ~5 with a "View all" control that expands to the full list (infinite scroll, most→least recent). Tapping opens it in the reader.
- Profile tab: display name, "Preferences" section with a multiline text area the user can see and edit (Save button, saved state), list of "Tags you like" (AI-derived, read-only, from me/liked-tags), counts of likes/highlights, pairing code button, server URL field.
- Admin tab: header with "Total articles: N", "Target: M", a target control (stepper −/+ and numeric input, "Raise target" / "Save target" button with confirmation toast showing whether the webhook was sent/skipped), stats (untagged, backfill pending, last webhook delivery status), "Add article by URL", "Create tag" (name+description; shows backfill result), and a fast VIRTUALIZED scroll list of all scraped articles (fixed row height, render only visible rows + overscan, keyset-paginated fetch as you scroll; must stay smooth with 10k rows — include a dev script to generate synthetic rows in a separate test DB to verify).
- Robust states: loading skeletons, offline/error banner with retry, empty states.
- Give important controls stable accessibility labels so phone-control tap-text works: "Next", "Like", "Dislike", "Highlight mode", "Highlight", "Preferences", "Save preferences", "Recently viewed", "View all", "Admin", "Raise target", tab names.
- Update ios/App/AppUITests/AppUITests.swift and package.json smokeText to the new first-screen text (something stable, e.g. the app wordmark "Not Slop" or the tab label) so test-ios-app and test-on-phone pass. Note the simulator cannot reach the Mac LAN backend reliably — the smoke test should check a static element that renders regardless of backend availability (wordmark), and the simulator can use http://127.0.0.1:8787.

## Local run
- Local Postgres is already running on localhost:5432 with pgvector 0.5.0 available (psql works as user Henry). Create db mtis (and mtis_test for tests).
- backend/scripts/dev.sh: starts uvicorn on 0.0.0.0:8787 with SHARED_SECRET_FILE=~/.config/medium-that-isnt-slop/shared-secret, DATABASE_URL=postgresql:///mtis, GROKBOT_WEBHOOK_URL empty. Run it in the background with nohup, logs to backend/.logs/ (gitignored). Leave it running at the end so the phone can use it.
- Makefile or scripts for: test, seed, dev, mcp-smoke.

## Deploy (prepare only; the human will log in)
- backend/Dockerfile (python:3.12-slim, uv, install deps, pre-download fastembed model into the image, run uvicorn on $PORT). Make sure the image works on linux/amd64 (fastembed/onnxruntime wheels exist).
- docs/DEPLOY.md with exact railway CLI commands: railway init (project medium-that-isnt-slop), add Postgres with pgvector (Railway's Postgres image may lack pgvector; prefer deploying image \`pgvector/pgvector:pg17\` as a service with a volume at /var/lib/postgresql/data, POSTGRES_PASSWORD generated, and DATABASE_URL referencing it over private networking; document both options), backend service from backend/ with env vars (DATABASE_URL, SHARED_SECRET, GROKBOT_WEBHOOK_URL empty, PUBLIC_BASE_URL), railway domain. Do not run them.

## Verification you must do before finishing (write results to docs/VERIFICATION.md)
1. \`cd backend && uv run pytest -q\` all green (including the MCP client test and webhook signature test).
2. Seeded DB has >= 36 real articles with tags and embeddings.
3. Run webhook_listener.py locally on a port, start a second backend instance (or restart) with GROKBOT_WEBHOOK_URL pointing at it, raise the target via REST, confirm the listener prints "verified" for bearer and HMAC. Then restore GROKBOT_WEBHOOK_URL to empty for the long-running dev server.
4. mcp_smoke.py against the local dev server passes (adds a real article by URL, tags it, creates a new tag with backfill, pushes recommendations, get_status).
5. test-ios-app medium-that-isnt-slop passes; install-on-phone and test-on-phone medium-that-isnt-slop pass on the real iPhone 12.
6. On the real phone, with phone-control (check \`phone status\` first; read screenshots you take to confirm), exercise: the first article renders with content; swipe right -> a different article appears; scroll down reads further (\`phone swipe up\` moves content down); tap Like (filled state); Highlight mode + tap a sentence -> yellow highlight, then relaunch the app and confirm it persisted (also confirm via REST); Profile -> edit Preferences text and save, confirm persisted via REST; Recent -> View all shows list most→least recent; Admin -> shows count, raise target -> toast + backend records the delivery (skipped since URL empty). Save screenshots under medium-that-isnt-slop/test-artifacts/phase2/ with descriptive names and list them in VERIFICATION.md.
7. Commit and push everything to the private GitHub repo.

## Feed learnings back into the shared tooling (keep it general, not app-specific)
Update ~/Developer/Mobile Apps/README.md, SKILL.md, phone-control/README.md / SKILL.md (and bin scripts only if there is a real general fix) with gotchas you hit: e.g. talking to a local backend from the phone (ATS, local network prompt, LAN IP), WebView gesture testing with phone swipe, accessibility labels in WebViews for tap-text, custom smoke text, git/gh conventions for app repos, monorepo with backend/ subfolder. Run tests/pipeline.sh after any script change. Keep writing concise.

When completely done, print a final summary: what passed, screenshot paths, repo URL, anything open.
