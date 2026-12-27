from concurrent.futures import ThreadPoolExecutor

from app.config import ROOT
from app.db import database, db, one
from app.library import add_article


def seed(url):
    try:
        a = add_article(url, added_by="seed")
        assert a["tags"] and a["word_count"] > 150 and a["title"]
        print(a["article_id"], a["word_count"], a["title"], flush=True)
        return a["article_id"]
    except Exception as e:
        print(url, type(e).__name__, flush=True)
        return None


if __name__ == "__main__":
    with database(), ThreadPoolExecutor(max_workers=4) as executor:
        ids = set(executor.map(seed, (ROOT / "seed_urls.txt").read_text().splitlines()))
        if len(ids - {None}) < 36 or None in ids:
            raise SystemExit("Review missing seed URLs")
        with db() as c:
            count = one(c, "SELECT count(*) n FROM articles")["n"]
            c.execute(
                "UPDATE settings SET value=to_jsonb(%s::int) WHERE key='target_count' AND value='0'::jsonb",
                (count,),
            )
            print("Articles:", count)
