from itertools import islice
from urllib.parse import urljoin, urlsplit

import httpx
from lxml import etree, html
from numpy import asarray
from numpy.linalg import norm
from pgvector import Vector

from . import medium
from .collections import TASTE
from .db import all_rows, db, one
from .embeddings import embed
from .library import check_limit
from .scraper import HOST_AUTHORS, canonical, download, identity_urls

INDEXES = {
    "paul graham": "https://www.paulgraham.com/articles.html",
    "dan luu": "https://danluu.com/",
    "julia evans": "https://jvns.ca/",
    "lilian weng": "https://lilianweng.github.io/",
}
AUTHOR_SITES = {name.casefold(): f"https://{host}/" for host, name in HOST_AUTHORS.items()}
FEED_TYPES = {"application/atom+xml", "application/rss+xml"}
FEED_PATHS = ("/atom/everything/", "/feed", "/rss", "/atom.xml", "/index.xml")


def public_url(base, href):
    if not href or not href.strip():
        return None
    try:
        url = urljoin(base, href.strip())
        canonical(url)
        return url
    except ValueError:
        return None


def field(node, name):
    child = node.find(name)
    return " ".join(" ".join(child.itertext()).split()) if child is not None else ""


def feed_excerpt(node, name, *, markup=False):
    child = node.find(name)
    if child is None:
        return ""
    if (markup or child.get("type") == "html") and child.text:
        try:
            child = html.fragment_fromstring(child.text, create_parent="div")
        except etree.LxmlError:
            return ""
    return " ".join(" ".join(child.itertext()).split())[:500]


def feed_entries(raw, base, author):
    try:
        root = etree.fromstring(
            raw, parser=etree.XMLParser(resolve_entities=False, no_network=True), base_url=base
        )
    except etree.XMLSyntaxError:
        return
    name = author.casefold() if author else None
    if root.tag == "{http://www.w3.org/2005/Atom}feed":
        feed_authors = [field(a, "{*}name") for a in root.findall("{*}author")]
        for entry in root.findall("{*}entry"):
            names = [field(a, "{*}name") for a in entry.findall("{*}author")] or feed_authors
            if name and any(names) and name not in {a.casefold() for a in names}:
                continue
            title = field(entry, "{*}title")
            for link in entry.findall("{*}link"):
                if link.get("rel", "alternate") == "alternate":
                    if title and (url := public_url(link.base or base, link.get("href"))):
                        yield url, title, feed_excerpt(entry, "{*}summary")
                        break
    elif root.tag in {"rss", "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}RDF"}:
        items = root.findall("{*}channel/{*}item") or root.findall("{*}item")
        for item in items:
            # RSS author can be a mailbox. Prefer a named byline when available.
            creator = field(item, "{*}creator")
            byline = field(item, "{*}author")
            creator = creator or (byline if "@" not in byline else "")
            if name and creator and creator.casefold() != name:
                continue
            title = field(item, "{*}title")
            if title and (url := public_url(item.base or base, field(item, "{*}link"))):
                yield url, title, feed_excerpt(item, "{*}description", markup=True)


def advertised_feeds(raw, base):
    try:
        tree = html.fromstring(raw)
    except (ValueError, etree.LxmlError):
        return
    for link in tree.xpath("//head/link[@rel][@type][@href]"):
        mime_type = link.get("type").split(";", 1)[0].strip().casefold()
        if "alternate" in link.get("rel").casefold().split() and mime_type in FEED_TYPES:
            if url := public_url(base, link.get("href")):
                yield url


def index_candidates(raw, base):
    try:
        tree = html.fromstring(raw)
    except (ValueError, etree.LxmlError):
        return
    host = urlsplit(base).hostname
    for a in tree.xpath("//a[@href]"):
        target = public_url(base, a.get("href"))
        title = " ".join(a.text_content().split())
        if not target or len(title) < 15:
            continue
        parts = urlsplit(target)
        if parts.hostname == host and (
            (host in {"paulgraham.com", "www.paulgraham.com"} and parts.path.endswith(".html"))
            or parts.path.startswith(("/blog/", "/posts/"))
            or (host == "danluu.com" and parts.path.count("/") >= 2)
        ):
            yield target, title, ""


