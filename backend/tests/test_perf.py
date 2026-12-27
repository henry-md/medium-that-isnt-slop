"""Performance contracts: lean payloads, gzip, indexes, and lean /next queue lookups."""

import gzip
import json
from urllib.request import Request, urlopen

from app import discovery, library
from app.db import db, one
from app.tools import Pick


def test_article_payload_omits_content_text(client, fixture_url):
    aid = client.post("/api/admin/articles", json={"url": fixture_url}).json()["article_id"]
    data = client.get(f"/api/articles/{aid}").json()
    assert "content_html" in data and "content_text" not in data
    assert data["highlights"] == [] and "reaction" in data
    with db() as c:
        assert one(c, "SELECT length(content_text) n FROM articles WHERE id=%s", (aid,))["n"] > 150


def test_next_payload_and_gzip(client, base, fixture_url):
    aid = client.post("/api/admin/articles", json={"url": fixture_url}).json()["article_id"]
    discovery.push(1, [Pick(article_id=aid, reason="fast")], True)
    body = client.get("/api/next").json()
    assert body["id"] == aid and "content_html" in body and "content_text" not in body
    assert body["reason"].startswith("Picked by Grok")
    with db() as c:
        lengths = one(
            c,
            "SELECT length(content_html) h, length(content_text) t FROM articles WHERE id=%s",
            (aid,),
        )
    slim = len(json.dumps(body).encode())
    assert slim < lengths["h"] + lengths["t"]
    assert len(gzip.compress(json.dumps(body).encode())) < slim
    # httpx decodes gzip; use urllib to assert the wire encoding.
    req = Request(
        base + "/api/articles/" + str(aid),
        headers={
            "Authorization": client.headers["Authorization"],
            "Accept-Encoding": "gzip",
        },
    )
    with urlopen(req) as resp:
        assert resp.headers.get("Content-Encoding") == "gzip"
        wire = resp.read()
    assert wire[:2] == b"\x1f\x8b" and len(wire) < slim


def test_upcoming_cards_false_is_lean(client, fixture_url):
    a = client.post("/api/admin/articles", json={"url": fixture_url}).json()
    rows = discovery.upcoming(1, consume=False, cards=False)
    assert rows and set(rows[0]) <= {"id", "reason"}
    assert "title" not in rows[0]
    full = discovery.upcoming(1, consume=False, cards=True)
    assert "title" in full[0] and full[0]["id"] == a["article_id"]


def test_perf_indexes_exist(client):
    with db() as c:
        names = {r["indexname"] for r in c.execute("SELECT indexname FROM pg_indexes").fetchall()}
    for name in (
        "queue_order",
        "articles_domain",
        "reactions_by_user_value",
        "highlights_by_article",
    ):
        assert name in names


def test_detail_include_text(client, fixture_url):
    aid = client.post("/api/admin/articles", json={"url": fixture_url}).json()["article_id"]
    lean = library.detail(aid, True, 1)
    rich = library.detail(aid, True, 1, include_text=True)
    assert "content_text" not in lean and "content_text" in rich
    assert lean["content_html"] == rich["content_html"]
