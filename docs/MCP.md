# Grok integration

Use the official MCP SDK's streamable HTTP client at `<PUBLIC_BASE_URL>/mcp`. Set `Authorization: Bearer <SHARED_SECRET>` on every request and initialize the MCP session before listing or calling tools. The endpoint uses stateless HTTP and JSON responses. A device token cannot authorize MCP. Missing or wrong bearers return 401. For local automation use loopback. Use HTTPS across networks.

## Tools

Names in square brackets describe arrays. Limits range from 1 to 100. The Python SDK wraps a list result in `structuredContent.result`. Dictionary results are available directly as `structuredContent`. The working client in [mcp_smoke.py](../backend/scripts/mcp_smoke.py) handles both shapes.

| Call | Result or effect |
| --- | --- |
| `get_status()` | Returns `article_count`, `target_count`, `needed`, `untagged_count`, `needs_review_count`, `backfill_pending`, `users` and `tags_count`. |
| `list_users_preferences()` | Lists user ID, display name, preferences and admin flag for each account. |
| `get_user_signals(user_id, limit=50)` | Preferences, likes and dislikes with article IDs, titles, URLs and tags, quotes and notes, recent views, weighted interests and remaining eligible queue count. |
| `list_tags()` | Canonical slug, name, description and article count for every tag. |
| `create_tag(slug, name, description)` | Creates and embeds a unique tag, then backfills existing articles. Rejects near-duplicates (same normalized name or trivial plural of an existing slug). Returns `tag` and `backfill` with `auto_attached` and `queued` counts. Queued candidates include provisional attachments. |
| `add_article(url, title=None, author=None, content_html=None, content_text=None, image_url=None, published_at=None, excerpt=None, tags=None)` | A URL alone triggers server extraction. Supplied text or HTML needs a title and 150 words. HTML takes precedence. Use ISO dates and tag slugs. Returns `article_id`, `created`, `title`, `tags` and `word_count`. A duplicate preserves the existing article. |
| `add_articles_bulk(urls)` | Up to 50 URLs, four jobs at once. Returns one result or error per URL in input order. |
| `set_article_tags(article_id, tags, confidence=None)` | Replaces the assignment with one to three unique existing slugs. Confidence ranges from 0 to 1. Marks the article tagged and resolves outstanding suggestions. |
| `list_untagged_or_backfill_queue(limit=50)` | Returns `untagged` and `needs_review` entries with ID, title, excerpt and current tags, plus `backfill` entries with queue ID, tag, article ID, title and similarity. |
| `resolve_backfill_item(queue_id, accept)` | Accept or reject a single candidate. Repeating the same decision is idempotent (`already_resolved: true`). An opposite decision after resolve raises. To change a full three-tag set, call `set_article_tags`. |
| `set_user_liked_tags(user_id, tags)` | Replaces the list with objects containing `slug`, numeric `weight` and `reason`. An empty list clears it. |
| `push_recommendations(user_id, items, replace=True)` | Each item has `article_id` and `reason`. Pass false to append. Returns the count queued and batch UUID. The reader prefixes the reason with "Picked by Grok". |
| `search_articles(query, limit=10, exclude_viewed_by_user_id=None)` | Semantic matches with similarity. The optional user filter removes previous views. |
| `get_article(article_id, include_content=False)` | Metadata and tag slugs. Set true to include sanitized HTML and plain text. |
| `list_articles(cursor=None, limit=50)` | Lightweight `items` and `next_cursor`, newest ID first. Null marks the end. |

Run `make mcp-smoke` from the repo root after registering a device. To target a deployed service, pass `BASE_URL=https://<your-domain>`. The script reads the owner-only file. It checks unauthenticated rejection and the tool inventory, imports two Paul Graham essays, updates tags, creates a uniquely suffixed Writing tag, replaces the first user's pending recommendations, consumes its pick through REST and reads status. It writes live data each run. Use a test deployment when the current queue matters.

## Target webhook

