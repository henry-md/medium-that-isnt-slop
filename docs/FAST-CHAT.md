# Reader chat and account setup

The default backend is `webhook`. To enable fast chat, mount a persistent volume at `/data` on the backend service, set `CHAT_BACKEND=codex`, and keep the webhook URL and secret available for signed-out readers. The Docker image includes the official Codex CLI 0.180.0. For local use set `CHAT_CODEX_BIN` to the absolute executable path and `CHAT_CODEX_ROOT` to a new private directory outside your own Codex installation.

Run a single Uvicorn worker on one replica. Each reader gets a private app-server process with its own `CODEX_HOME` under that directory. Processes exit after 20 minutes idle. Treat the volume as a credential store. The app-server handles login and refresh. Never seed it with personal CLI credentials. Setting `CHAT_BACKEND=webhook` switches chat back without removing credentials. To disconnect an account, use Profile before turning the feature off.

In Profile, tap **Sign in with ChatGPT**. Open OpenAI's verification page from the app and enter the code shown in Profile. Enable device code login in ChatGPT's security settings if needed. Return to Profile and look for **Disconnect ChatGPT**. ChatGPT usage counts toward the connected account's limits.

The [app-server protocol](https://developers.openai.com/codex/app-server) and [authentication guide](https://developers.openai.com/codex/auth) describe the device flow. The client uses `account/login/start` with `chatgptDeviceCode`, `account/login/completed`, `account/read`, cancel and logout. The app receives only the verification URL and temporary code. Each turn starts an ephemeral, isolated thread with the last five completed exchanges and the scoped reader tools. The [official protocol README](https://github.com/openai/codex/blob/main/codex-rs/app-server/README.md) describes the experimental API. When upgrading, generate the pinned CLI's types with `codex app-server generate-ts --experimental --out <directory>` and verify that thread/start confirms isolation.

The authenticated POST to `/api/chat/messages` still accepts an idempotency key. While a turn is live, GET `/api/chat/messages/{message_id}/stream` with the same device bearer. Each SSE data line contains a stage, optional progress and a text delta. Clear the draft before a reset. On completion, fetch the persisted reply and cards from the messages endpoint. Only acknowledge a visible final answer. Polling covers old clients, reconnects and webhook replies. A failure after a tool call requires manual review and retry to avoid duplicate changes.

## Google

Set `GOOGLE_IOS_CLIENT_ID` to the public iOS client ID in App/Info.plist to enable the native button. Leave it unset to disable new Google logins. Set `OWNER_EMAIL` to the reserved Google account that may link to the original library admin (user id 1). Leave `OWNER_EMAIL` unset to skip owner linking; Google sign-in then always creates or reuses a non-owner account. The app exchanges the ID token only with the production API. The server verifies Google's signature, issuer, audience, issued and expiry times and verified email. It maps the stable subject to the existing Postgres user. Each other verified subject starts with a separate empty library. Logout revokes that device's session. Pairing and MCP authorization still work independently.

Before deploying migration 008, dump production, restore it in a temporary database, and compare every table. The migration adds an empty mapping table. Existing library records stay in place. Complete a real sign-in test with the allowed test account before expanding access. See [Google's iOS integration guide](https://developers.google.com/identity/sign-in/ios/start-integrating) and [ID token verification](https://developers.google.com/identity/sign-in/ios/backend-auth).

## Regression checks

Run `npm test`, `node tests/reader-batch-ux.mjs` and `node tests/fast-chat-ux.mjs` from the repository root. Run `uv run pytest -q` under backend with the disposable mtis_test database. The test peer in backend/tests emits scripted JSON-RPC events. It exercises the transport, tools and UI without measuring model speed.
