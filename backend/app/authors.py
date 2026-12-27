from urllib.parse import urljoin, urlsplit

from lxml import etree, html
from numpy import asarray
from numpy.linalg import norm
from pgvector import Vector

from . import medium
from .collections import TASTE
from .db import all_rows, db, one
from .embeddings import embed
from .library import check_limit
from .scraper import canonical, download, identity_urls

INDEXES = {
    "paul graham": "https://www.paulgraham.com/articles.html",
    "dan luu": "https://danluu.com/",
    "julia evans": "https://jvns.ca/",
    "lilian weng": "https://lilianweng.github.io/",
}


def public_candidates(author, url):
    feed = medium.feed_url(url) if url else None
    if feed:
        raw, _ = download(feed)
        return [
            (i["link"], i["title"], "")
            for i in medium.feed_items(raw)
            if i.get("link")
            and i.get("title")
            and (not author or not i.get("creator") or i["creator"].casefold() == author.casefold())
        ][:50]
    index = INDEXES.get((author or "").lower())
    if not index:
        return []
    raw, base = download(index)
    tree = html.fromstring(raw)
    candidates = []
    for a in tree.xpath("//a[@href]"):
        target = urljoin(base, a.get("href"))
        title = " ".join(a.text_content().split())
        path = urlsplit(target).path
        if (
            len(title) >= 15
            and urlsplit(target).hostname == urlsplit(base).hostname
            and (
                ("paulgraham.com" in base and path.endswith(".html"))
                or path.startswith(("/blog/", "/posts/"))
                or ("danluu.com" in base and path.count("/") >= 2)
            )
        ):
            candidates.append((target, title, ""))
    return candidates[:60]


def discover(uid, author, url, limit):
    limit = check_limit(limit)
    args = {"uid": uid, "author": author, "urls": identity_urls(url) if url else []}
    with db() as c:
        source = one(
            c, "SELECT author,url FROM articles WHERE url=ANY(%s) LIMIT 1", (args["urls"],)
        )
        if source:
            author = author or source["author"]
            url = source["url"]
        if not url and author:
            row = one(
                c,
                """SELECT url FROM articles a JOIN user_articles ua ON ua.article_id=a.id
                         WHERE ua.user_id=%s AND ua.removed_at IS NULL AND lower(author)=lower(%s)
                         ORDER BY a.id DESC LIMIT 1""",
                (uid, author),
            )
            url = row["url"] if row else None
        if not author and not url:
            raise ValueError("Supply an author or an article/profile URL")
        args["author"] = author
        known = all_rows(
            c,
            f"""WITH {TASTE} SELECT a.id,a.url,a.title,a.author,a.excerpt,
                    CASE WHEN vector_norm(center)>0 THEN 1-(a.embedding <=> center) ELSE 0 END similarity
                    FROM articles a CROSS JOIN taste
                    WHERE lower(a.author)=lower(%(author)s) AND NOT EXISTS (
                    SELECT 1 FROM user_articles ua WHERE ua.user_id=%(uid)s AND ua.article_id=a.id)
                    ORDER BY similarity DESC,a.id DESC LIMIT 100""",
            args,
        )
        excluded = {
            canonical(row["url"])
            for row in all_rows(
                c,
                """SELECT a.url FROM articles a
                    JOIN user_articles ua ON ua.article_id=a.id WHERE ua.user_id=%s""",
                (uid,),
            )
        }
        center = one(c, f"WITH {TASTE} SELECT center FROM taste", args)["center"]
    if isinstance(center, Vector):
        center = center.to_numpy()
    if center is not None:
        center = asarray(center)
        magnitude = float(norm(center))
        center = center / magnitude if magnitude else None
    candidates = {canonical(row["url"]): row for row in known}
    try:
        public = public_candidates(author, url)
    except (ValueError, etree.XMLSyntaxError):
        public = []
    for link, title, excerpt in public:
        try:
            key = canonical(link)
        except ValueError:
            continue
        if key in candidates or key in excluded or key in args["urls"]:
            continue
        # embed() already returns unit vectors.
        similarity = float(embed(f"{title}\n{excerpt}") @ center) if center is not None else 0.0
        candidates[key] = dict(url=key, title=title, author=author, similarity=similarity)
    return sorted(candidates.values(), key=lambda row: (-row["similarity"], row["url"]))[:limit]
