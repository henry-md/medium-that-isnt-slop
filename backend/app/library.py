import re
from html import unescape

import nh3

from .collections import TASTE, attach, lock_user, primary_user
from .db import all_rows, db, one
from .embeddings import embed
from .scraper import identity_urls, is_credit, is_end_matter, prepare
from .tag_checks import GENRES, SHARED_GENRE, tag_warning

CARD = "a.id,a.title,a.url,a.source_domain,a.author,a.image_url,a.published_at,a.reading_minutes,a.word_count,a.tag_status,a.paywalled"
VISIBLE_TAG = "(t.owner_user_id IS NULL OR t.owner_user_id={uid})"


def tag_projection(uid=None, *, include_names=True):
    """Tag slugs/names for article a. Shared tags always; a user's own associations only for uid."""
    rows = """SELECT t.slug,t.name FROM article_tags x JOIN tags t ON x.tag_id=t.id
        WHERE x.article_id=a.id AND t.owner_user_id IS NULL"""
    if uid:
        rows += f""" UNION SELECT t.slug,t.name FROM user_article_tags u JOIN tags t ON u.tag_id=t.id
        WHERE u.article_id=a.id AND u.user_id={uid} AND {VISIBLE_TAG.format(uid=uid)}"""
    projection = f"ARRAY(SELECT slug FROM ({rows}) s ORDER BY slug) AS tags"
    if include_names:
        projection += f", ARRAY(SELECT name FROM ({rows}) s ORDER BY slug) AS tag_names"
    return projection


TAGS = tag_projection()
USER_TAGS = tag_projection("%(uid)s")
# Absolute cosine floor for first-pass auto-tagging (relative band still applies above it).
AUTO_TAG_MIN_SIM = 0.45


def require(row):
    if row is None:
        raise LookupError("Record not found")
    return row


def check_limit(n):
    if not 1 <= n <= 100:
        raise ValueError("Limit must be between 1 and 100")
    return n


def normalize_tag_key(value):
    return re.sub(r"[^a-z0-9]+", "", (value or "").casefold())


def tag_ids(c, slugs, uid=None):
    """Resolve slugs visible to uid (shared tags only when uid is None)."""
    if len(set(slugs)) != len(slugs):
        raise ValueError("Duplicate tag")
    ids = {
        r["slug"]: r["id"]
        for r in all_rows(
            c,
            "SELECT slug,id FROM tags t WHERE slug=ANY(%s) AND " + VISIBLE_TAG.format(uid="%s"),
            (slugs, uid),
        )
    }
    if len(ids) != len(slugs):
        raise ValueError("Unknown tag")
    return ids


def near_duplicate_slug(c, slug, name, uid=None):
    """Return an existing slug that collides on normalized name or trivial plural, else None.

    With uid, only tags visible to that user are considered."""
    want_slug, want_name = normalize_tag_key(slug), normalize_tag_key(name)
    rows = (
        all_rows(c, "SELECT slug, name FROM tags")
        if uid is None
        else all_rows(
            c, "SELECT slug, name FROM tags t WHERE " + VISIBLE_TAG.format(uid="%s"), (uid,)
        )
    )
    for row in rows:
        existing_slug, existing_name = (
            normalize_tag_key(row["slug"]),
            normalize_tag_key(row["name"]),
        )
        if want_name and want_name == existing_name:
            return row["slug"]
        if want_slug == existing_slug:
            return row["slug"]
        if want_slug + "s" == existing_slug or existing_slug + "s" == want_slug:
            return row["slug"]
    return None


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
        c.execute("SELECT pg_advisory_xact_lock_shared(578788)")
        return assign(c, article_id, tags, confidence)


def summary(c, url, created=False):
    return one(
        c,
        f"""SELECT a.id article_id,a.title,a.word_count,{TAGS},%(created)s::boolean created FROM articles a
            WHERE a.url=ANY(%(urls)s) OR a.id IN (
                SELECT article_id FROM article_url_aliases WHERE url=ANY(%(urls)s)
            ) ORDER BY a.id LIMIT 1""",
        {"created": created, "urls": identity_urls(url)},
    )