A PUT to `/api/admin/target` triggers delivery only when the new target exceeds both the old target and the article count. With an empty `GROKBOT_WEBHOOK_URL` the server logs and records a skip with a null HTTP status. Otherwise it posts the following fields as compact UTF-8 JSON to that URL in a background task. This example is formatted for reading. Field order does not affect parsing.

```json
{
  "event": "target_raised",
  "delivery_id": "9f78d7f8-1cb4-44b9-8069-b92a51ce5452",
  "sent_at": "2026-12-27T04:00:00+00:00",
  "target_count": 50,
  "previous_target": 42,
  "user_id": 1,
  "current_count": 41,
  "needed": 9,
  "mcp_url": "https://reader.example/mcp",
  "app": "medium-that-isnt-slop"
}
```

The delivery ID is a UUIDv4. Time is ISO 8601 UTC. `needed` equals target minus current count. The MCP URL uses `PUBLIC_BASE_URL` without a trailing slash followed by `/mcp`.

```http
Content-Type: application/json
X-MTIS-Timestamp: <unix seconds>   (optional, same value as t)
X-MTIS-Signature: t=<unix seconds>,v1=<lowercase hex HMAC-SHA256(SHARED_SECRET, "<t>.<raw body bytes>")>
X-MTIS-Event: target_raised
X-MTIS-Delivery: <delivery_id>
```

Webhook requests carry no Authorization header; the bearer is only for inbound MCP and REST automation. Compute HMAC-SHA256 with the UTF-8 bytes of the shared secret. The signed message is the ASCII timestamp t from the signature header, one literal period and the exact received body bytes. Verify before decoding or reserializing. Parse t and v1 from X-MTIS-Signature, compare v1 in constant time and reject timestamps more than 300 seconds in either direction. Deduplicate by delivery ID. Each request has a 10-second timeout. On transport errors or non-2xx responses, the sender retries after 1, 2 and 4 seconds, refreshing the timestamp and signature while preserving the payload and delivery ID. The database records each attempt without headers.

## Local listener

In `backend/`, run the listener in one terminal and the second service in another. Leave the normal development instance unchanged.

```sh
uv run python -m scripts.webhook_listener
```

```sh
DATABASE_URL=postgresql:///mtis \
SHARED_SECRET_FILE="$HOME/.config/medium-that-isnt-slop/shared-secret" \
GROKBOT_WEBHOOK_URL=http://127.0.0.1:8790/raise \
uv run uvicorn app.main:app --host 127.0.0.1 --port 8789 --no-access-log
```

Use the authorized REST client to raise the target on port 8789 above both counts. The listener prints `verified HMAC signature` with the payload and returns 204. Invalid input gets 401 and only the word `invalid`. Stop those two test processes when finished.

## Maintenance tools (added December 27, 2026)

| Call | Result or effect |
| --- | --- |
| `rescrape_articles(article_ids=[], source_domain=None)` | Re-scrapes with the current cleaner (up to 100), re-embeds when the embedded text changes, keeps ids, tags and history. Returns `changed`/`reembedded` per article. |
| `delete_articles(article_ids)` | Deletes up to 50 articles. Tag links, queue entries, reactions, highlights and views cascade. |
| `merge_tags(source_slug, target_slug, name=None)` | Re-points article tags, liked tags and backfill items to the target and deletes the source. Overlapping backfill rows for the same article are collapsed (destination kept, similarity raised to the max) so UNIQUE(tag_id, article_id) is preserved. Renames the source when the target slug does not exist. |

The scraper drops short image-credit lines among the first blocks ("X/Quanta Magazine", "X for Quanta Magazine", "Photo: X", "/Getty Images" and similar) and Quanta's leading "Introduction" marker. `mcp_smoke.py` now deletes the articles it created and merges its probe tag into `writing`.

## Scoped chat and collections

The master bearer keeps the maintenance inventory. For collection-aware calls, pass `user_id` or omit it to select the first admin. A chat bearer selects its own user. Cross-user arguments and global tools fail, including global preference listings, tag creation and assignment, backfill resolution, rescraping, hard deletion and tag merges.

