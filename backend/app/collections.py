from .db import all_rows, db, one


def primary_user(c):
    row = one(c, "SELECT id FROM users WHERE is_admin ORDER BY id LIMIT 1")
    return row["id"] if row else None


def active_count(c, uid):
    return one(
        c, "SELECT count(*) n FROM user_articles WHERE user_id=%s AND removed_at IS NULL", (uid,)
    )["n"]


def lock_user(c, uid):
    if not one(c, "SELECT id FROM users WHERE id=%s FOR UPDATE", (uid,)):
        raise LookupError("User not found")


def require_active(c, uid, aid):
    if not one(
        c,
        """SELECT 1 FROM user_articles
                     WHERE user_id=%s AND article_id=%s AND removed_at IS NULL FOR SHARE""",
        (uid, aid),
    ):
        raise LookupError("Article not found in collection")


def attach(c, uid, result, added_by):
    if uid is None:
        return result
    aid = result["article_id"]
    inserted = one(
        c,
        """INSERT INTO user_articles(user_id,article_id,added_by)
              VALUES (%s,%s,%s) ON CONFLICT DO NOTHING RETURNING article_id""",
        (uid, aid, added_by),
    )
    if inserted:
        return {**result, "added_to_collection": True}
    row = one(
        c, "SELECT removed_at FROM user_articles WHERE user_id=%s AND article_id=%s", (uid, aid)
    )
    return {
        **result,
        "added_to_collection": False,
        **({"skipped": "removed_by_user"} if row["removed_at"] else {}),
    }


def remove(uid, ids, reason=None):
    if not 1 <= len(ids) <= 100 or (reason and len(reason) > 1000):
        raise ValueError("Use 1 to 100 article IDs and a reason of at most 1,000 characters")
    ids = list(dict.fromkeys(ids))
    with db() as c:
        lock_user(c, uid)
        changed = {
            r["article_id"]
            for r in all_rows(
                c,
                """UPDATE user_articles SET removed_at=now(),removed_reason=%s
                  WHERE user_id=%s AND article_id=ANY(%s) AND removed_at IS NULL
                  RETURNING article_id""",
                (reason, uid, ids),
            )
        }
        existing = {
            r["article_id"]
            for r in all_rows(
                c,
                "SELECT article_id FROM user_articles WHERE user_id=%s AND article_id=ANY(%s)",
                (uid, ids),
            )
        }
        return {
            "items": [
                {
                    "article_id": aid,
                    "removed": aid in changed,
                    **(
                        {"skipped": "already_removed" if aid in existing else "not_in_collection"}
                        if aid not in changed
                        else {}
                    ),
                }
                for aid in ids
            ],
            "article_count": active_count(c, uid),
        }


# Signed signals are shared by the reading queue, semantic search and author discovery.
# A comment carries half the weight of its reaction. A removal carries -0.5 in place
# of any previous reaction and comment for that story.
TASTE = """taste AS (
  SELECT avg(signal) AS center FROM (
    SELECT a.embedding * array_fill(r.value::real,ARRAY[384])::vector AS signal
      FROM reactions r JOIN articles a ON a.id=r.article_id
      JOIN user_articles ua USING(article_id,user_id)
      WHERE r.user_id=%(uid)s AND ua.removed_at IS NULL
    UNION ALL
    SELECT r.comment_embedding * array_fill((r.value*0.5)::real,ARRAY[384])::vector
      FROM reactions r JOIN user_articles ua USING(article_id,user_id)
      WHERE r.user_id=%(uid)s AND ua.removed_at IS NULL AND r.comment_embedding IS NOT NULL
    UNION ALL
    SELECT a.embedding * array_fill(-0.5::real,ARRAY[384])::vector
      FROM user_articles ua JOIN articles a ON a.id=ua.article_id
      WHERE ua.user_id=%(uid)s AND ua.removed_at IS NOT NULL
    UNION ALL SELECT preferences_embedding FROM users WHERE id=%(uid)s
    UNION ALL SELECT t.embedding * array_fill(weight,ARRAY[384])::vector
      FROM user_liked_tags l JOIN tags t ON l.tag_id=t.id WHERE user_id=%(uid)s
  ) signals
)"""