def embedding_text(a):
    return a["title"] + "\n" + a["excerpt"] + "\n" + " ".join(a["content_text"].split()[:1500])


def rescrape(article_id, *, preview_only=False):
    """Re-scrape an article's source and refresh content, metadata and embedding.

    Keeps the id, URL, tags, reactions, views and queue entries. Returns what changed."""
    with db() as c:
        row = require(
            one(
                c,
                """SELECT id,url,content_text,excerpt,title,author,published_at,image_url,paywalled
                   FROM articles WHERE id=%s""",
                (article_id,),
            )
        )
    a = prepare(row["url"])
    a.setdefault("paywalled", False)
    if a.get("preview_unavailable") and row["content_text"]:
        return {
            "article_id": article_id,
            "changed": False,
            "reembedded": False,
            "paywalled": row["paywalled"],
            "preview_unavailable": True,
        }
    if preview_only and not a["paywalled"]:
        return {"article_id": article_id, "paywalled": False, "changed": False}
    text_changed = a["content_text"] != row["content_text"]
    meta_changed = any(
        a[k] != row[k]
        for k in ("title", "author", "published_at", "image_url", "excerpt", "paywalled")
    )
    embed_changed = embedding_text(a) != embedding_text(
        {
            **row,
            "content_text": row["content_text"],
            "excerpt": row["excerpt"],
            "title": row["title"],
        }
    )
    if not text_changed and not meta_changed and not embed_changed:
        return {
            "article_id": article_id,
            "changed": False,
            "reembedded": False,
            "paywalled": a["paywalled"],
        }
    vec = embed(embedding_text(a)) if embed_changed else None
    with db() as c:
        c.execute(
            """UPDATE articles SET title=%(title)s, author=%(author)s, published_at=%(published_at)s,
               image_url=%(image_url)s, paywalled=%(paywalled)s, content_html=%(content_html)s, content_text=%(content_text)s,
               excerpt=%(excerpt)s, word_count=%(word_count)s, reading_minutes=%(reading_minutes)s,
               embedding=coalesce(%(embedding)s, embedding), scraped_at=now() WHERE id=%(id)s""",
            {**a, "embedding": vec, "id": article_id},
        )
    return {
        "article_id": article_id,
        "changed": text_changed or meta_changed,
        "reembedded": vec is not None,
        "paywalled": a["paywalled"],
    }


def ids_for_domain(domain):
    with db() as c:
        return all_rows(c, "SELECT id FROM articles WHERE source_domain=%s ORDER BY id", (domain,))


def delete_articles(ids):
    """Delete articles; tag links, queue entries, reactions, highlights and views cascade."""
    with db() as c:
        rows = c.execute(
            "DELETE FROM articles WHERE id = ANY(%s) RETURNING id,title", (list(ids),)
        ).fetchall()
    return [dict(r) if not isinstance(r, tuple) else {"id": r[0], "title": r[1]} for r in rows]


def merge_tag(src, dst, name=None):
    """Merge tag slug src into dst (re-pointing article and liked tags). Renames src if dst is absent."""
    with db() as c:
        s_row = require(
            one(c, "SELECT id FROM tags WHERE slug=%s AND owner_user_id IS NULL", (src,))
        )
        d_row = one(c, "SELECT id FROM tags WHERE slug=%s AND owner_user_id IS NULL", (dst,))
        if not d_row:
            c.execute(
                "UPDATE tags SET slug=%s, name=coalesce(%s,name) WHERE id=%s",
                (dst, name, s_row["id"]),
            )
            return {"renamed": True, "slug": dst}
        sid, did = s_row["id"], d_row["id"]
        if sid == did:
            return {"renamed": False, "merged_into": dst}
        c.execute(
            """INSERT INTO article_tags(article_id,tag_id,confidence,source)
               SELECT article_id,%s,confidence,source FROM article_tags WHERE tag_id=%s
               ON CONFLICT DO NOTHING""",
            (did, sid),
        )
        c.execute(
            """INSERT INTO user_liked_tags(user_id,tag_id,weight,reason,updated_at)
               SELECT user_id,%s,weight,reason,updated_at FROM user_liked_tags WHERE tag_id=%s
               ON CONFLICT DO NOTHING""",
            (did, sid),
        )
        # Drop source queue rows that would violate UNIQUE(tag_id, article_id) after remap.
        # Prefer keeping the destination row; bump its similarity when the source scored higher.
        c.execute(
            """UPDATE tag_backfill_queue AS dst SET similarity=GREATEST(dst.similarity, src.similarity)
               FROM tag_backfill_queue AS src
               WHERE src.tag_id=%s AND dst.tag_id=%s AND src.article_id=dst.article_id""",
            (sid, did),
        )
        c.execute(
            """DELETE FROM tag_backfill_queue AS src
               WHERE src.tag_id=%s AND EXISTS (
                 SELECT 1 FROM tag_backfill_queue dst
                 WHERE dst.tag_id=%s AND dst.article_id=src.article_id)""",
            (sid, did),
        )
        c.execute("UPDATE tag_backfill_queue SET tag_id=%s WHERE tag_id=%s", (did, sid))
        c.execute("DELETE FROM tags WHERE id=%s", (sid,))
        return {"renamed": False, "merged_into": dst}


