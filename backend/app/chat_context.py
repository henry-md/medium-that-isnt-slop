"""Bounded, reader-specific input for a single Codex turn."""

import json

from . import library
from .db import all_rows, db

SUMMARY_BYTES = 6000
TAG_SLUGS = library.tag_projection("%(uid)s", include_names=False)


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def library_summary(uid):
    # Count all active memberships in the same snapshot. Fetch metadata and tags
    # only for the first page, even when the reader has thousands of articles.
    with db() as c:
        rows = all_rows(
            c,
            f"""WITH recent AS (
                   SELECT ua.article_id,ua.added_at,v.article_id IS NOT NULL viewed,
                          count(*) OVER () total,
                          count(*) FILTER (WHERE v.article_id IS NULL) OVER () unread
                   FROM user_articles ua LEFT JOIN views v USING(user_id,article_id)
                   WHERE ua.user_id=%(uid)s AND ua.removed_at IS NULL
                   ORDER BY viewed,ua.added_at DESC,ua.article_id DESC LIMIT 100
               )
               SELECT recent.*,a.title,a.author,a.source_domain,a.reading_minutes,
                      left(a.excerpt,300) excerpt,r.value,{TAG_SLUGS}
               FROM recent JOIN articles a ON a.id=recent.article_id
               LEFT JOIN reactions r ON r.article_id=a.id AND r.user_id=%(uid)s
               ORDER BY viewed,added_at DESC,a.id DESC""",
            {"uid": uid},
        )
    return summarize(rows)


def clipped(text, limit):
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def summarize(rows):
    total = rows[0]["total"] if rows else 0
    summary = {
        "total": total,
        "unread": rows[0]["unread"] if rows else 0,
        "columns": [
            "id",
            "title",
            "tags",
            "minutes",
            "viewed",
            "reaction",
            "author_or_site",
            "blurb",
        ],
    }
    # Keep IDs and tags for the whole library if they fit. Spend spare bytes
    # on blurbs in reading order. For larger libraries keep full rows up front.
    candidates = [
        [
            row["article_id"],
            clipped(row["title"], 180),
            row["tags"],
            row["reading_minutes"],
            row["viewed"],
            {1: "like", -1: "dislike"}.get(row["value"]),
            clipped(row["author"] or row["source_domain"], 60),
            "",
        ]
        for row in rows
    ]
    summary["articles"] = candidates
    remaining = SUMMARY_BYTES - len(compact(summary).encode())
    if len(candidates) == total and remaining >= 0:
        for article, row in zip(candidates, rows):
            blurb = clipped(row["excerpt"], 100)
            cost = len(compact(blurb).encode()) - 2  # replacing ""
            if cost <= remaining:
                article[-1] = blurb
                remaining -= cost
    else:
        articles = summary["articles"] = []
        summary["more"] = (
            "Partial list. Use list_articles for the rest or search_articles for matches."
        )
        remaining = SUMMARY_BYTES - len(compact(summary).encode())
        for article, row in zip(candidates, rows):
            article[-1] = clipped(row["excerpt"], 100)
            cost = len(compact(article).encode()) + bool(articles)
            if cost > remaining:
                break
            articles.append(article)
            remaining -= cost
    return summary


def turn_input(payload, summary):
    # Preserve all five exchanges and card references, without repeated UUIDs.
    history = []
    for entry in payload["history"]:
        item = {"role": entry["role"], "text": entry["text"]}
        if entry["article_ids"]:
            item["article_ids"] = entry["article_ids"]
        history.append(item)
    return compact({"library": summary, "history": history, "message": payload["message"]})
