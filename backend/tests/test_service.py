import hashlib
import hmac
import json
import re
import time

import numpy as np
import pytest

from app import discovery, library, scraper, webhooks
from app.config import secret
from app.db import db, one
from app.embeddings import embed
from app.tools import Pick
from scripts.webhook_listener import verified


@pytest.mark.real
def test_real_bge(monkeypatch):
    monkeypatch.delenv("EMBED_FAKE", raising=False)
    q = embed("How do computers communicate?", query=True)
    assert q.shape == (384,) and np.isclose(np.linalg.norm(q), 1)
    assert q @ embed("Internet networking and TCP protocols") > q @ embed("Baking bread in an oven")


def test_auth(client):
    assert client.get("/healthz", headers={"Authorization": ""}).is_success
    assert client.get("/api/me", headers={"Authorization": ""}).status_code == 401
    assert client.get(
        "/api/me", headers={"Authorization": "Bearer " + secret(), "X-User-Id": "1"}
    ).json()["is_admin"]
    assert client.post("/api/auth/register", json={}).status_code == 409
    code = client.post("/api/auth/pairing-code").json()
    paired = client.post("/api/auth/register", json={"pairing_code": code["pairing_code"]}).json()
    assert paired["user_id"] == 1
    assert client.get(
        "/api/me", headers={"Authorization": "Bearer " + paired["device_token"]}
    ).is_success
    assert (
        client.post("/api/auth/register", json={"pairing_code": code["pairing_code"]}).status_code
        == 401
    )
    code = client.post("/api/auth/pairing-code").json()
    with db() as c:
        c.execute("UPDATE pairing_codes SET expires_at=now()")
        c.execute("INSERT INTO users(device_token_hash) VALUES ('test-only')")
    assert (
        client.post("/api/auth/register", json={"pairing_code": code["pairing_code"]}).status_code
        == 401
    )
    assert (
        client.get(
            "/api/admin/stats", headers={"Authorization": "Bearer " + secret(), "X-User-Id": "2"}
        ).status_code
        == 403
    )
    assert client.get("/api/admin/stats").is_success
    assert client.options(
        "/api/me",
        headers={"Origin": "capacitor://localhost", "Access-Control-Request-Method": "GET"},
    ).is_success


def test_reader(client, fixture_url):
    create = client.post("/api/admin/articles", json={"url": fixture_url}).json()
    aid = create["article_id"]
    path = f"/api/articles/{aid}"
    data = client.get(path).json()
    assert data["image_url"].endswith("/photo.jpg")
    quote = data["content_text"][:30]
    mark = {"quote": quote, "start_offset": 0, "end_offset": 30, "note": "note"}
    assert client.post(path + "/highlights", json={**mark, "quote": "wrong"}).status_code == 422
    saved = client.post(path + "/highlights", json=mark).json()
    assert saved["suffix"] and client.get(path).json()["highlights"] == [saved]
    assert client.put(path + "/reaction", json={"value": 1}).is_success
    assert client.get(path).json()["reaction"] == 1
    assert client.get("/api/me").json()["likes_count"] == 1
    assert client.delete(path + "/reaction").is_success
    assert client.get("/api/me").json()["highlights_count"] == 1
    assert client.delete(f"/api/highlights/{saved['id']}").is_success
    assert client.get(path + "/highlights").json() == []
    client.post(path + "/view", json={"scroll_pct": 40})
    assert client.post(path + "/view", json={"scroll_pct": 30, "opened": False}).json() == {
        "view_count": 1,
        "max_scroll_pct": 40,
    }
    assert client.get("/api/next").json() is None
    assert client.get("/api/recently-viewed").json()[0]["id"] == aid
    assert (
        client.patch(
            "/api/me", json={"preferences_text": "trees", "display_name": "Reader"}
        ).json()["display_name"]
        == "Reader"
    )
    assert client.get("/api/me").json()["preferences_text"] == "trees"
    assert client.get("/api/search?q=trees").json()[0]["id"] == aid


def test_ranking_and_review(client):
    for i, topic in enumerate(["trees", "cities", "biology", "trees", "bridges"], 1):
        library.add_article(
            f"https://example.org/{i}",
            title=topic,
            content_text=(topic + " ") * 200,
            tags=["science", "history", "design"],
        )
    client.put("/api/articles/1/reaction", json={"value": 1})
    client.post("/api/articles/1/view", json={})
    client.put("/api/articles/2/reaction", json={"value": -1})
    assert client.get("/api/feed").json()[0]["id"] == 4
    discovery.push(1, [Pick(article_id=i, reason="pick") for i in (1, 2, 5, 3)], True)
    assert [client.get("/api/next").json()["id"] for _ in range(2)] == [5, 3]
    assert client.get("/api/next?after_article_id=4").json()["id"] != 4
    page = client.get("/api/admin/articles?limit=2").json()
    assert page["next_cursor"] == 4 and "content_text" not in page["items"][0]
    assert client.get("/api/admin/articles?cursor=4").json()["items"][0]["id"] == 3
    response = client.post(
        "/api/admin/tags", json={"slug": "forest", "name": "trees", "description": "trees"}
    )
    assert response.json()["backfill"] == {"queued": 2, "auto_attached": 0}
    with pytest.raises(ValueError):
        library.resolve(library.reviews(5)["backfill"][0]["queue_id"], True)
    for bad in ([], ["ai"] * 2, ["missing"], ["science", "ai", "health", "history"]):
        with pytest.raises(ValueError):
            library.set_article_tags(1, bad)
    library.set_article_tags(1, ["forest"])
    assert discovery.status()["backfill_pending"] == 1


