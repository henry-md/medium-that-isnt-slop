# Architecture

## Reader

Capacitor serves the static HTML and ES modules in `src/`. The npm build copies them into `www/` and Capacitor sync copies the result into the iOS target. Edit the source. The shared build commands regenerate both copies. A simulator-only WebKit user agent suffix selects loopback in `config.js`. The phone uses the Mac LAN address. A server change switches local storage namespaces so the old token stays with its own origin.

The wordmark renders before any request. Registration returns an opaque token. The reader saves it in local storage along with the current article ID, reason, scroll position and the next pick's ID. Article bodies stay in memory. Reopening a story fetches its latest reaction and highlights. A cold start overlaps `/me` with the saved article fetch. Showing an article primes the next pick before the view POST returns. Reader JSON omits `content_text` and is gzip-compressed over the wire. Images load directly from their publishers. An unavailable image falls back to a cover or list icon.

The Read panel scrolls independently of the action bar. Swipe left to advance and bring the next card in from the right. A right swipe restores a history entry and its scroll position. The reader peeks at a recommendation and only records a view after the foreground timer and scroll criteria are met.

The server serializes sanitized block breaks into text nodes. DOM selections count UTF-16 units, so the reader converts them to Unicode code points before saving. The server verifies the exact quote and derives up to 48 surrounding characters on each side. Rendering tries the offsets first, then compares repeated quotes by context and distance. Each intersecting text node gets a mark, preserving inline formatting.

Recent loads five rows and expands in pages of 25. The Read title list requests 100 lightweight records at a time by decreasing ID. A scroll container tracks loaded height. One animation-frame callback updates the visible 54-point rows with five extra rows on each side.

## Service

One Uvicorn process runs FastAPI and the official FastMCP streamable HTTP server. The lifespan starts the pool and the MCP session manager, then warms the local BGE model in a background task so the first search avoids a cold load. Blocking routes run in worker threads. MCP calls dispatch database, network and inference work to threads. A bulk request allows four concurrent imports. The database pool has 1 to 12 connections. Scraping and article inference happen before a connection is reserved for the insert. GZipMiddleware compresses responses over 500 bytes.

Startup takes a migration lock, enables `vector`, applies sorted SQL files transactionally and records their names in `schema_migrations`. Missing broad tags are embedded once. Queue, domain and reaction indexes keep `/next` and ranking lookups cheap. A second lock serializes first registration. The original token hash lives in `users`, with additional hashes in `paired_devices`. Pairing atomically removes a live code and issues a different token. Shared-secret REST requests must name a real user and inherit that user's role.

## Import and tagging

1. Normalize the URL, strip tracking parameters and fragments, and check the unique URL before fetching. Keep the requested path for the actual fetch.
2. Resolve public IPs and pin each connection, including redirects, while retaining the original host and TLS name. HTTPX uses a 12-second timeout and a 5 MB decoded body limit. Trafilatura extracts article HTML, title, author, date, site and image metadata. Open Graph and Twitter cards provide fallback images.
3. Resolve relative links, limit elements and attributes with nh3, derive the plain text, reject fewer than 150 words and estimate minutes at 230 words per minute. Supplied content goes through the same sanitation and size checks.
4. FastEmbed loads one ONNX model behind a lock. BGE receives the title, excerpt and up to 1,500 body words, subject to its tokenizer limit. Search queries use the BGE retrieval prefix. Tag vectors encode the name and description. Postgres stores 384 dimensions with a cosine HNSW article index.
5. Without explicit tags, take up to three matches within 0.055 cosine similarity of the best and above an absolute floor of 0.45; otherwise leave the article untagged. Tag creation takes an exclusive advisory lock against other tag edits and imports, rejects near-duplicate names/plurals, then a single SQL statement queues matches at 0.55 or above and attaches matches at 0.70 or above when a slot is available. `merge_tags` collapses overlapping backfill rows. An agent can reject a provisional attachment or replace the entire assignment. Article payloads expose slug `tags` plus display `tag_names`.

## Ranking and delivery

The queue is ordered by user and position. A per-user row lock prevents two consuming requests from serving the same queued entry. Both ranking paths exclude viewed and disliked articles. The fallback uses the mean of positive article embeddings, negated disliked embeddings, the preference vector and weighted liked-tag vectors. Cosine distance normalizes that mean. A small freshness bonus, a penalty for recently seen domains and a random tie breaker vary the results. Cold starts use the same adjustments without personalization.

Changing a target locks the settings row. The service dispatches eligible notifications after commit and stores the outcome of each HTTP attempt. An empty hook records a skip immediately. Retries run in process. A server restart can interrupt an outstanding notification. The [webhook contract](MCP.md) specifies signing and retry behavior.

## Per-user library and chat

The collection join determines which articles a user can read and rank. Shared article rows retain their IDs and embeddings. A removal records a tombstone and makes pending recommendations ineligible. URL aliases preserve deduplication through redirects. Ranking accounts for comments and the collection owner's removal and reaction history.

Read includes a paginated title list and a collapsible add panel. The foreground clock pauses when the story is hidden or the app loses focus. Search uses trigram title and author matching or cosine ranking within the active collection. Recent also requires a persisted view.

Chat stores turns, delivery attempts, callback timestamps, progress and cards. FastMCP reads the per-message grant on scoped requests. The client polls with authenticated REST and acknowledges each visible reply. See [decisions](DECISIONS.md), [MCP](MCP.md) and [QA](QA.md).
