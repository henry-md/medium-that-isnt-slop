import asyncio

import pytest

from app import authors, chat, collections, library, scraper
from app.db import all_rows, db
from scripts.mcp_smoke import connect


def mock_download(monkeypatch, pages):
    requested = []

    def download(url, **kwargs):
        requested.append(url)
        if url not in pages:
            raise ValueError("Publisher page unavailable")
        response = pages[url]
        return response if isinstance(response, tuple) else (response, url)

    monkeypatch.setattr(authors, "download", download)
    return requested


def test_atom_autodiscovery_from_redirected_profile(monkeypatch):
    requested = mock_download(
        monkeypatch,
        {
            "https://example.org/profile": (
                b"""<html><head><link rel="alternate stylesheet" type="text/css" href="theme.css">
                    <link rel="Alternate" type="application/atom+xml" href="archive.xml">
                    </head></html>""",
                "https://blog.example.org/writer/",
            ),
            "https://blog.example.org/writer/archive.xml": b"""
                <feed xmlns="http://www.w3.org/2005/Atom" xml:base="/posts/">
                  <entry><title>Compilers &amp; interpreters</title>
                    <link rel="self" href="compiler.xml"/>
                    <link href="compiler"/>
                    <summary type="html">&lt;p&gt;A compiler walkthrough.&lt;/p&gt;</summary>
                    <author><name>Grace Example</name></author>
                  </entry>
                  <entry><title>Guest post</title><link href="guest"/>
                    <author><name>Guest Writer</name></author>
                  </entry>
                </feed>""",
        },
    )

    assert authors.public_candidates("Grace Example", "https://example.org/profile") == [
        (
            "https://blog.example.org/posts/compiler",
            "Compilers & interpreters",
            "A compiler walkthrough.",
        )
    ]
    assert requested == [
        "https://example.org/profile",
        "https://blog.example.org/writer/archive.xml",
    ]


@pytest.mark.parametrize("author", ["Ada Example", "lab.example"])
def test_catalog_finds_rss_by_author_or_source_domain(client, monkeypatch, author):
    with db() as c:
        second_uid = c.execute(
            "INSERT INTO users(device_token_hash) VALUES ('test-only-author-user') RETURNING id"
        ).fetchone()["id"]
    library.add_article(
        "https://lab.example/posts/old",
        uid=second_uid,
        author="Ada Example",
        title="An old catalog article",
        content_text="A compiler walkthrough " * 65,
    )
    requested = mock_download(
        monkeypatch,
        {
            "https://lab.example/": b"""
                <html><head><link rel="alternate" type="application/rss+xml" href="/broken"/></head></html>""",
            "https://lab.example/broken": b"<rss><invalid></rss>",
            "https://lab.example/rss": b"""
                <rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/">
                  <channel><title>Lab notes</title>
                    <item><title>Inside a compiler</title><link>/posts/compiler</link>
                      <dc:creator>Ada Example</dc:creator>
                      <description><![CDATA[<p>A tour of compiler internals.</p>]]></description>
                    </item>
                    <item><title>Guest article</title><link>/posts/guest</link>
                      <dc:creator>Guest Writer</dc:creator>
                    </item>
                  </channel>
                </rss>""",
        },
    )
    rows = authors.discover(1, author, None, 10)
    result = next((row for row in rows if row["url"] == "https://lab.example/posts/compiler"), None)
    assert result == {
        "url": "https://lab.example/posts/compiler",
        "title": "Inside a compiler",
        "author": "Ada Example",
        "excerpt": "A tour of compiler internals.",
        "similarity": 0.0,
    }
    assert all(row["url"] != "https://lab.example/posts/guest" for row in rows)
    assert "https://lab.example/broken" in requested
    assert "https://lab.example/rss" in requested


def test_medium_profile_still_uses_its_rss_feed(monkeypatch):
    requested = mock_download(
        monkeypatch,
        {
            "https://medium.com/feed/@writer": b"""
                <rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/">
                  <channel>
                    <item><title>Writing good tests</title>
                      <link>https://medium.com/@writer/abc</link>
                      <dc:creator>Ada Example</dc:creator>
                    </item>
                    <item><title>Another author's article</title>
                      <link>https://medium.com/@other/def</link>
                      <dc:creator>Other Author</dc:creator>
                    </item>
                  </channel>
                </rss>""",
        },
    )
    assert authors.public_candidates("Ada Example", "https://medium.com/@writer") == [
        ("https://medium.com/@writer/abc", "Writing good tests", "")
    ]
    assert requested == ["https://medium.com/feed/@writer"]


