# Railway deployment

These are preparation instructions for a later, authorized deployment. No Railway project, database, domain or credentials were created during Phase 2. Start from the repository root in an authenticated Railway CLI session. Keep shell tracing off. The commands use the [Railway CLI](https://docs.railway.com/cli/init) and a linked production environment.

```sh
set +x
railway init --name medium-that-isnt-slop
railway add --service backend
```

## Preferred database

Use the [pgvector image](https://github.com/pgvector/pgvector#docker) and a persistent volume. Create an empty service first so the data directory and credentials are ready when Postgres starts. Use a fresh database-only password. The pipeline sends generated hexadecimal bytes straight to Railway's [variable input](https://docs.railway.com/cli/variable).

```sh
railway add --service db
railway service db
railway volume add --mount-path /var/lib/postgresql/data
railway variable set --service db --skip-deploys POSTGRES_USER=mtis POSTGRES_DB=mtis PGDATA=/var/lib/postgresql/data/pgdata
openssl rand -hex 32 | tr -d '\n' | railway variable set --service db --skip-deploys POSTGRES_PASSWORD --stdin
railway service source connect --image pgvector/pgvector:pg17 --service db
railway service status --all
railway variable set --service backend --skip-deploys 'DATABASE_URL=postgresql://mtis:${{db.POSTGRES_PASSWORD}}@${{db.RAILWAY_PRIVATE_DOMAIN}}:5432/mtis'
```

Keep port 5432 private. The shell quotes preserve Railway's [variable references](https://docs.railway.com/variables) for expansion inside Railway. Wait for the database to start before deploying the API. The image connects through [service source](https://docs.railway.com/cli/service) and the [volume](https://docs.railway.com/cli/volume) holds the cluster between deployments.

## Managed Postgres alternative

Choose this option instead of the preceding database block if the managed image supports pgvector. The example assumes Railway names the service `Postgres`. Use its actual name in the reference if different.

```sh
railway add --database postgres
railway variable set --service backend --skip-deploys 'DATABASE_URL=${{Postgres.DATABASE_URL}}'
```

In that database's SQL console, verify that `SELECT default_version FROM pg_available_extensions WHERE name='vector'` returns a row. Use a version with HNSW support (0.5.0 or later) and an account permitted to create the extension. If it is absent, use the dedicated image above. Retain any existing data and take a backup before moving a populated library. See [Railway Postgres](https://docs.railway.com/databases/postgresql).

## Backend

Create a [public domain](https://docs.railway.com/cli/domain) for the backend and configure it with Railway's own domain variable. The [upload](https://docs.railway.com/cli/up) uses `backend/` as the archive root so the service sees the Dockerfile and `railway.json`. The shell reads the existing secret by path. Avoid dumping the service environment or putting literal credentials in CLI arguments.

```sh
railway service backend
railway domain --service backend --port 8787
railway variable set --service backend --skip-deploys PORT=8787 GROKBOT_WEBHOOK_URL= 'PUBLIC_BASE_URL=https://${{RAILWAY_PUBLIC_DOMAIN}}'
tr -d '\r\n' < "$HOME/.config/medium-that-isnt-slop/shared-secret" | railway variable set --service backend --skip-deploys SHARED_SECRET --stdin
railway up backend --path-as-root --service backend
railway service status --all
railway domain list --service backend
```

The Dockerfile installs the locked Python 3.12 dependencies, downloads the default BGE model at build time and runs a second inference offline as the runtime user. A different model requires a rebuild with matching cached weights and 384 output dimensions. Uvicorn listens on `$PORT`. The health check is `/healthz`. Neither the app nor the image contains the secret.

## First launch

The first successful registration owns a fresh library. Reserve that registration for the intended phone as soon as the service is available. Set the HTTPS domain in Profile > Server. A different origin uses separate local credentials. A fresh server starts empty. To populate it, run `python -m scripts.seed` from the service working directory in a Railway shell with the backend environment. This imports public URLs and initializes a zero target. It leaves the local database and reading history on the Mac.

Replace the sample host before checking the deployment.

```sh
BASE_URL=https://your-generated-domain.up.railway.app
curl --fail --silent --show-error "$BASE_URL/healthz"
make mcp-smoke BASE_URL="$BASE_URL"
```

The smoke command intentionally writes articles, a tag and recommendations. See [the MCP guide](MCP.md). Leave the webhook URL empty until the receiving endpoint is ready to validate the `X-MTIS-Signature: t=...,v1=...` HMAC (see MCP.md). Webhooks carry no bearer.

## Live deployment (December 26, 2026)

Deployed with Railway CLI 4.11.1 to project `medium-that-isnt-slop` (https://railway.com/project/38c8a4b6-b672-4394-a9fa-bc9d2e35aaed), environment production.

- `db`: image `pgvector/pgvector:pg17`, volume `db-volume` at /var/lib/postgresql/data, PGDATA in a subfolder. Its password lives only in Railway and in ~/.config/medium-that-isnt-slop/railway-db-password (mode 600) on Henry's Mac. Private networking only.
- `backend`: Dockerfile build from backend/, public domain https://backend-production-cbc05716.up.railway.app (port 8787). MCP at /mcp. Variables: DATABASE_URL (references db), PORT, PUBLIC_BASE_URL (`https://${{RAILWAY_PUBLIC_DOMAIN}}`), SHARED_SECRET, GROKBOT_WEBHOOK_URL (unset = disabled), `GOOGLE_IOS_CLIENT_ID` (optional), `OWNER_EMAIL` (required for Google owner linking; leave unset to disable owner privileges via Google sign-in).
- Seeded through MCP with `uv run python -m scripts.seed_remote <BASE_URL>` (39 articles from seed_urls.txt), then `make mcp-smoke BASE_URL=...` passed.
- The app's default server is the Railway URL (src/config.js). The simulator still uses http://127.0.0.1:8787. Profile > Server overrides it for local development.

CLI 4.11.1 differences from the commands above: the subcommand is `railway variables --set K=V` (not `variable set`, no `--stdin`); `railway add --service db --image IMAGE --variables K=V` creates an image service in one step; `railway service status --all` does not exist (use `railway deployment list --service NAME`); `railway up --ci` may fail to stream build logs even when the build succeeds, so check `railway logs --service NAME --build` and the deployment list.

Webhook: enabled December 27, 2026 with `railway variables --service backend --set GROKBOT_WEBHOOK_URL=<Grok Bot routine webhook URL>` (setting a variable redeploys). Requests are signed with `X-MTIS-Signature: t=<unix seconds>,v1=<hex HMAC-SHA256(SHARED_SECRET, "<t>.<raw body>")>` and send no Authorization header. Set it to an empty value to disable.

## Reader chat deployment

Push the tested release to `main` to trigger the linked backend deployment. Configure `GROKBOT_CHAT_WEBHOOK_URL` and `GROKBOT_CHAT_WEBHOOK_SECRET` before pushing. With Railway CLI 4.11.1, use `railway variables --service backend --skip-deploys --set` from a script that reads the secret file and suppresses CLI output. Keep the dedicated chat secret separate from `SHARED_SECRET`.

Check `railway deployment list --service backend` and the production `/healthz`. Use the fake-user commands in [QA](QA.md) against production. The legacy MCP smoke script writes shared data.