def add_article(url, *, tags=None, added_by="agent", uid=None, **content):
    with db() as c:
        uid = uid if uid is not None else primary_user(c)
        if result := summary(c, url):
            if uid is not None:
                lock_user(c, uid)
            return attach(c, uid, result, added_by)
    a = prepare(url, **content)
    vec = embed(embedding_text(a))
    with db() as c:
        c.execute("SELECT pg_advisory_xact_lock_shared(578788)")
        if uid is not None:
            lock_user(c, uid)
        if result := summary(c, a["url"]):
            save_alias(c, url, result["article_id"])
            return attach(c, uid, result, added_by)
        row = one(
            c,
            """INSERT INTO articles(url,source_domain,title,author,published_at,image_url,excerpt,content_html,
                  content_text,word_count,reading_minutes,embedding,added_by,paywalled)
                  VALUES (%(url)s,%(source_domain)s,%(title)s,%(author)s,%(published_at)s,%(image_url)s,%(excerpt)s,
                  %(content_html)s,%(content_text)s,%(word_count)s,%(reading_minutes)s,%(embedding)s,%(added_by)s,%(paywalled)s)
                  ON CONFLICT(url) DO NOTHING RETURNING id""",
            {"paywalled": False, **a, "embedding": vec, "added_by": added_by},
        )
        if row:
            aid = row["id"]
            if tags:
                proposed = dict(a, has_genre=bool(GENRES.intersection(tags)))
                for slug in tags:
                    if warning := tag_warning(proposed, slug):
                        raise ValueError(f"{slug}: {warning} Import without tags for review.")
                assign(c, aid, tags)
            else:
                candidates = all_rows(
                    c,
                    """WITH ranked AS (
                         SELECT id,slug,1-(embedding <=> %s) sim FROM tags WHERE owner_user_id IS NULL
                         ORDER BY sim DESC,id LIMIT 3)
                       SELECT * FROM ranked
                       WHERE sim>=%s AND sim>=(SELECT max(sim)-0.055 FROM ranked)""",
                    (vec, AUTO_TAG_MIN_SIM),
                )
                for candidate in candidates:
                    if not tag_warning(a, candidate["slug"], candidate["sim"]):
                        c.execute(
                            "INSERT INTO article_tags VALUES (%s,%s,%s,'embedding')",
                            (aid, candidate["id"], candidate["sim"]),
                        )
                c.execute(
                    "UPDATE articles SET tag_status=%s WHERE id=%s",
                    ("needs_review" if candidates else "untagged", aid),
                )
        result = summary(c, a["url"], bool(row))
        save_alias(c, url, result["article_id"])
        return attach(c, uid, result, added_by)


def save_alias(c, url, aid):
    c.execute(
        "INSERT INTO article_url_aliases VALUES (%s,%s) ON CONFLICT DO NOTHING",
        (identity_urls(url)[0], aid),
    )


PERSONAL_TAG_MAX = 40
PERSONAL_TAGS_PER_ARTICLE = 10