SIMON = "https://simonwillison.net"
SIMON_ATOM = b"""
    <feed xmlns="http://www.w3.org/2005/Atom">
      <link rel="self" href="http://simonwillison.net/atom/everything/"/>
      <author><name>Simon Willison</name></author>
      <entry><title>Mountain landscapes</title>
        <link rel="alternate" href="/2026/Dec/1/mountains/"/>
      </entry>
      <entry><title>Notes on SQLite</title>
        <link rel="alternate" href="/2026/Dec/2/sqlite/"/>
        <summary type="html">&lt;p&gt;SQLite indexes and query plans&lt;/p&gt;</summary>
      </entry>
      <entry><title>Duplicate SQLite link</title>
        <link rel="alternate" href="/2026/Dec/2/sqlite?utm_source=feed"/>
      </entry>
      <entry><title>Already in the collection</title>
        <link rel="alternate" href="https://www.simonwillison.net/2026/Dec/3/saved/?utm_source=feed#notes"/>
      </entry>
      <entry><title>Removed item in the feed</title>
        <link rel="alternate" href="/2026/Dec/4/removed/?utm_source=feed"/>
      </entry>
      <entry><title>Redirect alias to the removed item</title>
        <link rel="alternate" href="/old-removed/"/>
      </entry>
    </feed>"""


def test_simon_mcp_ranks_and_displays_without_changing_library(client, base, monkeypatch):
    saved = library.add_article(
        SIMON + "/2026/Dec/3/saved",
        author="Simon Willison",
        title="SQLite indexes and query plans",
        content_text="SQLite indexes and query plans " * 40,
    )["article_id"]
    removed = library.add_article(
        SIMON + "/2026/Dec/4/removed",
        author="Simon Willison",
        title="Vegetables",
        content_text="Vegetables " * 160,
    )["article_id"]
    assert client.put(f"/api/articles/{saved}/reaction", json={"value": 1}).is_success
    assert collections.remove(1, [removed])["article_count"] == 1
    with db() as c:
        library.save_alias(c, SIMON + "/old-removed", removed)

    def snapshot():
        with db() as c:
            return [
                all_rows(c, "SELECT id,url FROM articles ORDER BY id"),
                all_rows(c, "SELECT * FROM user_articles ORDER BY user_id,article_id"),
                all_rows(c, "SELECT * FROM article_url_aliases ORDER BY url"),
            ]

    before = snapshot()
    requested = mock_download(
        monkeypatch,
        {
            SIMON
            + "/": b'<html><head><link rel="alternate" type="application/atom+xml" href="/atom/everything/"></head></html>',
            SIMON + "/atom/everything/": SIMON_ATOM,
        },
    )

    def preview(url, **kwargs):
        previews = {
            SIMON + "/2026/Dec/2/sqlite": b"<title>Notes on SQLite</title>",
            SIMON + "/2026/Dec/1/mountains": b"<title>Mountain landscapes</title>",
        }
        return previews[url], url

    monkeypatch.setattr(scraper, "download", preview)
    row, payload = chat.accept_message(
        1, chat.Message(text="Do you think I'd like other work from Simon Willison?")
    )

    async def run():
        async with connect(base, payload["mcp_token"]) as (call, _):
            result = await call("discover_author_articles", author="Simon Willison")
            urls = [SIMON + "/2026/Dec/2/sqlite", SIMON + "/2026/Dec/1/mountains"]
            assert [r["url"] for r in result] == urls
            assert result[0]["similarity"] > result[1]["similarity"]
            cards = (await call("display_articles_in_chat", urls=urls))["cards"]
            assert [(card["id"], card["url"], card["title"]) for card in cards] == [
                (None, urls[0], "Notes on SQLite"),
                (None, urls[1], "Mountain landscapes"),
            ]
            return cards

    cards = asyncio.run(run())
    response = client.get("/api/chat/messages", params={"message_id": row["message_id"]})
    assert response.json()["messages"][0]["cards"] == cards
    assert SIMON + "/atom/everything/" in requested
    assert snapshot() == before


@pytest.mark.parametrize(
    ("author", "url"),
    [("Simon Willison", None), (None, SIMON), (None, SIMON + "/atom/everything/")],
)
def test_simon_name_or_url_without_a_catalog_match(client, monkeypatch, author, url):
    mock_download(monkeypatch, {SIMON + "/atom/everything/": SIMON_ATOM})
    rows = authors.discover(1, author, url, 10)
    assert any(row["url"] == SIMON + "/2026/Dec/2/sqlite" for row in rows)
