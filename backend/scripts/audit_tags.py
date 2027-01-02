"""Report suspicious shared tags on active articles. Never write or initialize the DB."""

import argparse
import json

import psycopg
from psycopg.rows import dict_row

from app.config import DATABASE
from app.tag_checks import GENRES, SHARED_GENRE, tag_warning


def audit(conn, user_id=None):
    with conn.cursor(name="audit_tags", row_factory=dict_row) as cursor:
        cursor.execute(
            f"""SELECT u.user_id,a.id,a.title,a.url,a.source_domain,left(a.excerpt,1024) excerpt,
                      left(a.content_text,6000) content_text,t.slug,x.source,x.confidence,
                      {SHARED_GENRE}
               FROM user_articles u JOIN articles a ON a.id=u.article_id
               JOIN article_tags x ON x.article_id=a.id JOIN tags t ON t.id=x.tag_id
               WHERE u.removed_at IS NULL AND t.owner_user_id IS NULL
                 AND (%(uid)s::bigint IS NULL OR u.user_id=%(uid)s)
               ORDER BY u.user_id,a.id,t.slug""",
            {"uid": user_id, "genres": sorted(GENRES)},
        )
        for row in cursor:
            similarity = row["confidence"] if row["source"] == "embedding" else None
            if warning := tag_warning(row, row["slug"], similarity):
                yield {
                    "user_id": row["user_id"],
                    "article_id": row["id"],
                    "title": row["title"],
                    "tag": row["slug"],
                    "source": row["source"],
                    "reason": warning,
                }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--user-id", type=int)
    args = parser.parse_args()
    with psycopg.connect(DATABASE) as conn:
        conn.read_only = True
        count = 0
        for issue in audit(conn, args.user_id):
            print(json.dumps(issue, ensure_ascii=False))
            count += 1
        print(f"Flagged {count} shared tag assignments across active memberships.")