def personal_tag_key(value):
    """Canonical name and slug: 'Sci Fi', ' sci  fi ', 'SCI-FI' -> ('Sci Fi', 'sci-fi')."""
    name = " ".join((value or "").split())
    return name, re.sub(r"[^a-z0-9]+", "-", name.casefold()).strip("-")


def visible_tag(c, uid, tag):
    """Find a tag visible to uid by slug or name, ignoring case, spacing and punctuation."""
    key = normalize_tag_key(tag)
    if not key:
        return None
    for row in all_rows(
        c,
        "SELECT id,slug,name,description,owner_user_id FROM tags t WHERE "
        + VISIBLE_TAG.format(uid="%s")
        + " ORDER BY owner_user_id NULLS FIRST,id",
        (uid,),
    ):
        if key in (normalize_tag_key(row["slug"]), normalize_tag_key(row["name"])):
            return row
    return None


def public_tag(row):
    return {
        "id": row["id"],
        "slug": row["slug"],
        "name": row["name"],
        "description": row["description"],
        "personal": row["owner_user_id"] is not None,
    }


def create_personal_tag(uid, slug, name, description=None):
    name, _ = personal_tag_key(name)
    _, slug = personal_tag_key(slug or name)
    description = " ".join((description or "").split()) or f"Personal tag: {name}"
    if not 1 <= len(name) <= PERSONAL_TAG_MAX or not slug or len(slug) > PERSONAL_TAG_MAX:
        raise ValueError(f"Tag names must be 1 to {PERSONAL_TAG_MAX} characters")
    if len(description) > 300:
        raise ValueError("Keep the description under 300 characters")
    vec = embed(f"{name}: {description}")
    with db() as c:
        c.execute("SELECT pg_advisory_xact_lock(578788)")
        existing = visible_tag(c, uid, slug) or visible_tag(c, uid, name)
        if not existing and (dup := near_duplicate_slug(c, slug, name, uid)):
            existing = visible_tag(c, uid, dup)
        if existing:
            return {"tag": public_tag(existing), "created": False, "already_exists": True}
        # Slugs are globally unique; another user's private tag may hold this one. Pick a free
        # suffixed slug without revealing anything about the other tag.
        base, n = slug, 2
        while one(c, "SELECT 1 FROM tags WHERE slug=%s", (slug,)):
            slug, n = f"{base[: PERSONAL_TAG_MAX - 4]}-{n}", n + 1
        tag = one(
            c,
            """INSERT INTO tags(slug,name,description,embedding,owner_user_id)
               VALUES (%s,%s,%s,%s,%s) RETURNING id,slug,name,description,owner_user_id""",
            (slug, name, description, vec, uid),
        )
        return {"tag": public_tag(tag), "created": True, "already_exists": False}


def user_article_tags(c, uid, article_id):
    return one(
        c, f"SELECT {USER_TAGS} FROM articles a WHERE a.id=%(aid)s", {"uid": uid, "aid": article_id}
    )


def own_article(c, uid, article_id):
    if not one(
        c,
        """SELECT 1 FROM user_articles WHERE user_id=%s AND article_id=%s AND removed_at IS NULL
           FOR UPDATE""",
        (uid, article_id),
    ):
        raise ValueError("Article is not in your library")


def add_user_article_tag(uid, article_id, tag):
    with db() as c:
        c.execute("SELECT pg_advisory_xact_lock_shared(578788)")
        own_article(c, uid, article_id)
        t = visible_tag(c, uid, tag)
        if not t:
            raise ValueError("Unknown tag. Create it first with create_tag.")
        shared = one(
            c, "SELECT 1 FROM article_tags WHERE article_id=%s AND tag_id=%s", (article_id, t["id"])
        )
        mine = one(
            c,
            "SELECT count(*) n FROM user_article_tags WHERE user_id=%s AND article_id=%s",
            (uid, article_id),
        )["n"]
        added = None
        if not shared:
            if mine >= PERSONAL_TAGS_PER_ARTICLE:
                raise ValueError(
                    f"At most {PERSONAL_TAGS_PER_ARTICLE} of your own tags per article"
                )
            added = one(
                c,
                """INSERT INTO user_article_tags(user_id,article_id,tag_id) VALUES (%s,%s,%s)
                   ON CONFLICT DO NOTHING RETURNING tag_id""",
                (uid, article_id, t["id"]),
            )
        return {
            "article_id": article_id,
            "tag": t["slug"],
            "added": bool(added),
            **user_article_tags(c, uid, article_id),
        }