def test_clean():
    assert (
        scraper.canonical("HTTPS://Example.Org:443/a/?utm_source=x&k=2#part")
        == "https://example.org/a?k=2"
    )
    assert scraper.canonical("https://www.Example.org/story/") == "https://example.org/story"
    assert scraper.identity_urls("https://www.example.org/story") == [
        "https://example.org/story",
        "https://www.example.org/story",
    ]
    with pytest.raises(ValueError):
        scraper.download("http://127.0.0.1/")
    with pytest.raises(ValueError):
        scraper.prepare("https://example.org/", title="Test", content_text="Too short")
    with pytest.raises(ValueError, match="bot challenge"):
        scraper.prepare(
            "https://example.org/blocked",
            title="Checking your browser...",
            content_text=("word " * 200),
        )
    clean, _ = scraper.clean(
        '<script>alert(1)</script><img src="/a" onerror="bad"><a href="javascript:bad">go</a>',
        "https://example.org",
    )
    assert "bad" not in clean and "alert" not in clean and 'src="https://example.org/a"' in clean


def test_end_matter_and_authors():
    body = "".join(f"<p>{'science discovery ' * 20}</p>" for _ in range(8))
    aeon = (
        body
        + "<p>To read more on such topics, visit</p><p>Psyche</p>"
        + "<p>, a digital magazine from Aeon that illuminates the human condition.</p>"
    )
    _, plain = scraper.clean(
        aeon,
        "https://aeon.co/essays/x",
        {"title": "Essay", "base": "https://aeon.co/essays/x"},
    )
    assert (
        "science discovery" in plain and "Psyche" not in plain and "digital magazine" not in plain
    )

    owid = (
        body
        + "<p>Cite this work</p>"
        + "<p>Our articles and data visualizations rely on work from many people.</p>"
        + "<p>BibTeX citation</p><p>@article{owid-x}</p>"
        + "<p>Reuse this work freely</p><p>All visualizations, data, and articles produced by Our World in Data are open.</p>"
    )
    _, plain = scraper.clean(
        owid,
        "https://ourworldindata.org/x",
        {"title": "Growth", "base": "https://ourworldindata.org/x"},
    )
    assert "science discovery" in plain
    assert (
        "Cite this work" not in plain and "BibTeX" not in plain and "Reuse this work" not in plain
    )

    blog = (
        body
        + "<p>You can subscribe to my blog in a feed reader or via email.</p><p>More recent articles</p><p>Other post</p>"
    )
    _, plain = scraper.clean(
        blog,
        "https://simonwillison.net/x",
        {"title": "Year", "base": "https://simonwillison.net/x"},
    )
    assert (
        "science discovery" in plain
        and "subscribe to my blog" not in plain
        and "Other post" not in plain
    )

    from lxml import html as lhtml

    tree = lhtml.fromstring(
        """<html><head>
        <script type="application/ld+json">{"@type":"Article","author":{"@type":"Person","name":"Ada Lovelace"}}</script>
        </head><body></body></html>"""
    )
    assert scraper.author_from_html(tree) == "Ada Lovelace"
    byline = lhtml.fromstring(
        """<html><body>
        <a href="/author/a/"><bdi>Yagiz Nizipli</bdi></a>
        <a href="/author/b/"><bdi>James M Snell</bdi></a>
        </body></html>"""
    )
    assert scraper.author_from_html(byline) == "Yagiz Nizipli; James M Snell"
    assert scraper.is_end_matter("Related articles")
    assert scraper.is_end_matter("Cite this work")
    assert not scraper.is_end_matter(
        "Related work in algebraic geometry continues today with new proofs."
    )


def test_prepare_uses_final_url(monkeypatch):
    words = "networking protocols routers packets " * 40

    def fake_scrape(url):
        return dict(
            title="DNS notes",
            author="Julia Evans",
            published_at="2022-02-23",
            image_url="https://jvns.ca/cover.jpg",
            content_html="<p>" + words + "</p>",
            site_name="jvns",
            base="https://jvns.ca/blog/dns/",
        )

    monkeypatch.setattr(scraper, "scrape", fake_scrape)
    article = scraper.prepare("https://www.jvns.ca/blog/dns/?utm_source=x")
    assert article["url"] == "https://jvns.ca/blog/dns"
    assert article["source_domain"] == "jvns.ca"
    assert article["author"] == "Julia Evans"
    assert article["word_count"] >= 150


