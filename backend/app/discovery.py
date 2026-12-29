from uuid import uuid4

from .collections import TASTE, primary_user
from .db import all_rows, db, one
from .library import CARD, TAG_FILTER, TAGS, check_limit, require, tag_ids
from .webhooks import last_delivery


def status(admin=False, uid=None, *, scoped=False):
    with db() as c:
        uid = uid if uid is not None else primary_user(c)
        stats = one(
            c,
            """WITH active AS (
              SELECT a.id,a.tag_status FROM articles a
              WHERE %(uid)s::bigint IS NULL OR EXISTS (
                SELECT 1 FROM user_articles ua
                WHERE ua.user_id=%(uid)s AND ua.article_id=a.id AND ua.removed_at IS NULL
              )
            )
            SELECT count(*) article_count,coalesce(
                (SELECT target_count FROM users WHERE id=%(uid)s),
                (SELECT value::text::int FROM settings WHERE key='target_count')) target_count,
            count(*) FILTER (WHERE tag_status='untagged') untagged_count,
            count(*) FILTER (WHERE tag_status='needs_review') needs_review_count,
            (SELECT count(*) FROM tag_backfill_queue JOIN active ON active.id=article_id
             WHERE status='pending') backfill_pending,
            (SELECT count(*) FROM tags WHERE owner_user_id IS NULL OR owner_user_id=%(uid)s) tags_count FROM active""",
            {"uid": uid},
        )
        stats["needed"] = max(0, stats["target_count"] - stats["article_count"])
        if not scoped:
            stats["users"] = one(c, "SELECT count(*) n FROM users")["n"]
        if admin:
            stats["last_webhook_delivery"] = last_delivery(c, uid)
        return stats


def preferences():
    with db() as c:
        return all_rows(
            c, "SELECT id user_id,display_name,preferences_text,is_admin FROM users ORDER BY id"
        )


def liked_tags(c, uid):
    return all_rows(
        c,
        """SELECT slug,name,weight,reason FROM user_liked_tags JOIN tags ON tag_id=id
                    WHERE user_id=%s ORDER BY weight DESC,slug""",
        (uid,),
    )


def set_liked(uid, tags):
    with db() as c:
        require(one(c, "SELECT id FROM users WHERE id=%s FOR UPDATE", (uid,)))
        ids = tag_ids(c, [t.slug for t in tags], uid)
        c.execute("DELETE FROM user_liked_tags WHERE user_id=%s", (uid,))
        for t in tags:
            c.execute(
                "INSERT INTO user_liked_tags(user_id,tag_id,weight,reason) VALUES (%s,%s,%s,%s)",
                (uid, ids[t.slug], t.weight, t.reason),
            )
        return {"liked_tags": liked_tags(c, uid)}


def recent(c, uid, limit, offset=0):
    return all_rows(
        c,
        f"""SELECT {CARD},v.article_id,v.last_viewed_at,v.view_count,v.max_scroll_pct
                   FROM views v JOIN articles a ON a.id=v.article_id
                   JOIN user_articles ua ON ua.article_id=a.id AND ua.user_id=v.user_id
                   WHERE v.user_id=%s AND ua.removed_at IS NULL
                   ORDER BY v.last_viewed_at DESC,v.article_id DESC LIMIT %s OFFSET %s""",
        (uid, check_limit(limit), offset),
    )


ELIGIBLE = """NOT EXISTS (SELECT FROM views v WHERE v.user_id=%(uid)s AND v.article_id=a.id)
 AND NOT EXISTS (SELECT FROM reactions r WHERE r.user_id=%(uid)s AND r.article_id=a.id AND r.value=-1)
 AND EXISTS (SELECT 1 FROM user_articles ua WHERE ua.user_id=%(uid)s
             AND ua.article_id=a.id AND ua.removed_at IS NULL)
 AND a.status='ready' """

# Pending queue rows for viewed/disliked (or non-ready) articles are dead weight: /next skips
# them forever and replace=False cannot re-queue the same article_id (unique waiting index).
RETIRE_INELIGIBLE = f"""UPDATE recommendations q SET consumed_at=now()
FROM articles a WHERE a.id=q.article_id AND q.user_id=%(uid)s AND q.consumed_at IS NULL
AND NOT ({ELIGIBLE})"""


def signals(uid, limit):
    with db() as c:
        data = require(one(c, "SELECT preferences_text FROM users WHERE id=%s", (uid,)))
        for value, key in [(1, "likes"), (-1, "dislikes")]:
            data[key] = all_rows(
                c,
                f"""SELECT r.article_id,title,url,author,r.comment,{TAGS} FROM reactions r
              JOIN articles a ON a.id=r.article_id JOIN user_articles ua USING (user_id,article_id)
              WHERE r.user_id=%s AND value=%s AND ua.removed_at IS NULL
              ORDER BY updated_at DESC LIMIT %s""",
                (uid, value, check_limit(limit)),
            )
        data["removed"] = all_rows(
            c,
            f"""SELECT ua.article_id,title,url,removed_at,removed_reason,{TAGS}
                   FROM user_articles ua JOIN articles a ON a.id=ua.article_id
                   WHERE ua.user_id=%s AND ua.removed_at IS NOT NULL
                   ORDER BY removed_at DESC,ua.article_id LIMIT %s""",
            (uid, limit),
        )
        data["highlights"] = all_rows(
            c,
            """SELECT h.article_id,title,quote,note FROM highlights h
            JOIN articles a ON a.id=h.article_id JOIN user_articles ua USING(user_id,article_id)
            WHERE h.user_id=%s AND ua.removed_at IS NULL
            AND (NOT a.paywalled OR h.quote=substring(a.content_text, h.start_offset+1,
                                                       h.end_offset-h.start_offset))
            ORDER BY h.created_at DESC LIMIT %s""",
            (uid, limit),
        )
        data["recently_viewed"] = recent(c, uid, limit)
        data["liked_tags"] = liked_tags(c, uid)
        data["queue_remaining"] = one(
            c,
            f"""SELECT count(*) n FROM recommendations q JOIN articles a ON q.article_id=a.id
            WHERE user_id=%(uid)s AND consumed_at IS NULL AND {ELIGIBLE}""",
            {"uid": uid},
        )["n"]
        return data