def remove_user_article_tag(uid, article_id, tag):
    with db() as c:
        c.execute("SELECT pg_advisory_xact_lock_shared(578788)")
        own_article(c, uid, article_id)
        t = visible_tag(c, uid, tag)
        if not t:
            raise ValueError("Unknown tag")
        removed = one(
            c,
            """DELETE FROM user_article_tags WHERE user_id=%s AND article_id=%s AND tag_id=%s
               RETURNING tag_id""",
            (uid, article_id, t["id"]),
        )
        if not removed:
            if one(
                c,
                "SELECT 1 FROM article_tags WHERE article_id=%s AND tag_id=%s",
                (article_id, t["id"]),
            ):
                raise ValueError(
                    "That tag comes from shared tagging; only tags you added can be removed"
                )
            raise ValueError("That article does not have that tag")
        return {
            "article_id": article_id,
            "tag": t["slug"],
            "removed": True,
            **user_article_tags(c, uid, article_id),
        }


def delete_user_tag(uid, tag):
    with db() as c:
        c.execute("SELECT pg_advisory_xact_lock(578788)")
        t = visible_tag(c, uid, tag)
        if not t or t["owner_user_id"] != uid:
            raise ValueError("No personal tag with that name")
        c.execute("DELETE FROM tags WHERE id=%s AND owner_user_id=%s", (t["id"], uid))
        return {"deleted": t["slug"]}


def create_tag(slug, name, description, owner=None):
    if owner is not None:
        return create_personal_tag(owner, slug, name, description)
    name, description = name.strip(), description.strip()
    if (
        not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", slug)
        or len(slug) > 100
        or not name
        or not description
    ):
        raise ValueError("Use a lowercase slug, name and description")
    vec = embed(f"{name}: {description}")
    with db() as c:
        c.execute("SELECT pg_advisory_xact_lock(578788)")
        if one(c, "SELECT 1 FROM tags WHERE slug=%s", (slug,)):
            raise ValueError("That tag already exists")
        if dup := near_duplicate_slug(c, slug, name):
            raise ValueError(
                f"Near-duplicate of existing tag '{dup}'. Use merge_tags or pick a distinct name."
            )
        tag = one(
            c,
            """INSERT INTO tags(slug,name,description,embedding) VALUES (%s,%s,%s,%s)
                RETURNING id,slug,name,description""",
            (slug, name, description, vec),
        )
        queued = c.execute(
            """WITH candidates AS MATERIALIZED (
                SELECT a.id, 1-(a.embedding <=> %(vec)s) sim FROM articles a
                WHERE 1-(a.embedding <=> %(vec)s)>=0.55 ORDER BY a.id FOR UPDATE)
            INSERT INTO tag_backfill_queue(tag_id,article_id,similarity)
                SELECT %(tid)s,id,sim FROM candidates""",
            {"vec": vec, "tid": tag["id"]},
        ).rowcount
        # Apply the same genre check to later tags. Blocked matches stay in the review queue.
        candidates = all_rows(
            c,
            f"""SELECT a.id,a.url,a.source_domain,a.title,left(a.excerpt,1024) excerpt,
                       left(a.content_text,512) content_text,{SHARED_GENRE}
               FROM tag_backfill_queue q JOIN articles a ON a.id=q.article_id
               WHERE q.tag_id=%(tid)s AND q.similarity>=0.70
                 AND (SELECT count(*) FROM article_tags WHERE article_id=a.id)<3""",
            {"tid": tag["id"], "genres": sorted(GENRES)},
        )
        allowed = [a["id"] for a in candidates if not tag_warning(a, slug)]
        attached = c.execute(
            """WITH added AS (
                 INSERT INTO article_tags SELECT article_id,tag_id,similarity,'embedding'
                 FROM tag_backfill_queue WHERE tag_id=%s AND article_id=ANY(%s) RETURNING article_id)
               UPDATE articles SET tag_status='needs_review' WHERE id IN (SELECT article_id FROM added)""",
            (tag["id"], allowed),
        ).rowcount
        return {"tag": tag, "backfill": {"auto_attached": attached, "queued": queued}}


