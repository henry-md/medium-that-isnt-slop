from app import library
from app.db import TAGS, db
from app.embeddings import embed


def test_story_does_not_enter_psychology_list_or_swipe(client, monkeypatch):
    # Even a perfect topic-vector match is not evidence that a story teaches psychology.
    vector = embed("Psychology: " + TAGS["psychology"])
    monkeypatch.setattr(library, "embed", lambda text: vector)
    essay = library.add_article(
        "https://example.org/memory",
        title="A study of memory",
        content_text="Researchers measured human cognition and recall. " * 40,
    )
    assert essay["tags"] == ["psychology"]
    story = library.add_article(
        "https://qntm.org/hypothesis",
        title="The Hypothesis Hypothesis",
        content_text="The message appeared on every device in the simulation. " * 30,
    )
    library.create_personal_tag(1, None, "Sci Fi")
    library.add_user_article_tag(1, story["article_id"], "Sci Fi")
    for slug, expected in (("psychology", essay), ("sci-fi", story)):
        items = client.get(f"/api/articles?tag={slug}").json()["items"]
        assert [a["id"] for a in items] == [expected["article_id"]]
        assert client.get(f"/api/next?peek=true&tag={slug}").json()["id"] == expected["article_id"]
    with db() as c:
        assert not c.execute(
            "SELECT 1 FROM article_tags WHERE article_id=%s", (story["article_id"],)
        ).fetchone()


def test_fiction_backfill_and_audit(client, monkeypatch):
    from scripts.audit_tags import audit

    vector = embed("Cognition: memory and learning")
    monkeypatch.setattr(library, "embed", lambda text: vector)
    story = library.add_article(
        "https://example.org/fiction/learning",
        title="Perfect recall",
        content_text="The crew remembered the new planet before they arrived. " * 30,
    )
    aid = story["article_id"]
    tag = library.create_tag("cognition", "Cognition", "memory and learning")
    assert tag["backfill"] == {"auto_attached": 0, "queued": 1}
    with db() as c:
        assert not list(audit(c))
        c.execute("INSERT INTO article_tags VALUES (%s,%s,1,'embedding')", (aid, tag["tag"]["id"]))
        (issue,) = audit(c, 1)
        assert issue["article_id"] == aid and issue["tag"] == "cognition"
        assert not list(audit(c, 2))
        c.execute("UPDATE user_articles SET removed_at=now() WHERE article_id=%s", (aid,))
        assert not list(audit(c))


def test_fiction_label_blocks_supplied_topics_but_allows_genre(client):
    import pytest

    library.create_tag("fiction", "Fiction", "Invented stories")
    article = dict(
        url="https://example.org/voyage",
        title="Voyage",
        content_text="A science fiction short story. " + "One day the sea disappeared. " * 40,
    )
    with pytest.raises(ValueError, match="Possible fiction"):
        library.add_article(**article, tags=["psychology"])
    article["content_text"] = "One day the sea disappeared. " * 40
    with pytest.raises(ValueError, match="Possible fiction"):
        library.add_article(**article, tags=["fiction", "psychology"])
    assert library.add_article(**article, tags=["fiction"])["tags"] == ["fiction"]


def test_weak_topic_matches_need_support():
    from app.tag_checks import tag_warning

    article = dict(
        title="Debugging a disk cache",
        source_domain="example.org",
        url="https://example.org/cache",
        excerpt="A decade of cache incidents",
        content_text="Writing stale data back to disk on startup.",
    )
    assert tag_warning(article, "psychology", 0.566)
    assert tag_warning(article, "writing", 0.52)
    assert not tag_warning(article, "psychology", 0.8)
    article["title"] = "Cognitive biases in debugging"
    assert not tag_warning(article, "psychology", 0.566)
