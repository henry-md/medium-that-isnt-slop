"""Load only the isolated benchmark database. Run before starting its HTTP server."""

import os
import time


def populate():
    os.environ.update(
        DATABASE_URL="postgresql:///mtis_test", EMBED_FAKE="1", GROKBOT_WEBHOOK_URL=""
    )
    from app.db import database, db, one
    from app.embeddings import embed
    from app.library import list_articles

    with database():
        with db() as c:
            if c.info.dbname != "mtis_test" or c.info.host.startswith(("http", "tcp")):
                raise RuntimeError("Benchmark requires local mtis_test")
            c.execute("TRUNCATE articles,users,webhook_deliveries RESTART IDENTITY CASCADE")
            c.execute(
                """INSERT INTO articles(url,source_domain,title,excerpt,content_html,content_text,
                word_count,reading_minutes,embedding,added_by)
                SELECT 'https://example.invalid/'||i,'example.invalid','Library article '||i,
                'Benchmark','<p>Benchmark</p>','Benchmark',150,1,%s,'seed'
                FROM generate_series(1,10000) i""",
                (embed("benchmark"),),
            )
            print("Rows", one(c, "SELECT count(*) AS n FROM articles")["n"], flush=True)
        cursor = None
        seen = set()
        times = []
        while True:
            start = time.perf_counter()
            page = list_articles(cursor, 100)
            times.append((time.perf_counter() - start) * 1000)
            ids = [r["id"] for r in page["items"]]
            assert ids == sorted(ids, reverse=True) and not seen.intersection(ids)
            seen.update(ids)
            cursor = page["next_cursor"]
            if not cursor:
                break
        assert seen == set(range(1, 10001)) and len(times) == 100
        print(
            "100 keyset pages, all IDs exactly once. Median %.2f ms, p95 %.2f ms."
            % (sorted(times)[49], sorted(times)[94]),
            flush=True,
        )


if __name__ == "__main__":
    populate()