def resolve(queue_id, accept):
    with db() as c:
        c.execute("SELECT pg_advisory_xact_lock_shared(578788)")
        row = require(one(c, "SELECT * FROM tag_backfill_queue WHERE id=%s", (queue_id,)))
        aid, tid = row["article_id"], row["tag_id"]
        if row["status"] != "pending":
            already = row["status"] == "done"
            if already != accept:
                raise ValueError("Backfill item already resolved with a different decision")
            return {"queue_id": queue_id, "accepted": already, "already_resolved": True}
        c.execute("SELECT id FROM articles WHERE id=%s FOR UPDATE", (aid,))
        # Check the 1–3 cap before mutating the queue so a failed accept stays pending.
        ids = [
            r["tag_id"]
            for r in all_rows(c, "SELECT tag_id FROM article_tags WHERE article_id=%s", (aid,))
        ]
        if accept and tid not in ids and len(ids) >= 3:
            raise ValueError("Three tags already set. Use set_article_tags to replace them.")
        require(
            one(
                c,
                """UPDATE tag_backfill_queue SET status=%s,resolved_at=now()
                         WHERE id=%s AND status='pending' RETURNING id""",
                ("done" if accept else "skipped", queue_id),
            )
        )
        if accept:
            c.execute(
                """INSERT INTO article_tags VALUES (%s,%s,%s,'agent') ON CONFLICT(article_id,tag_id)
                         DO UPDATE SET source='agent'""",
                (aid, tid, row["similarity"]),
            )
        else:
            c.execute(
                "DELETE FROM article_tags WHERE article_id=%s AND tag_id=%s AND source='embedding'",
                (aid, tid),
            )
        c.execute(
            """UPDATE articles SET tag_status=CASE
                   WHEN NOT EXISTS (SELECT 1 FROM article_tags WHERE article_id=%s) THEN 'untagged'
                   WHEN EXISTS (SELECT 1 FROM article_tags WHERE article_id=%s AND source='embedding') THEN 'needs_review'
                   ELSE 'tagged' END WHERE id=%s""",
            (aid, aid, aid),
        )
        return {"queue_id": queue_id, "accepted": accept, "already_resolved": False}


def reviews(limit):
    current = """ARRAY(SELECT t.slug FROM article_tags x JOIN tags t ON x.tag_id=t.id
        WHERE x.article_id=a.id ORDER BY t.slug) AS current_tags,
        ARRAY(SELECT t.name FROM article_tags x JOIN tags t ON x.tag_id=t.id
        WHERE x.article_id=a.id ORDER BY t.slug) AS tag_names"""
    with db() as c:
        results = {
            key: all_rows(
                c,
                f"""SELECT a.id article_id,title,excerpt,{current}
                FROM articles a WHERE tag_status=%s ORDER BY a.id LIMIT %s""",
                (key, check_limit(limit)),
            )
            for key in ("untagged", "needs_review")
        }
        results["backfill"] = all_rows(
            c,
            """SELECT q.id queue_id,t.slug tag,q.article_id,a.title,q.similarity
            FROM tag_backfill_queue q JOIN articles a ON q.article_id=a.id JOIN tags t ON t.id=q.tag_id
            WHERE q.status='pending' ORDER BY similarity DESC,q.id LIMIT %s""",
            (limit,),
        )
        return results


def list_tags(uid=None):
    with db() as c:
        return all_rows(
            c,
            """SELECT t.slug,t.name,t.description,count(DISTINCT x.article_id) article_count
          ,(t.owner_user_id IS NOT NULL) personal
          FROM tags t LEFT JOIN (
            SELECT tag_id,article_id FROM article_tags
            UNION SELECT tag_id,article_id FROM user_article_tags WHERE user_id=%(uid)s
          ) x ON t.id=x.tag_id AND (%(uid)s::bigint IS NULL OR EXISTS(
            SELECT 1 FROM user_articles ua WHERE ua.article_id=x.article_id
            AND ua.user_id=%(uid)s AND ua.removed_at IS NULL))
          WHERE %(uid)s::bigint IS NULL OR t.owner_user_id IS NULL OR t.owner_user_id=%(uid)s
          GROUP BY t.id ORDER BY t.slug""",
            {"uid": uid},
        )


