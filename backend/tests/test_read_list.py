from app import discovery, library
from app.db import db
from app.tools import Pick


def test_snippet():
    snippet = library.article_snippet
    assert snippet("<p>Red &amp; <em>blue</em></p><p>Ink.</p>", "Unused") == "Red & blue Ink."
    assert (
        snippet(
            "Open in app\nSubscribe to our newsletter\n![cover](hero.jpg)",
            "# On paper\nBy Kate\nPhoto by Nadia\n4 min read\n> **Read** [this](https://example.org) _first_.",
            "On paper",
            "Kate",
        )
        == "Read this first."
    )
    assert snippet(None, "<script>hidden()</script>\nSign in") == ""
    assert snippet("Published summary", "Different first paragraph") == "Published summary"
    assert snippet("A * B is ~10 for foo_bar.", None) == "A * B is ~10 for foo_bar."
    opening = "The Shore\nBY AMY\nListen to this essay\nLakes are freezing over."
    assert (
        snippet(" ".join(opening.split()), opening, "The Shore", "Amy")
        == "Lakes are freezing over."
    )
    assert (
        snippet("The Shore BY AMY Listen…", opening, "The Shore", "Amy")
        == "Lakes are freezing over."
    )
    assert snippet("", None) == ""
    assert snippet("a" * 220, "") == "a" * 220
    assert snippet(None, "Paper " * 40) == ("Paper " * 36).strip() + "…"
    assert len(snippet("a" * 350, "")) == 220


def test_filtered_library_and_picks(client):
    def add(i, tag, uid=None):
        return library.add_article(
            f"https://example.org/story-{i}",
            title=f"Article {i}",
            content_text="A long afternoon in the studio. " * 60,
            tags=[tag],
            uid=uid,
        )["article_id"]

    older = add(1, "design")
    other = add(2, "networking")
    newer = add(3, "design")
    removed = add(4, "design")
    client.delete(f"/api/articles/{removed}").raise_for_status()

    with db() as c:
        uid = c.execute(
            "INSERT INTO users(device_token_hash) VALUES (md5(random()::text)) RETURNING id"
        ).fetchone()["id"]
    add(5, "design", uid)
    counts = {t["slug"]: t["article_count"] for t in client.get("/api/tags").json()}
    assert counts["design"] == 2 and counts["networking"] == 1
    first = client.get("/api/articles?tag=design&limit=1").json()
    assert first["next_cursor"] == newer
    (card,) = first["items"]
    assert card["id"] == newer and card["snippet"].startswith("A long afternoon")
    assert len(card["snippet"]) <= 220
    assert not {"intro", "summary", "content_text", "content_html", "embedding"} & card.keys()
    rest = client.get(f"/api/articles?tag=design&cursor={newer}").json()
    assert [a["id"] for a in rest["items"]] == [older]
    assert rest["next_cursor"] is None
    assert client.get("/api/articles?tag=absent").json()["items"] == []

    discovery.push(1, [Pick(article_id=i, reason="test") for i in (other, newer)], True)
    assert client.get("/api/next?tag=design").json()["id"] == newer
    assert client.get("/api/next?peek=true").json()["id"] == other
    assert client.get(f"/api/next?tag=design&after_article_id={newer}").json()["id"] == older
    assert (
        client.get(f"/api/next?tag=design&after_article_id={newer}&skip_id={older}").json() is None
    )
    assert client.get("/api/next?tag=absent").json() is None
