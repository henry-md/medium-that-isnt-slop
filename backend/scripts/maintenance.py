"""One-off library maintenance against a database you can reach directly (e.g. local dev).

For the hosted service use the MCP tools rescrape_articles, delete_articles and merge_tags
(railway ssh needs CLI >= 4.43 plus a registered SSH key). Examples:

  railway ssh --service backend -- python -m scripts.maintenance rescrape --domain quantamagazine.org
  python -m scripts.maintenance delete 40 41
  python -m scripts.maintenance merge-tag writing-e8bd2f writing
"""
import argparse
import json

from app.db import all_rows, database, db
from app.library import delete_articles, merge_tag, rescrape

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("rescrape")
    r.add_argument("--domain")
    r.add_argument("ids", nargs="*", type=int)
    d = sub.add_parser("delete")
    d.add_argument("ids", nargs="+", type=int)
    m = sub.add_parser("merge-tag")
    m.add_argument("src")
    m.add_argument("dst")
    m.add_argument("--name")
    a = p.parse_args()
    with database():
        if a.cmd == "rescrape":
            ids = list(a.ids)
            if a.domain:
                with db() as c:
                    ids += [x["id"] for x in all_rows(c, "SELECT id FROM articles WHERE source_domain=%s ORDER BY id", (a.domain,))]
            for i in ids:
                try:
                    print(json.dumps(rescrape(i)), flush=True)
                except Exception as e:
                    print(json.dumps({"article_id": i, "error": type(e).__name__ + ": " + str(e)[:200]}), flush=True)
        elif a.cmd == "delete":
            print(json.dumps(delete_articles(a.ids), default=str))
        else:
            print(json.dumps(merge_tag(a.src, a.dst, a.name)))
