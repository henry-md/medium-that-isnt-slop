import re
from .db import db, one, all_rows
from .embeddings import embed
from .scraper import prepare, canonical

CARD = "a.id,a.title,a.url,a.source_domain,a.author,a.image_url,a.published_at,a.reading_minutes,a.word_count,a.tag_status"
TAGS = """ARRAY(SELECT t.slug FROM article_tags x JOIN tags t ON x.tag_id=t.id
        WHERE x.article_id=a.id ORDER BY t.slug) AS tags"""


def require(row):
    if row is None:
        raise LookupError("Record not found")
    return row


def check_limit(n):
    if not 1 <= n <= 100:
        raise ValueError("Limit must be between 1 and 100")
    return n


def tag_ids(c, slugs):
    if len(set(slugs)) != len(slugs):
        raise ValueError("Duplicate tag")
    ids = {
        r["slug"]: r["id"]
        for r in all_rows(c, "SELECT slug,id FROM tags WHERE slug=ANY(%s)", (slugs,))
    }
    if len(ids) != len(slugs):
        raise ValueError("Unknown tag")
    return ids


def assign(c, article_id, slugs, confidence=None):
    if not 1 <= len(slugs) <= 3 or (confidence is not None and not 0 <= confidence <= 1):
        raise ValueError("Use 1 to 3 tags and a confidence between 0 and 1")
    ids = tag_ids(c, slugs)
    require(
        one(c, "UPDATE articles SET tag_status='tagged' WHERE id=%s RETURNING id", (article_id,))
    )
    c.execute("DELETE FROM article_tags WHERE article_id=%s", (article_id,))
    for tid in ids.values():
        c.execute(
            "INSERT INTO article_tags VALUES (%s,%s,%s,'agent')", (article_id, tid, confidence)
        )
    c.execute(
        """UPDATE tag_backfill_queue SET status=CASE WHEN tag_id=ANY(%s) THEN 'done' ELSE 'skipped' END,
              resolved_at=now() WHERE article_id=%s AND status='pending'""",
        (list(ids.values()), article_id),
    )
    return {"article_id": article_id, "tags": slugs}


def set_article_tags(article_id, tags, confidence=None):
    with db() as c:
        return assign(c, article_id, tags, confidence)


def summary(c, url, created=False):
    return one(
        c,
        f"SELECT a.id article_id,a.title,a.word_count,{TAGS},%s::boolean created FROM articles a WHERE a.url=%s",
        (created, url),
    )


def add_article(url, *, tags=None, added_by="agent", **content):
    key = canonical(url)
    with db() as c:
        if result := summary(c, key):
            return result
    a = prepare(url, **content)
    vec = embed(
        a["title"] + "\n" + a["excerpt"] + "\n" + " ".join(a["content_text"].split()[:1500])
    )
    with db() as c:
        c.execute("SELECT pg_advisory_xact_lock_shared(578788)")
        row = one(
            c,
            """INSERT INTO articles(url,source_domain,title,author,published_at,image_url,excerpt,content_html,
                  content_text,word_count,reading_minutes,embedding,added_by)
                  VALUES (%(url)s,%(source_domain)s,%(title)s,%(author)s,%(published_at)s,%(image_url)s,%(excerpt)s,
                  %(content_html)s,%(content_text)s,%(word_count)s,%(reading_minutes)s,%(embedding)s,%(added_by)s)
                  ON CONFLICT(url) DO NOTHING RETURNING id""",
            {**a, "embedding": vec, "added_by": added_by},
        )
        if row:
            aid = row["id"]
            if tags:
                assign(c, aid, tags)
            else:
                c.execute(
                    """WITH ranked AS (SELECT id,1-(embedding <=> %s) sim FROM tags ORDER BY sim DESC,id LIMIT 3)
                INSERT INTO article_tags SELECT %s,id,sim,'embedding' FROM ranked
                WHERE sim>=(SELECT max(sim)-0.055 FROM ranked)""",
                    (vec, aid),
                )
                c.execute("UPDATE articles SET tag_status='needs_review' WHERE id=%s", (aid,))
        return summary(c, key, bool(row))