def test_www_dedup(client):
    text = ("canonical url dedup trees forests " * 40).strip()
    first = library.add_article(
        "https://www.example.org/unique-story",
        title="Unique story",
        content_text=text,
        tags=["science"],
    )
    second = library.add_article(
        "https://example.org/unique-story",
        title="Unique story again",
        content_text=text,
        tags=["science"],
    )
    assert first["article_id"] == second["article_id"] and not second["created"]


def test_rescrape_refreshes_metadata(client, monkeypatch):
    text = ("rescrape metadata refresh body " * 40).strip()
    created = library.add_article(
        "https://example.org/rescrape-me",
        title="Old title",
        author="Old Author",
        content_text=text,
        image_url="https://example.org/old.jpg",
        tags=["science"],
    )
    aid = created["article_id"]

    def fake_prepare(url, **provided):
        return dict(
            url="https://example.org/rescrape-me",
            source_domain="example.org",
            title="New title",
            author="New Author",
            published_at=None,
            image_url="https://example.org/new.jpg",
            excerpt="New excerpt from cleaner body…",
            content_html="<p>" + text + " extra</p>",
            content_text=text + " extra",
            word_count=len((text + " extra").split()),
            reading_minutes=2,
        )

    monkeypatch.setattr(library, "prepare", fake_prepare)
    result = library.rescrape(aid)
    assert result["changed"] and result["reembedded"]
    detail = library.detail(aid, include_content=True)
    assert detail["title"] == "New title"
    assert detail["author"] == "New Author"
    assert detail["image_url"] == "https://example.org/new.jpg"
    assert detail["content_text"].endswith("extra")


def test_webhook(client, monkeypatch):
    path = "/api/admin/target"
    assert client.put(path, json={"target_count": 5}).json()["webhook"] == "skipped"
    assert client.get("/api/admin/stats").json()["last_webhook_delivery"]["error"] == "skipped"
    assert client.put(path, json={"target_count": 4}).json()["webhook"] == "unchanged"
    monkeypatch.setenv("GROKBOT_WEBHOOK_URL", "http://localhost:8790")
    attempts = []

    def fake(url, content, headers, timeout, **kwargs):
        import httpx

        assert timeout == 10
        assert verified(headers, content, secret())
        assert "Authorization" not in headers
        assert headers["Content-Type"] == "application/json"
        assert headers["X-MTIS-Event"] == "target_raised" and headers["X-MTIS-Delivery"]
        m = re.fullmatch(r"t=(\d+),v1=([0-9a-f]{64})", headers["X-MTIS-Signature"])
        assert m
        ts = m.group(1)
        expected = hmac.new(
            secret().encode(), ts.encode() + b"." + content, hashlib.sha256
        ).hexdigest()
        assert hmac.compare_digest(m.group(2), expected)
        assert not verified(headers, content + b" ", secret())
        expired = str(int(time.time()) - 310)
        assert not verified(
            {
                **headers,
                "X-MTIS-Signature": webhooks.signature_header(expired, content, secret()),
            },
            content,
            secret(),
        )
        attempts.append(json.loads(content))
        return httpx.Response(204 if len(attempts) == 4 else 500)

    monkeypatch.setattr(webhooks.httpx, "post", fake)
    pause = time.sleep
    monkeypatch.setattr(webhooks.time, "sleep", lambda n: None)
    assert client.put(path, json={"target_count": 7}).json()["webhook"] == "queued"
    for _ in range(100):
        if client.get("/api/admin/stats").json()["last_webhook_delivery"]["ok"]:
            break
        pause(0.02)
    assert (
        len(attempts) == 4 and attempts[0] == attempts[-1] and attempts[0]["previous_target"] == 4
    )
    with db() as c:
        assert one(c, "SELECT count(*) n FROM webhook_deliveries")["n"] == 5


def test_credit_lines():
    html_in = (
        "<p>The new proof shows that two distant realms always match.</p>"
        "<p>Nash Weerasekera for Quanta Magazine</p>"
        "<p>Kristina Armitage/Quanta Magazine</p>"
        "<p>In 1994 Andrew Wiles proved the theorem, building on work for Quanta Magazine readers know well.</p>"
    )
    markup, plain = scraper.clean(html_in, "https://www.quantamagazine.org")
    assert "Weerasekera" not in plain and "Armitage" not in plain
    assert "two distant realms" in plain and "Andrew Wiles" in plain
    assert scraper.is_credit("Olena Shmahalo/Quanta Magazine")
    assert scraper.is_credit("Photo: Jane Doe")
    assert not scraper.is_credit(
        "Mathematicians at Quanta Magazine say the proof is new and surprising to many."
    )
    assert not scraper.is_credit("A tale of numbers that like to turn")


def test_merge_tag(client):
    library.create_tag("dup-x1", "Dup", "Duplicate tag for merge test")
    assert library.merge_tag("dup-x1", "dup-main")["renamed"]
    library.create_tag("dup-x2", "Dup", "Second duplicate for merge test")
    assert library.merge_tag("dup-x2", "dup-main") == {"renamed": False, "merged_into": "dup-main"}
    slugs = [t["slug"] for t in library.list_tags()]
    assert "dup-main" in slugs and "dup-x2" not in slugs and "dup-x1" not in slugs
