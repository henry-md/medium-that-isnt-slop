"""Semantic search and embedding edge cases."""

import os

import numpy as np
import pytest

from app import library
from app.db import db, one
from app.embeddings import QUERY_PREFIX, embed


def test_embed_strips_and_normalizes(monkeypatch):
    monkeypatch.setenv("EMBED_FAKE", "1")
    a = embed("  Hello world  ")
    b = embed("Hello world")
    assert a.shape == (384,) and np.allclose(a, b)
    assert np.isclose(np.linalg.norm(a), 1.0)
    q = embed("Hello world", query=True)
    assert not np.allclose(a, q)
    assert QUERY_PREFIX.startswith("Represent this sentence")


def test_search_empty_and_whitespace(client):
    assert client.get("/api/search?q=").status_code == 422
    assert client.get("/api/search?q=%20").json()["detail"] == "Enter a search term"
    with pytest.raises(ValueError, match="search term"):
        library.search("   ")
    with pytest.raises(ValueError, match="search term"):
        library.search("")


def test_search_relevance_and_exclude(client):
    library.add_article(
        "https://example.org/net",
        title="DNS resolvers and TCP networking",
        content_text=("networking DNS TCP resolver " * 80),
        tags=["networking"],
    )
    library.add_article(
        "https://example.org/bake",
        title="Sourdough bread baking",
        content_text=("baking bread oven flour yeast " * 80),
        tags=["culture"],
    )
    net = client.get("/api/search", params={"q": "DNS networking", "limit": 5}).json()
    assert net[0]["title"].startswith("DNS")
    assert net[0]["similarity"] > 0.5
    bake = client.get("/api/search", params={"q": "sourdough baking", "limit": 5}).json()
    assert bake[0]["title"].startswith("Sourdough")
    assert net[0]["id"] != bake[0]["id"]

    aid = net[0]["id"]
    client.post(f"/api/articles/{aid}/view", json={})
    # REST search still includes viewed stories.
    assert client.get("/api/search", params={"q": "DNS networking"}).json()[0]["id"] == aid
    # MCP-style exclude must still fill LIMIT from remaining matches (not underfill via HNSW).
    with db() as c:
        uid = one(c, "SELECT id FROM users ORDER BY id LIMIT 1")["id"]
    for i in range(40):
        library.add_article(
            f"https://example.org/net/{i}",
            title=f"networking DNS TCP {i}",
            content_text=("networking DNS TCP " * 80),
            tags=["networking"],
        )
    with db() as c:
        rows = c.execute(
            "SELECT id FROM articles WHERE title LIKE 'networking DNS%%' OR title LIKE 'DNS%%' ORDER BY id"
        ).fetchall()
        # Leave 12 unviewed networking articles so LIMIT 10 can be filled after filtering.
        for row in rows[:-12]:
            c.execute(
                "INSERT INTO views(user_id,article_id,max_scroll_pct) VALUES (%s,%s,0) ON CONFLICT DO NOTHING",
                (uid, row["id"]),
            )
        viewed = {r["id"] for r in rows[:-12]}
    found = library.search("networking DNS TCP", limit=10, exclude=uid)
    assert len(found) == 10
    assert all(r["id"] not in viewed for r in found)


def test_add_and_rescrape_embed(client, fixture_url):
    created = library.add_article(fixture_url)
    assert created["created"]
    with db() as c:
        row = one(c, "SELECT embedding FROM articles WHERE id=%s", (created["article_id"],))
    vec = np.asarray(row["embedding"].to_list(), dtype=np.float32)
    assert vec.shape == (384,)
    assert np.isclose(np.linalg.norm(vec), 1.0, atol=1e-3)
    again = library.rescrape(created["article_id"])
    assert again["changed"] is False and again["reembedded"] is False


@pytest.mark.real
def test_real_search_prefix_helps(monkeypatch):
    monkeypatch.delenv("EMBED_FAKE", raising=False)
    assert os.getenv("EMBED_FAKE") != "1"
    q = embed("How do computers communicate on the internet?", query=True)
    doc = embed("Internet networking DNS TCP IP protocols and routing")
    other = embed("Chocolate cake recipes and oven temperatures")
    assert q @ doc > q @ other
