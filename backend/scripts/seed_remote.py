"""Seed a deployed backend through its MCP add_articles_bulk tool (server-side scraping).

Usage: uv run python -m scripts.seed_remote https://<domain> [--secret-file PATH]
"""
import argparse
import asyncio
from pathlib import Path

from scripts.mcp_smoke import connect
from app.config import DEFAULT_SECRET, ROOT


async def main(base, key):
    urls = [u.strip() for u in (ROOT / "seed_urls.txt").read_text().splitlines() if u.strip()]
    async with connect(base.rstrip("/"), key) as (call, _http):
        ok = 0
        for i in range(0, len(urls), 10):
            results = await call("add_articles_bulk", urls=urls[i : i + 10])
            for r in results:
                good = isinstance(r, dict) and r.get("article_id")
                ok += bool(good)
                print("ok " if good else "ERR", (r.get("title") if good else r) if isinstance(r, dict) else r, flush=True)
        status = await call("get_status")
        print("added_or_existing:", ok, "status:", status)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("base")
    p.add_argument("--secret-file", default=str(DEFAULT_SECRET))
    a = p.parse_args()
    asyncio.run(main(a.base, Path(a.secret_file).expanduser().read_text().strip()))