TAG_FILTER = """(%(tag)s::text IS NULL OR EXISTS (
    SELECT 1 FROM article_tags x JOIN tags t ON t.id=x.tag_id
    WHERE x.article_id=a.id AND t.slug=%(tag)s AND t.owner_user_id IS NULL) OR EXISTS (
    SELECT 1 FROM user_article_tags u JOIN tags t ON t.id=u.tag_id
    WHERE u.article_id=a.id AND u.user_id=%(uid)s AND t.slug=%(tag)s
      AND (t.owner_user_id IS NULL OR t.owner_user_id=%(uid)s)))"""

FRONT_MATTER = re.compile(
    r"skip to (?:main )?content|open in app|sign (?:up|in)|subscribe|follow|listen"
    r"|listen to this essay|member-only story|\d+ min(?:ute)?s? (?:read|listen)|read more",
    re.I,
)


def article_snippet(excerpt, content, title="", author=""):
    """Prefer the publisher's summary. Fall back when it contains only page furniture."""
    # scraper.prepare flattens the opening paragraphs for generated excerpts. Keep
    # their original line breaks so the title, byline and credits can be identified.
    if excerpt and content:
        flat = " ".join(content.split())
        if flat == excerpt or (excerpt.endswith("…") and flat.startswith(excerpt[:-1])):
            excerpt = None
    for source in (excerpt, content):
        if not source:
            continue
        text = re.sub(r"(?i)</?(?:p|div|br|li|h[1-6]|blockquote|figure)\b[^>]*>", "\n", source)
        text = unescape(nh3.clean(text, tags=set()))
        text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
        text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
        lines = []
        for line in text.splitlines():
            line = re.sub(r"^\s*(?:#{1,6}|>|[-+*]|\d+\.)\s+", "", line)
            line = re.sub(r"`+|~~|(?<!\w)[*_]+(?=\S)|(?<=\S)[*_]+(?!\w)", "", line)
            line = " ".join(line.split())
            if not line or line in (title, author) or FRONT_MATTER.fullmatch(line):
                continue
            if author and line.casefold() == f"by {author}".casefold():
                continue
            if not is_credit(line) and not is_end_matter(line):
                lines.append(line)
        preview = " ".join(lines)
        if len(preview) > 220:
            return (preview[:220].rpartition(" ")[0] or preview[:219]) + "…"
        if preview:
            return preview
    return ""


def list_articles(cursor=None, limit=50, uid=None, *, include_tags=False, tag=None, snippets=False):
    membership = (
        "JOIN user_articles ua ON ua.article_id=a.id AND ua.user_id=%(uid)s AND ua.removed_at IS NULL"
        if uid is not None
        else ""
    )
    cols = f"{CARD},{USER_TAGS if uid is not None else TAGS}" if include_tags else CARD
    if snippets:
        cols += ",left(a.excerpt,1024) summary,left(a.content_text,1536) intro"
    args = {
        "cursor": cursor if cursor is not None else 2**63 - 1,
        "limit": check_limit(limit) + 1,
        "uid": uid,
        "tag": tag,
    }
    with db() as c:
        rows = all_rows(
            c,
            f"""SELECT {cols} FROM articles a {membership}
                WHERE a.id<%(cursor)s AND {TAG_FILTER} ORDER BY a.id DESC LIMIT %(limit)s""",
            args,
        )
    items = rows[:limit]
    if snippets:
        for row in items:
            row["snippet"] = article_snippet(
                row.pop("summary"), row.pop("intro"), row["title"], row["author"]
            )
    return {"items": items, "next_cursor": items[-1]["id"] if len(rows) > limit else None}