def public_candidates(author, url):
    author_key = (author or "").casefold()
    index = INDEXES.get(author_key)
    url = url or index or AUTHOR_SITES.get(author_key)
    if not url:
        return []

    pages = {}

    def fetch(target):
        if target not in pages:
            try:
                pages[target] = download(target, timeout=3)
            except (ValueError, httpx.InvalidURL):
                pages[target] = (b"", target)
        return pages[target]

    def candidates(raw, base):
        return list(islice(feed_entries(raw, base, author), 60))

    if feed := medium.feed_url(url):
        return candidates(*fetch(feed))

    def inspect(raw, base):
        if found := candidates(raw, base):
            return found
        for feed in islice(advertised_feeds(raw, base), 3):
            if found := candidates(*fetch(feed)):
                return found
        return []

    raw, base = fetch(url)
    if found := inspect(raw, base):
        return found

    site = urljoin(base, "/")
    if site != base:
        raw, base = fetch(site)
        if found := inspect(raw, base):
            return found
        site = urljoin(base, "/")
    for path in FEED_PATHS:
        if found := candidates(*fetch(urljoin(site, path))):
            return found
    return list(islice(index_candidates(*fetch(index)), 60)) if index else []


def resolve_source(c, uid, author, url, urls):
    if url:
        source = one(
            c,
            """SELECT a.url,a.author FROM articles a WHERE a.url=ANY(%s) OR EXISTS (
                 SELECT 1 FROM article_url_aliases x WHERE x.article_id=a.id AND x.url=ANY(%s))
                 ORDER BY a.id LIMIT 1""",
            (urls, urls),
        )
        if source:
            url = source["url"]
            author = author or source["author"]
        return author or HOST_AUTHORS.get(urlsplit(urls[0]).hostname), url
    if author:
        source = one(
            c,
            """SELECT a.url,a.author,a.source_domain FROM articles a
                 LEFT JOIN user_articles ua
                 ON ua.article_id=a.id AND ua.user_id=%(uid)s AND ua.removed_at IS NULL
                 WHERE lower(a.author)=lower(%(author)s)
                    OR lower(a.source_domain)=%(domain)s
                 ORDER BY (lower(a.author)=lower(%(author)s)) DESC NULLS LAST,
                          (ua.article_id IS NOT NULL) DESC, a.id DESC LIMIT 1""",
            {"uid": uid, "author": author, "domain": author.lower().removeprefix("www.")},
        )
        if source:
            return source["author"] or HOST_AUTHORS.get(source["source_domain"]), source["url"]
    return author, url


def discover(uid, author, url, limit):
    limit = check_limit(limit)
    author = (author or "").strip() or None
    url = (url or "").strip() or None
    if not author and not url:
        raise ValueError("Supply an author or an article/profile URL")
    urls = identity_urls(url) if url else []
    with db() as c:
        author, url = resolve_source(c, uid, author, url, urls)
        args = {"uid": uid, "author": author}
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
                    JOIN user_articles ua ON ua.article_id=a.id WHERE ua.user_id=%s
                    UNION ALL
                    SELECT x.url FROM article_url_aliases x
                    JOIN user_articles ua ON ua.article_id=x.article_id WHERE ua.user_id=%s""",
                (uid, uid),
            )
        }
        center = one(c, f"WITH {TASTE} SELECT center FROM taste", args)["center"]
    if urls:
        excluded.update((urls[0], canonical(url)))
    if isinstance(center, Vector):
        center = center.to_numpy()
    if center is not None:
        center = asarray(center)
        magnitude = float(norm(center))
        center = center / magnitude if magnitude else None

    candidates = {}
    for row in known:
        key = canonical(row["url"])
        if key not in excluded:
            candidates.setdefault(key, {**row, "url": key})
    for link, title, excerpt in public_candidates(author, url):
        key = canonical(link)
        if key in candidates or key in excluded:
            continue
        # embed() already returns unit vectors.
        similarity = float(embed(f"{title}\n{excerpt}") @ center) if center is not None else 0.0
        candidates[key] = dict(
            url=key, title=title, author=author, excerpt=excerpt, similarity=similarity
        )
    return sorted(candidates.values(), key=lambda row: (-row["similarity"], row["url"]))[:limit]