def push(uid, items, replace):
    batch = uuid4()
    with db() as c:
        require(one(c, "SELECT id FROM users WHERE id=%s FOR UPDATE", (uid,)))
        if replace:
            c.execute(
                "DELETE FROM recommendations WHERE user_id=%s AND consumed_at IS NULL", (uid,)
            )
        else:
            # Free article_ids that can never be served so an append can refresh them.
            c.execute(RETIRE_INELIGIBLE, {"uid": uid})
        start = one(
            c,
            "SELECT coalesce(max(position),0) n FROM recommendations WHERE user_id=%s AND consumed_at IS NULL",
            (uid,),
        )["n"]
        queued, skipped = 0, []
        for pos, item in enumerate(items, start + 1):
            member = one(
                c,
                "SELECT removed_at FROM user_articles WHERE user_id=%s AND article_id=%s",
                (uid, item.article_id),
            )
            if not member or member["removed_at"]:
                skipped.append(
                    {
                        "article_id": item.article_id,
                        "skipped": "removed_by_user" if member else "not_in_collection",
                    }
                )
                continue
            if not one(
                c,
                """INSERT INTO recommendations(user_id,article_id,position,reason,batch_id)
                  SELECT %s,id,%s,%s,%s FROM articles WHERE id=%s ON CONFLICT DO NOTHING RETURNING id""",
                (uid, pos, item.reason, batch, item.article_id),
            ):
                raise ValueError("Missing article or duplicate recommendation")
            queued += 1
        return {
            "queued": queued,
            "batch_id": str(batch),
            **({"skipped": skipped} if skipped else {}),
        }


# pgvector 0.5 supports elementwise multiplication. Cosine distance normalizes the mean.
RANKING_CORE = f"""WITH {TASTE}, recent_sources AS (
    SELECT source_domain FROM views JOIN articles a ON article_id=a.id WHERE user_id=%(uid)s
    ORDER BY last_viewed_at DESC LIMIT 3
)
SELECT {{cols}}, CASE WHEN vector_norm(center)>0 THEN 'Similar to things you liked' ELSE 'From the library' END reason
FROM articles a CROSS JOIN taste WHERE {ELIGIBLE} AND a.id<>%(after)s AND a.id<>ALL(%(omit)s) AND {TAG_FILTER}
ORDER BY (CASE WHEN vector_norm(center)>0 THEN 1-(a.embedding <=> center) ELSE 0 END
    + 0.045 / (1+greatest(0,extract(epoch FROM (now()-coalesce(a.published_at,a.created_at))))/31536000)
    - CASE WHEN source_domain IN (SELECT * FROM recent_sources) THEN 0.035 ELSE 0 END
    + random()*0.004) DESC LIMIT %(limit)s"""
RANKING = RANKING_CORE.format(cols=CARD)


def upcoming(uid, limit=1, after=None, consume=False, *, cards=True, skip=(), tag=None):
    """Return upcoming picks. cards=False returns only id+reason (for /next before detail)."""
    args = {
        "uid": uid,
        "limit": check_limit(limit),
        "after": after or 0,
        "omit": list(skip),
        "tag": tag,
    }
    cols = CARD if cards else "a.id"
    ranking = RANKING if cards else RANKING_CORE.format(cols="a.id")
    with db() as c:
        if consume:
            c.execute("SELECT id FROM users WHERE id=%s FOR UPDATE", (uid,))
            c.execute(RETIRE_INELIGIBLE, args)
        rows = all_rows(
            c,
            f"""SELECT {cols},'Picked by Grok: '||q.reason reason,q.id queue_id
            FROM recommendations q JOIN articles a ON a.id=q.article_id
            WHERE q.user_id=%(uid)s AND consumed_at IS NULL AND a.id<>%(after)s AND a.id<>ALL(%(omit)s) AND {TAG_FILTER} AND {ELIGIBLE}
            ORDER BY q.position,q.id LIMIT %(limit)s""",
            args,
        )
        for row in rows:
            qid = row.pop("queue_id")
            if consume:
                c.execute("UPDATE recommendations SET consumed_at=now() WHERE id=%s", (qid,))
        if len(rows) < limit:
            rows += all_rows(
                c,
                ranking,
                {**args, "omit": [*skip, *(r["id"] for r in rows)], "limit": limit - len(rows)},
            )
        return rows