| Tool | Reader batch behavior |
| --- | --- |
| `get_status(user_id=None)` | Active count, target and needed count. |
| `list_articles(cursor=None,limit=50,user_id=None)` | Active collection pages. |
| `search_articles(query="", author=None, user_id=None, limit=10, exclude_viewed_by_user_id=None)` | Semantic search within the collection. An author-only query ranks exact author matches by preference. |
| `get_user_signals(user_id=None,limit=50)` | Likes and dislikes with comments, plus a separate `removed` list. |
| `add_article(...,user_id=None)`, `add_articles_bulk(urls,user_id=None)` | Adds membership for the selected user. A tombstoned URL returns `skipped:"removed_by_user"`. Count `added_to_collection:true` as a new entry. |
| `remove_articles(article_ids,user_id=None,reason=None)` | Soft-removes up to 100 IDs. Returns per-ID results and the new active count. |
| `push_recommendations(items,user_id=None,replace=True)` | Queues active articles. The `skipped` list identifies removed or absent membership. |
| `discover_author_articles(author=None,url=None,limit=10,user_id=None)` | Ranks public candidate URLs and metadata against user signals without saving them. |
| `display_articles_in_chat(article_ids=None,urls=None,note=None)` | Chat-bearer only. Attaches tappable cards with active article IDs or public URLs. External URLs fetch publisher title, author, site, image and excerpt when available, with a short wait. They do not add anything to the library. |

For author questions, read the signals, discover candidates and call `display_articles_in_chat` with the strongest URLs before replying. Leave the library intact. For “delete all except likes”, page through `list_articles`, preserve IDs from `get_user_signals.likes`, use `remove_articles`, then import until `get_status.article_count` reaches the requested number.

## Chat webhook

The sender POSTs UTF-8 JSON to `GROKBOT_CHAT_WEBHOOK_URL`.

    {
      "event": "chat_message",
      "delivery_id": "<uuid>",
      "sent_at": "<ISO 8601 UTC>",
      "chat_id": "<uuid>",
      "message_id": "<uuid>",
      "user_id": 2,
      "message": "<user text>",
      "history": [
        {"message_id": "<earlier uuid>", "role": "user", "text": "<earlier message>", "article_ids": []},
        {"message_id": "<earlier uuid>", "role": "assistant", "text": "<earlier reply>", "article_ids": [42]}
      ],
      "instructions": "Answer only 'message'. Use 'history' only as context.",
      "mcp_url": "https://reader.example/mcp",
      "mcp_token": "<expires in ten minutes>",
      "reply_url": "https://reader.example/api/chat/reply",
      "status_url": "https://reader.example/api/chat/status",
      "app": "medium-that-isnt-slop"
    }

Answer the top-level `message`. The `history` array contains up to five earlier turns in the same chat that already had a reply when the server built the payload. Each turn includes the user message followed by the assistant reply. Both entries carry that turn's `message_id`. Pending, superseded and later turns are excluded.

Verify `X-MTIS-Signature: t=<unix seconds>,v1=<lowercase hex HMAC-SHA256(chat secret, "<t>.<raw body bytes>")>` with the dedicated chat signing secret and the original body bytes. `X-MTIS-Event` is `chat_message`. `X-MTIS-Delivery` matches the payload. Acknowledge with 2xx once accepted and dedupe on the delivery ID. The sender retries after 1, 2 and 4 seconds. Keep the body and bearer out of logs.

1. Immediately POST `{"chat_id":"<chat_id>","message_id":"<message_id>","stage":"awake"}` to `status_url`.
2. Use `Authorization: Bearer <mcp_token>` from the same webhook for that callback, MCP and every later callback. Before each major step, POST another status with `stage:"working"` and `text:"Looking through your likes…"`.
3. POST `{"chat_id":"<chat_id>","message_id":"<message_id>","reply":"<answer>","displayed_article_ids":[]}` to `reply_url`. The endpoint also accepts `text` in place of `reply`. Use the chat and message IDs from the webhook payload.

`display_articles_in_chat` attaches cards to the message identified by the bearer. The status and reply endpoints reject IDs that do not match that bearer's chat and message.
