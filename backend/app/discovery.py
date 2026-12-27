from uuid import uuid4

from .db import all_rows, db, one
from .library import CARD, TAGS, check_limit, require, tag_ids
from .webhooks import last_delivery


def status(admin=False):
    with db() as c:
        stats = one(
            c,
            """SELECT count(*) article_count,
            (SELECT value FROM settings WHERE key='target_count') target_count,
            count(*) FILTER (WHERE tag_status='untagged') untagged_count,
            count(*) FILTER (WHERE tag_status='needs_review') needs_review_count,
            (SELECT count(*) FROM tag_backfill_queue WHERE status='pending') backfill_pending,
            (SELECT count(*) FROM users) users,(SELECT count(*) FROM tags) tags_count FROM articles""",
        )
        stats["target_count"] = int(stats["target_count"])
        stats["needed"] = max(0, stats["target_count"] - stats["article_count"])
        if admin:
            stats["last_webhook_delivery"] = last_delivery(c)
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
        ids = tag_ids(c, [t.slug for t in tags])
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
                   FROM views v JOIN articles a ON a.id=v.article_id WHERE user_id=%s
                   ORDER BY v.last_viewed_at DESC,v.article_id DESC LIMIT %s OFFSET %s""",
        (uid, check_limit(limit), offset),
    )


ELIGIBLE = """NOT EXISTS (SELECT FROM views v WHERE v.user_id=%(uid)s AND v.article_id=a.id)
 AND NOT EXISTS (SELECT FROM reactions r WHERE r.user_id=%(uid)s AND r.article_id=a.id AND r.value=-1)
 AND a.status='ready'"""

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
                f"""SELECT article_id,title,url,{TAGS} FROM reactions r
              JOIN articles a ON a.id=r.article_id WHERE user_id=%s AND value=%s
              ORDER BY updated_at DESC LIMIT %s""",
                (uid, value, check_limit(limit)),
            )
        data["highlights"] = all_rows(
            c,
            """SELECT article_id,title,quote,note FROM highlights h
            JOIN articles a ON a.id=h.article_id WHERE user_id=%s ORDER BY h.created_at DESC LIMIT %s""",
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
        for pos, item in enumerate(items, start + 1):
            if not one(
                c,
                """INSERT INTO recommendations(user_id,article_id,position,reason,batch_id)
                  SELECT %s,id,%s,%s,%s FROM articles WHERE id=%s ON CONFLICT DO NOTHING RETURNING id""",
                (uid, pos, item.reason, batch, item.article_id),
            ):
                raise ValueError("Missing article or duplicate recommendation")
        return {"queued": len(items), "batch_id": str(batch)}


# pgvector 0.5 supports elementwise multiplication. Cosine distance normalizes the mean.
RANKING_CORE = f"""WITH taste AS (
    SELECT avg(signal) AS center FROM (
      SELECT a.embedding * array_fill(value::real,ARRAY[384])::vector AS signal
        FROM reactions r JOIN articles a ON a.id=r.article_id WHERE user_id=%(uid)s
      UNION ALL SELECT preferences_embedding FROM users WHERE id=%(uid)s
      UNION ALL SELECT t.embedding * array_fill(weight,ARRAY[384])::vector
        FROM user_liked_tags l JOIN tags t ON l.tag_id=t.id WHERE user_id=%(uid)s
    ) signals
), recent_sources AS (
    SELECT source_domain FROM views JOIN articles a ON article_id=a.id WHERE user_id=%(uid)s
    ORDER BY last_viewed_at DESC LIMIT 3
)
SELECT {{cols}}, CASE WHEN vector_norm(center)>0 THEN 'Similar to things you liked' ELSE 'From the library' END reason
FROM articles a CROSS JOIN taste WHERE {ELIGIBLE} AND a.id<>%(after)s AND a.id<>ALL(%(omit)s)
ORDER BY (CASE WHEN vector_norm(center)>0 THEN 1-(a.embedding <=> center) ELSE 0 END
    + 0.045 / (1+greatest(0,extract(epoch FROM (now()-coalesce(a.published_at,a.created_at))))/31536000)
    - CASE WHEN source_domain IN (SELECT * FROM recent_sources) THEN 0.035 ELSE 0 END
    + random()*0.004) DESC LIMIT %(limit)s"""
RANKING = RANKING_CORE.format(cols=CARD)


def upcoming(uid, limit=1, after=None, consume=False, *, cards=True):
    """Return upcoming picks. cards=False returns only id+reason (for /next before detail)."""
    args = {"uid": uid, "limit": check_limit(limit), "after": after or 0}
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
            WHERE q.user_id=%(uid)s AND consumed_at IS NULL AND a.id<>%(after)s AND {ELIGIBLE}
            ORDER BY q.position,q.id LIMIT %(limit)s""",
            args,
        )
        for row in rows:
            qid = row.pop("queue_id")
            if consume:
                c.execute("UPDATE recommendations SET consumed_at=now() WHERE id=%s", (qid,))
        if len(rows) < limit:
            rows += all_rows(
                c, ranking, {**args, "omit": [r["id"] for r in rows], "limit": limit - len(rows)}
            )
        return rows
