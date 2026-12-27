# Not Slop

A private iPhone reader for long articles. Swipe left for the next pick and right to go back. Use Title list to browse by title, or tap + to add a URL. Chat can suggest articles or help organize your library. Use the pen to highlight a sentence, or select text and tap Highlight.

The Capacitor app lives at the repo root. The Python service in [backend](backend) stores articles and reading history in Postgres. It runs BGE locally. Grok can use the same library over authenticated HTTP.

## Local development

Use Node, npm, uv, Python 3.12 and Postgres with pgvector installed. Create the two databases once if missing. Keep the existing bearer secret in `~/.config/medium-that-isnt-slop/shared-secret` with mode 600. Never add it to the mobile build.

```sh
npm ci
createdb mtis
createdb mtis_test
make seed
make dev
```

On Henry's Mac the databases already exist. Visit `/healthz` on port 8787 to check for a running service before starting a second copy. The development server binds to all interfaces. Use a trusted LAN. The iPhone defaults to `http://192.168.1.171:8787` and the simulator uses loopback. Change the address under Profile > Server, or on the pairing and offline screens.

```sh
make test
install-on-phone medium-that-isnt-slop
test-on-phone medium-that-isnt-slop
test-ios-app medium-that-isnt-slop
make benchmark
```

Launch the owner's device first. The first registration creates the administrator. Pair other devices with a code from Profile. Tests and the 10,000-row simulator benchmark reset the disposable `mtis_test` database. Run them separately. After a device registers, `make mcp-smoke` exercises the agent workflow against the live library and changes its data. See [MCP](docs/MCP.md) before running it.

## Reference

Raising the admin target POSTs a `target_raised` event to `GROKBOT_WEBHOOK_URL`, signed with `X-MTIS-Signature: t=<unix seconds>,v1=<hex HMAC-SHA256(secret, "<t>.<raw body>")>` (no Authorization header). The MCP at `/mcp` takes the same secret as a bearer token. Details in [MCP and webhook](docs/MCP.md).

[Architecture](docs/ARCHITECTURE.md) · [REST](docs/API.md) · [MCP and webhook](docs/MCP.md) · [Decisions](docs/DECISIONS.md) · [Railway](docs/DEPLOY.md) · [Verification](docs/VERIFICATION.md) · [QA handoff](docs/QA.md)
