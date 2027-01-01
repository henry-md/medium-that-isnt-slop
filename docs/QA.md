# Reader batch QA

## Browser and backend

From the repository root, build the same static assets that Capacitor uses and serve them over loopback.

    npm ci
    npm run build
    python3 -m http.server 4173 --bind 127.0.0.1 --directory www

The web app is at http://127.0.0.1:4173/. The browser build defaults to [production](https://backend-production-cbc05716.up.railway.app/healthz). Use Server on the pairing screen or under Profile to enter http://127.0.0.1:8787 for local development. Each backend URL has separate browser credential storage.

Run the local API from the repository root using the existing local development database.

    curl -fsS http://127.0.0.1:8787/healthz
    make dev

If port 8787 already answers, use the running instance or start a separate instance on port 8789. Use a disposable database for QA that writes data.

    createdb mtis_qa
    cd backend
    DATABASE_URL=postgresql:///mtis_qa PUBLIC_BASE_URL=http://127.0.0.1:8789 \
      uv run uvicorn app.main:app --host 127.0.0.1 --port 8789 --no-access-log

A fresh QA database needs public fixture articles for the seed command. Use the web build against the disposable backend for ordinary development. Keep webhook configuration empty for local fixtures.

## Headless UI

Run from the repository root. Playwright is pinned in the lockfile. The first command installs both the dependencies and the matching WebKit binary. WebKit runs headlessly and uses no Chrome DevTools connection.

    npm ci && npx playwright install webkit
    node tests/reader-batch-ux.mjs
    test-ios-app medium-that-isnt-slop

If using an existing Playwright installation, set `PLAYWRIGHT_MODULE` to its absolute `index.mjs` path. The WebKit test serves the app on a private loopback port and mocks REST. It checks both swipe directions, the incoming animation, the add toggle, removal in both modes, Read and Recent search, typing dots, inline retries, publisher card titles and reply visibility. The simulator command saves the XCTest result and screenshot under `test-artifacts/`. Run it without `--appium`. Keep the phone and Simulator GUI closed.

## Fake account and live chat

Run production commands only as **Eval Test User**. The seed command creates the non-admin account if needed, clears its previous fixture data, links up to 25 existing articles and writes sample likes, dislikes and comments. Reset empties the same account. Finish and record pending chat runs before resetting. Parallel QA agents should coordinate one writer for this account or use separate disposable databases.

    cd backend
    uv run python -m scripts.eval_user seed
    uv run python -m scripts.eval_user snapshot
    uv run python -m scripts.eval_user reset
    uv run python -m scripts.chat_latency --text 'Use get_status and tell me the active article count. Do not change the library.' --output /tmp/reader-chat.json
    uv run python -m scripts.chat_latency --message-id MESSAGE_ID
    uv run python -m scripts.chat_latency --count 5 --parallel --output /tmp/reader-latency.json
    uv run python -m scripts.reader_evals --output /tmp/reader-evals.json
    uv run python -m scripts.reader_evals --cases c --output /tmp/reader-author-eval.json
    uv run python -m scripts.reader_evals --harness --output /tmp/reader-harness.json

Scripts default to production. Pass `--base http://127.0.0.1:8789 --token-file /path/to/local-eval-token` for a disposable backend. Store credential files with mode 600. Production paths are `~/.config/medium-that-isnt-slop/eval-user-token`, `~/.config/medium-that-isnt-slop/shared-secret` and `~/.config/medium-that-isnt-slop/chat-webhook-secret`.

After the author eval, leave the static web server running and verify the live cards in headless WebKit from the repository root. The check targets the specific author turn and compares every rendered title and link.

    node tests/reader-live-ux.mjs /tmp/reader-author-eval.json /tmp/reader-live-cards.png

For a disposable backend, set `READER_API_URL` and `EVAL_TOKEN_FILE` to match the earlier eval. Set `READER_WEB_URL` if the static server uses a different port. The script authorizes only the fake user in a temporary WebKit context.

The latency command prints IDs, stages and timings. Use `--message-id` to inspect a turn. The JSON report includes delivery attempts, timestamps, progress, cards and polling latency. The harness gets a per-message bearer through a master-only fake-user endpoint and uses the same MCP and callbacks. The harness does not send a webhook or set a `received` timestamp.

## Code ownership

| Area | Files | Verification |
| --- | --- | --- |
| Swipe, view timer, article actions | `src/reader.js`, `src/swipe.js`, `src/gestures.js`, `src/view-clock.js` | `tests/swipe.test.js`, `tests/gestures.test.js`, `tests/view-clock.test.js` |
| Read controls, list, search UI | `src/app.js`, `src/admin.js`, `src/library-list.js`, `src/window.js` | `tests/reader-batch-ux.mjs`, `tests/admin.test.js` |
| Chat UI | `src/chat.js`, `src/index.html`, chat rules in `src/style.css` | `tests/reader-batch-ux.mjs` |
| Membership, removal, ranking | `backend/app/collections.py`, `discovery.py`, `library.py`, `api.py`, migration `005_collections.sql` | `backend/tests/test_reader_batch.py`, `test_search.py`, `test_service.py` |
| Chat delivery, auth, callbacks | `backend/app/chat.py`, `main.py`, `tools.py`, migration `006_chat.sql` | `backend/tests/test_reader_batch.py`, `test_mcp.py` |
| Author discovery and previews | `backend/app/authors.py`, `previews.py`, `medium.py`, `scraper.py` | `backend/tests/test_chat_followups.py`, scraper fixtures and the live author eval |
| Live evidence and fixtures | `backend/app/eval_support.py`, `backend/scripts/{eval_user,chat_latency,reader_evals}.py`, `docs/VERIFICATION.md` | Fake-user REST, signed webhook, scoped MCP and callbacks |

## Callback regressions

From the repository root, run the raw HTTP, repeat-reply, database vector and preview regressions.

    cd backend && uv run pytest -q tests/test_chat_followups.py

Callbacks accept a top-level JSON object with `Content-Type: application/json`. Use the chat and message UUIDs from the webhook. Their full decimal integer values are also accepted. Callback text can be sent as `text`, `reply` or `message`. Stage names ignore case. The server logs a fixed validation reason for a callback 422, without logging the body or authorization header. A second successful reply POST returns `already_replied:true` and leaves the original reply and cards intact.

To find callback validation warnings in Railway, run `railway logs --service backend --lines 30 --filter '"Chat callback rejected"'`. For an author run, filter on its message ID and look for successful `discover_author_articles` and `display_articles_in_chat` entries. The entries record tool names and the message ID.
