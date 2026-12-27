# Reader REST API

All paths except `/healthz` below start with `/api`. Use JSON and `Authorization: Bearer <device_token>`. Automation can use the shared bearer plus `X-User-Id: <integer>`. Admin routes check that account's role. Browser origins are `capacitor://localhost`, `ionic://localhost` and `http://localhost`. Dates are ISO 8601. IDs and cursors are integers. Limits run from 1 to 100.

## Sign-in and profile

| Method and path | Request and result |
| --- | --- |
| GET `/healthz` at the server root | Public database check. Returns `{"ok":true}`. |
| POST `/auth/register` | Public. Send `{}` to claim the first account, or `{"pairing_code":"<code>"}` for a subsequent device. Returns `device_token` and `user_id`. Store the token on the device. |
| POST `/auth/pairing-code` | Returns `pairing_code` and `expires_at`. Good for one use within ten minutes. A new code replaces the previous one. |
| GET `/me` | Returns `id`, `display_name`, `is_admin`, `preferences_text`, `likes_count` and `highlights_count`. |
| PATCH `/me` | Accepts `display_name` and/or `preferences_text`. Returns the updated profile. An empty preference clears its vector. |
| GET `/me/liked-tags` | Read-only list of slug, name, weight and reason from the agent. |

## Read and respond

A card has `id`, `title`, `url`, `source_domain`, `author`, `image_url`, `published_at`, `reading_minutes`, `word_count` and `tag_status`. A full article adds `excerpt`, `content_html`, tag slugs, display `tag_names`, the current reaction or null and the user's highlights. Plain `content_text` is kept in Postgres for highlight verification and embeddings but omitted from reader JSON to cut payload size roughly in half; responses above 500 bytes are gzip-compressed when the client sends `Accept-Encoding: gzip`.

| Method and path | Request and result |
| --- | --- |
| GET `/next?after_article_id=42` | Full article plus `reason`, or JSON null when exhausted. The optional argument excludes that article. Serving an agent pick consumes it. |
| GET `/feed?limit=10` | Upcoming cards and reasons. Leaves the queue unchanged. |
| GET `/articles/{id}` | Full article. Does not log a view. |
| PUT or DELETE `/articles/{id}/reaction` | PUT `{"value":1}` or `{"value":-1}`. DELETE clears it. Returns `value`. |
| POST `/articles/{id}/view` | Send `{"scroll_pct":42,"opened":false}` for progress. Omit `opened` or set it true on open. Returns `view_count` and `max_scroll_pct`. Depth ranges from 0 to 100. |
| GET or POST `/articles/{id}/highlights` | GET lists marks in offset order. POST takes `quote`, `start_offset`, `end_offset` and optional `note`. Offsets use Unicode code points, starting at zero with an exclusive end. Server-derived `prefix` and `suffix` override supplied context. Returns the saved mark. |
| DELETE `/highlights/{id}` | Deletes the user's mark and returns the ID. |
| GET `/recently-viewed?limit=10&offset=0` | Cards with `article_id`, `view_count`, `last_viewed_at` and `max_scroll_pct` in descending viewing order. |
| GET `/tags` | Canonical slugs, names, descriptions and article counts. |
| GET `/search?q=geometry&limit=10` | Cards with excerpt and cosine similarity. Can include viewed stories. |

## Admin

| Method and path | Request and result |
| --- | --- |
| GET `/admin/articles?limit=50&cursor=123` | Returns `items` and `next_cursor`. Omit cursor for the first page. Stop at null. |
| POST `/admin/articles` | Send `{"url":"https://www.paulgraham.com/greatwork.html"}`. Returns `article_id`, `created`, `title`, `tags` (slugs), `tag_names` (display labels) and `word_count`. A duplicate returns its metadata with `created=false`. |
| GET `/admin/stats` | Article count, target, needed count, untagged and review counts, pending backfills, user and tag counts and `last_webhook_delivery` or null. The delivery summary is keyed by `delivery_id` (preferring a successful attempt), with `attempt_count` and `pending` so the admin UI can wait through retries instead of flashing Failed. |
| PUT `/admin/target` | Send `{"target_count":50}`. Returns the nonnegative target and `webhook` as `queued`, `skipped` or `unchanged`. A qualifying raise includes `delivery_id`. Match it against the latest stats entry to check the result. Same-value and lower edits return `unchanged` and do not create a delivery. |
| POST `/admin/tags` | Send `slug`, `name` and `description`. Use lowercase alphanumeric words separated by hyphens. Returns `tag` and `backfill` with `auto_attached` and `queued`. |

Successful responses use 200. Errors use `detail`. Expect 401 for invalid credentials or expired codes, 403 for restricted actions, 404 for a missing record, 409 when pairing is required and 422 for invalid fields or unreadable articles. FastAPI exposes the request schemas at `/openapi.json`.

## Collections and reader search

Read and Recent now use the authenticated user's active collection. Cards include `paywalled`. Full articles include `reaction_comment`. The app uses `GET /next?peek=true` for prefetch. The qualified view retires the pending recommendation. Older clients can still consume a recommendation using `/next` without `peek`.

| Method and path | Request and result |
| --- | --- |
| GET `/collection` | Active `article_count`. |
| GET `/articles?limit=50&cursor=42` | Active cards in descending ID order. |
| POST `/articles` | Accepts `url`. Links or imports it. Check `added_to_collection` and `skipped`. |
| DELETE `/articles/{id}` | Soft-removes membership. Returns `items` and the new `article_count`. Repeating it preserves that count. |
| PUT `/articles/{id}/reaction` | Accepts `value` and optional `comment`. Omitting it preserves it. An empty or null comment clears it. |
| GET `/search?q=n&mode=fuzzy&scope=read` | Fuzzy matching by title or author from one character. Semantic mode uses article vectors. The `recent` scope also requires a recorded view. Both exclude removals. |

## Chat

| Method and path | Bearer | Request and result |
| --- | --- | --- |
| POST `/chat/messages` | Device | Send `text`. Include UUID `request_id` to dedupe submissions and `retry_message_id` for an explicit retry. Returns HTTP 202 with `chat_id`, `message_id` and `stage:"sent"`. |
| GET `/chat/messages` | Device | Up to 50 chronological turns with stage, timestamps, progress events, delivery attempts, error, reply and cards. Filter by `message_id` or pass `next_before` as a `before` cursor. |
| POST `/chat/status` | Per-message | Send both IDs, `stage:"awake"` or `stage:"working"` and optional progress `text`. |
| POST `/chat/reply` | Per-message | Send both IDs and `reply` or `text`. Optional `displayed_article_ids` attaches active articles. Cards already attached by MCP are kept. The first accepted reply wins. |
| POST `/chat/visible` | Device | Send both IDs after a reply becomes visible. Stores the first acknowledgement. |

Send callback fields as a top-level JSON object with `Content-Type: application/json`. Both IDs accept UUID strings or their full decimal integer values. Stage names ignore case. Both callbacks accept `text`, `reply` or `message` for their text and ignore extra fields. A repeated valid reply returns HTTP 200 with `already_replied:true`. Invalid callback fields return 422 with a field explanation. A wrong bearer, mismatched IDs or expired message returns 401.