def search(query, limit=10, exclude=None, *, uid=None, mode="semantic", scope="read", author=None):
    """Rank within the filtered collection using an exact sort."""
    q = query.strip() if isinstance(query, str) else ""
    if not q and not author:
        raise ValueError("Enter a search term")
    args = {
        "uid": uid,
        "exclude": exclude,
        "limit": check_limit(limit),
        "author": author,
        "q": q,
        "pattern": "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%",
    }
    filters = []
    if uid is not None:
        filters.append("""EXISTS (SELECT 1 FROM user_articles ua WHERE ua.article_id=a.id
                               AND ua.user_id=%(uid)s AND ua.removed_at IS NULL)""")
    if exclude is not None:
        filters.append(
            "NOT EXISTS (SELECT 1 FROM views WHERE article_id=a.id AND user_id=%(exclude)s)"
        )
    if scope == "recent":
        filters.append("EXISTS (SELECT 1 FROM views WHERE article_id=a.id AND user_id=%(uid)s)")
    if author:
        filters.append("lower(a.author)=lower(%(author)s)")
    taste = "CASE WHEN vector_norm(center)>0 THEN 1-(embedding <=> center) ELSE 0 END"
    if mode == "fuzzy":
        title_author = "(title || ' ' || coalesce(author,''))"
        matches = f"{title_author} ILIKE %(pattern)s"
        fuzzy = f"word_similarity(lower(%(q)s),lower({title_author}))"
        similarity = f"CASE WHEN {matches} THEN 1 ELSE {fuzzy} END"
        threshold = f"WHERE {matches} OR (length(%(q)s)>1 AND {fuzzy}>=0.33)"
        rank = f"similarity + 0.05*({taste})"
    else:
        args["vec"] = embed(q, query=True) if q else None
        similarity = "1-(embedding <=> %(vec)s)" if q else taste
        threshold = ""
        rank = f"similarity + 0.12*({taste})" if q else "similarity"
    where = " AND ".join(filters) or "true"
    with db() as c:
        return all_rows(
            c,
            f"""WITH {TASTE}, filtered AS MATERIALIZED (
                SELECT {CARD},{USER_TAGS},a.excerpt,a.embedding FROM articles a WHERE {where}
            ), scored AS (
                SELECT filtered.*,center,{similarity} AS similarity FROM filtered CROSS JOIN taste
                {threshold}
            )
            SELECT id,title,url,source_domain,author,image_url,published_at,reading_minutes,
                   word_count,tag_status,paywalled,excerpt,tags,tag_names,similarity FROM scored
            ORDER BY {rank} DESC NULLS LAST,id DESC LIMIT %(limit)s""",
            args,
        )


def highlights(c, uid, aid):
    return all_rows(
        c,
        """SELECT h.* FROM highlights h JOIN articles a ON a.id=h.article_id
           WHERE h.user_id=%s AND h.article_id=%s
           AND (NOT a.paywalled OR h.quote=substring(a.content_text, h.start_offset+1,
                                                      h.end_offset-h.start_offset))
           ORDER BY h.start_offset""",
        (uid, aid),
    )


def detail(article_id, include_content=False, uid=None, *, include_text=False):
    """Load an article card or full body.

    Reader responses omit content_text by default — it nearly doubles the JSON payload and the
    WebView only renders content_html. Pass include_text=True when a caller needs the plain text.
    """
    with db() as c:
        cols = f"SELECT {CARD},a.excerpt,{USER_TAGS if uid is not None else TAGS}"
        if include_content:
            cols += ",content_html"
            if include_text:
                cols += ",content_text"
        if uid is not None:
            cols += ",r.value AS reaction,r.comment AS reaction_comment"
            a = require(
                one(
                    c,
                    f"""{cols} FROM articles a
                JOIN user_articles ua ON ua.article_id=a.id AND ua.removed_at IS NULL
                LEFT JOIN reactions r ON r.article_id=a.id AND r.user_id=ua.user_id
                WHERE ua.user_id=%(uid)s AND a.id=%(aid)s""",
                    {"uid": uid, "aid": article_id},
                )
            )
            a["highlights"] = highlights(c, uid, article_id)
            return a
        return require(one(c, f"{cols} FROM articles a WHERE a.id=%s", (article_id,)))
