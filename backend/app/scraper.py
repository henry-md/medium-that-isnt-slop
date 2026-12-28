import ipaddress
import json
import math
import re
import socket
from datetime import datetime, timezone
from html import escape
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

import httpx
import nh3
import trafilatura
from lxml import etree, html

from . import medium

LIMIT = 5_000_000
ALLOWED = set(
    "p h1 h2 h3 h4 blockquote ul ol li pre code em strong a img figure figcaption br hr".split()
)
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Safari/605.1.15"

HOST_AUTHORS = {
    "paulgraham.com": "Paul Graham",
    "danluu.com": "Dan Luu",
    "jvns.ca": "Julia Evans",
    "simonwillison.net": "Simon Willison",
    "lilianweng.github.io": "Lilian Weng",
    "acoup.blog": "Bret Devereaux",
    "gwern.net": "Gwern Branwen",
}

CREDIT = re.compile(
    r"^(?:(?:photo|image|illustration|graphic|video)s?(?: by)?:? .{2,80}"
    r"|[^.!?]{2,80}?(?:/| for | via )(?:Quanta Magazine|Getty Images|Shutterstock|Unsplash|AP Photo|Reuters))$",
    re.I,
)

# Drop the matched block and everything after it once the body is underway.
END_MATTER = re.compile(
    r"^(?:"
    r"More recent articles|"
    r"Also in (Biology|Physics|Mathematics|Computer Science)|"
    r"To read more on such topics,? visit|"
    r"Reuse this work freely|"
    r"Cite this work|"
    r"BibTeX citation|"
    r"Past versions|"
    r"You can subscribe to my blog|"
    r"If you(?:'d| would) like a review like this|"
    r"Subscribe to (?:our|the|my) (?:newsletter|blog|mailing list)|"
    r"Share this (?:article|post|essay)|"
    r"Related (?:articles|posts|essays)|"
    r"Leave a (?:reply|comment)|"
    r"Comments?\s*$|"
    r"Our articles and data visualizations rely on work|"
    r"All visualizations, data, and articles produced by Our World in Data"
    r")",
    re.I,
)

CHALLENGE = re.compile(
    r"Checking your browser|Just a moment\.\.\.|cf-browser-verification|"
    r"Enable JavaScript and cookies to continue|Attention Required!|Access Denied|"
    r"cf-challenge|challenge-platform",
    re.I,
)


class PublisherResponseError(ValueError):
    def __init__(self, message, url):
        super().__init__(message)
        self.url = url


def canonical(url):
    u = urlsplit(url.strip())
    if (
        u.scheme not in ("http", "https")
        or not u.hostname
        or u.username is not None
        or "\\" in u.netloc
    ):
        raise ValueError("Use an HTTP or HTTPS URL without credentials")
    host = u.hostname.encode("idna").decode().removeprefix("www.")
    if (
        any(
            host == domain or host.endswith("." + domain)
            for domain in (
                "freedium.cfd",
                "freedium-mirror.cfd",
                "scribe.rip",
                "12ft.io",
                "archive.org",
                "archive.is",
                "archive.ph",
                "archive.today",
                "archive.md",
                "archive.li",
                "archive.vn",
            )
        )
        or any(part.startswith("freedium") for part in host.split("."))
        or host.startswith("archive.")
    ):
        raise ValueError("Use the publisher’s original URL")
    if ":" in host:
        host = f"[{host}]"
    if u.port and u.port != {"https": 443, "http": 80}[u.scheme]:
        host += f":{u.port}"
    query = urlencode(
        [
            (k, v)
            for k, v in parse_qsl(u.query, keep_blank_values=True)
            if not k.lower().startswith("utm_") and k.lower() not in ("fbclid", "gclid")
        ]
    )
    return urlunsplit((u.scheme, host, u.path.rstrip("/") or "/", query, ""))


def identity_urls(url):
    """Canonical URL plus a www variant so older rows still dedupe."""
    key = canonical(url)
    parts = urlsplit(key)
    www = urlunsplit((parts.scheme, "www." + parts.netloc, parts.path, parts.query, ""))
    return [key, www]


def public_address(host, port):
    try:
        answers = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError:
        raise ValueError("Could not resolve article host") from None
    ips = [ipaddress.ip_address(a[4][0]) for a in answers]
    if not ips or any(not ip.is_global or ip.is_multicast for ip in ips):
        raise ValueError("Only public article addresses are supported")
    return str(next((ip for ip in ips if ip.version == 4), ips[0]))


def download(url, *, timeout=12, byte_limit=LIMIT, allow_partial=False):
    # Pin each validated address, including redirects, while retaining TLS hostname checks.
    for _ in range(6):
        canonical(url)
        target = httpx.URL(url)
        host = target.raw_host.decode()
        ip = public_address(host, target.port or (443 if target.scheme == "https" else 80))
        try:
            with (
                httpx.Client(timeout=timeout, trust_env=False) as client,
                client.stream(
                    "GET",
                    target.copy_with(host=ip),
                    headers={
                        "User-Agent": UA,
                        "Host": target.netloc.decode(),
                        "Accept": "text/html,application/xhtml+xml",
                    },
                    extensions={"sni_hostname": host},
                ) as r,
            ):
                if r.is_redirect and "location" in r.headers:
                    url = urljoin(url, r.headers["location"])
                    continue
                data = bytearray()
                for chunk in r.iter_bytes(chunk_size=65536):
                    if allow_partial:
                        data.extend(chunk[: byte_limit - len(data)])
                        if len(data) == byte_limit:
                            break
                        continue
                    if len(data) + len(chunk) > byte_limit:
                        raise ValueError("Article exceeds 5 MB")
                    data.extend(chunk)
                if r.status_code >= 400:
                    if CHALLENGE.search(data.decode("utf-8", "ignore")[:4000]):
                        raise PublisherResponseError(
                            "Publisher blocked the fetch (bot challenge)", url
                        )
                    raise PublisherResponseError("Could not fetch article: HTTPStatusError", url)
                return bytes(data), url
        except httpx.HTTPError as exc:
            raise ValueError("Could not fetch article: " + type(exc).__name__) from None
    raise ValueError("Too many redirects")


def absolute(base, value):
    if not value:
        return None
    try:
        dest = urljoin(base, value.strip())
        if dest.startswith("https://d2r55xnwy6nx47.cloudfront.net/uploads/"):
            dest = dest.replace(
                "https://d2r55xnwy6nx47.cloudfront.net/uploads/",
                "https://www.quantamagazine.org/wp-content/uploads/",
                1,
            )
        canonical(dest)
        return dest
    except ValueError:
        return None


def is_credit(label):
    """Short image-credit lines such as "Kristina Armitage/Quanta Magazine"."""
    return 0 < len(label.split()) <= 12 and bool(CREDIT.match(label))


def is_end_matter(label):
    return bool(END_MATTER.match(label.strip()))


def _author_name(value):
    if isinstance(value, str) and value.strip():
        return value.strip()
    if isinstance(value, dict):
        return _author_name(value.get("name"))
    if isinstance(value, list):
        names = [n for n in (_author_name(v) for v in value) if n]
        return "; ".join(names) if names else None
    return None


def author_from_html(tree):
    for script in tree.xpath('//script[@type="application/ld+json"]/text()'):
        try:
            payload = json.loads(script)
        except (TypeError, ValueError, json.JSONDecodeError):
            continue
        stack = payload if isinstance(payload, list) else [payload]
        while stack:
            node = stack.pop()
            if not isinstance(node, dict):
                continue
            if name := _author_name(node.get("author")):
                return name
            for key in ("@graph", "mainEntity", "hasPart"):
                child = node.get(key)
                if isinstance(child, list):
                    stack.extend(child)
                elif isinstance(child, dict):
                    stack.append(child)
    for content in tree.xpath(
        '//meta[@name="author" or @property="author" or @property="article:author"]/@content'
    ):
        if name := _author_name(content):
            if not name.startswith("http"):
                return name
    byline = []
    for el in tree.xpath('//a[contains(@href,"/author/")]'):
        name = " ".join(el.itertext()).strip()
        if (
            name
            and name not in byline
            and 1 <= len(name.split()) <= 6
            and re.match(r"^[A-Za-z]", name)
            and "function" not in name
            and len(name) < 80
        ):
            byline.append(name)
    return "; ".join(byline) if byline else None


def _drop_medium_footer(doc):
    for node in doc.iter("p"):
        if not medium.FOOTER.fullmatch(" ".join(node.text_content().split())):
            continue
        previous = node.getprevious()
        if previous is not None and previous.tag == "hr":
            previous.drop_tree()
        node.drop_tree()
    for node in doc.xpath(".//img[@src]"):
        src = urlsplit(node.get("src"))
        if (not src.netloc or medium.is_medium(src.hostname or "")) and src.path == "/_/stat":
            node.drop_tree()


def _drop_graham_related(doc):
    for node in reversed(doc):
        if (node.tail or "").strip():
            return
        label = node.text_content().strip()
        if not label and not node.xpath("self::img|.//img"):
            continue
        if label.casefold() == "related:" and node.tag in {"p", "h1", "h2", "h3", "h4", "strong"}:
            node.drop_tree()
        elif node.tag == "p" and len(node) >= 2:
            br, heading = node[-2:]
            if (
                br.tag == "br"
                and not (br.tail or "").strip()
                and heading.tag == "strong"
                and heading.text_content().strip().casefold() == "related:"
                and not (heading.tail or "").strip()
            ):
                heading.drop_tree()
                br.drop_tree()
        return


def clean(markup, base, metadata=None):
    doc = html.fragment_fromstring(
        nh3.clean(
            markup,
            tags=ALLOWED,
            attributes={"a": {"href"}, "img": {"src", "alt"}},
            url_schemes={"http", "https"},
        ),
        create_parent="div",
    )
    for el in doc.xpath(".//img|.//a"):
        attr = "src" if el.tag == "img" else "href"
        value = absolute(base, el.get(attr))
        if value and not (el.tag == "img" and "turbifycdn.com" in value):
            el.set(attr, value)
        elif el.tag == "img":
            el.drop_tree()
        else:
            el.drop_tag()
    host = urlsplit(base).hostname or ""
    if medium.is_medium(host) or (metadata and metadata.get("medium")):
        _drop_medium_footer(doc)
    if host.removeprefix("www.") == "paulgraham.com":
        _drop_graham_related(doc)
    blocks = 0
    for node in list(doc):
        label = " ".join(node.text_content().split())
        if not label:
            continue
        if blocks < 6 and node.tag in ("p", "figcaption", "div", "span") and is_credit(label):
            node.drop_tree()
            continue
        blocks += 1
    if metadata:
        for i, node in enumerate(list(doc)):
            label = " ".join(node.text_content().split())
            if not label and node.tag != "img":
                continue
            if i < 6 and (
                label == metadata["title"]
                or label == "Listen to this essay"
                or (
                    label == "Introduction" and "quantamagazine.org" in (metadata.get("base") or "")
                )
                or re.match(r"^\d+ minute listen$|^This post is also available", label)
                or (node.tag == "img" and i < 3 and metadata.get("image_url"))
            ):
                node.drop_tree()
            elif i > 5 and is_end_matter(label):
                for rest in list(node.itersiblings()):
                    rest.drop_tree()
                node.drop_tree()
                break
    # Encode block breaks as text nodes so WebKit textContent has identical offsets.
    for el in doc.iterdescendants():
        if el.tag not in ("a", "em", "strong", "code", "img"):
            el.tail = "\n" + (el.tail or "").lstrip()
    markup = html.tostring(doc, encoding="unicode", method="html")[5:-6].strip()
    plain = html.fragment_fromstring(markup, create_parent="div").text_content()
    return markup, plain


def _medium_feed_item(*urls):
    post_id = medium.item_id(urls[0])
    if not post_id:
        return None
    for feed in dict.fromkeys(feed for url in urls for feed in medium.feed_urls(url)):
        try:
            raw_feed, _ = download(feed)
            for item in medium.feed_items(raw_feed):
                if post_id in (medium.item_id(item.get(key, "")) for key in ("guid", "link")):
                    return item
        except (ValueError, etree.XMLSyntaxError):
            continue
    return None


def _medium_fallback(url, base):
    data = {
        **medium.link_metadata(url),
        "base": url,
        "medium": True,
        "paywalled": True,
        "content_html": "",
        "preview_unavailable": True,
    }
    data["author"] = data.get("author") or medium.link_metadata(base).get("author")
    if item := _medium_feed_item(url, base):
        markup = item.get("encoded", "").strip()
        # Medium puts free articles in content:encoded. A locked item supplies a
        # description, sometimes alongside a continuation prompt in encoded HTML.
        locked = medium.feed_is_locked(markup)
        data.update(
            title=item.get("title") or data["title"],
            author=item.get("creator") or data["author"],
            content_html=medium.feed_preview(item.get("description", "")) if locked else markup,
            paywalled=locked,
            preview_unavailable=False,
        )
    return data


def scrape(url):
    base = url
    try:
        raw, base = download(url)
        if CHALLENGE.search(raw.decode("utf-8", "ignore")[:4000]):
            raise ValueError("Publisher blocked the fetch (bot challenge)")
        tree = html.fromstring(raw)
    except (ValueError, etree.ParserError) as exc:
        base = exc.url if isinstance(exc, PublisherResponseError) else base
        if medium.item_id(url) and any(
            medium.is_medium(urlsplit(link).hostname or "") for link in (url, base)
        ):
            return _medium_fallback(url, base)
        raise

    host = urlsplit(base).hostname or ""
    medium_page = (
        medium.is_medium(host)
        or any(
            "medium" in value.lower()
            for value in tree.xpath(
                '//meta[@property="al:ios:app_name" or @name="twitter:app:name:iphone"]/@content'
            )
        )
        or b"mediumcdn.com" in raw
        or medium.is_medium(urlsplit(url).hostname or "")
    )
    locked = medium_page and bool(medium.LOCKED.search(raw.decode("utf-8", "ignore")))
    meta = trafilatura.extract_metadata(raw, default_url=base)
    markup = (
        medium.public_preview(tree)
        if locked
        else trafilatura.extract(
            raw,
            url=base,
            output_format="html",
            include_comments=False,
            include_links=True,
            include_formatting=True,
            include_images=True,
        )
    )
    if locked and not markup:
        item = _medium_feed_item(url, base) or {}
        markup = medium.feed_preview(item.get("description", ""))
    if (
        medium_page
        and medium.item_id(url)
        and not locked
        and (not meta or not meta.title or not markup)
    ):
        return _medium_fallback(url, base)
    title = (meta.title if meta else None) or (
        medium.link_metadata(url).get("title") if locked else None
    )
    if not title or (not locked and not markup):
        raise ValueError("Could not extract article and title")
    if CHALLENGE.search(title):
        raise ValueError("Publisher blocked the fetch (bot challenge)")
    images = tree.xpath(
        '//meta[@property="og:image" or @name="twitter:image" or @property="twitter:image"]/@content'
    )
    host = urlsplit(base).hostname.removeprefix("www.") if urlsplit(base).hostname else ""
    author = (meta.author if meta else None) or author_from_html(tree) or HOST_AUTHORS.get(host)
    if locked and not author:
        author = medium.link_metadata(base).get("author") or medium.link_metadata(url).get("author")
    if author and "quantamagazine.org" in base:
        author = re.sub(
            r" (January|February|March|April|May|June|July|August|September|October|November|December)(?: [0-9]{1,2})?$",
            "",
            author,
        )
    return dict(
        title=title,
        author=author,
        published_at=meta.date if meta else None,
        image_url=absolute(base, (meta.image if meta else None) or next(iter(images), None)),
        content_html=markup,
        paywalled=locked,
        site_name=meta.sitename if meta else None,
        medium=medium_page,
        base=base,
    )


def prepare(url, **provided):
    host = urlsplit(canonical(url)).hostname or ""
    unverified_medium = medium.is_medium(host) or medium.ARTICLE_ID.search(urlsplit(url).path)
    has_content = provided.get("content_text") or provided.get("content_html")
    if has_content and not unverified_medium:
        data = {k: v for k, v in provided.items() if v}
    else:
        data = scrape(url)
        if not unverified_medium and not data.get("paywalled"):
            data.update({k: v for k, v in provided.items() if v})
    title = (data.get("title") or "").strip()
    if not title:
        raise ValueError("A title is required with supplied content")
    if CHALLENGE.search(title):
        raise ValueError("Publisher blocked the fetch (bot challenge)")
    markup = data.get("content_html") or "".join(
        f"<p>{escape(p)}</p>" for p in (data.get("content_text") or "").splitlines() if p.strip()
    )
    if len(markup.encode()) > LIMIT:
        raise ValueError("Article exceeds 5 MB")
    final = data.get("base", url)
    body, plain = clean(markup, final, data if "base" in data else None)
    count = len(plain.split())
    if count < 150 and not data.get("paywalled"):
        raise ValueError("Article must contain at least 150 words")
    date = data.get("published_at")
    if date:
        date = datetime.fromisoformat(date)
        if not date.tzinfo:
            date = date.replace(tzinfo=timezone.utc)
    key = canonical(final)
    excerpt = " ".join(plain.split())
    if len(excerpt) > 300:
        excerpt = (excerpt[:300].rsplit(" ", 1)[0] if " " in excerpt[:300] else excerpt[:300]) + "…"
    prepared = dict(
        url=key,
        source_domain=urlsplit(key).hostname,
        title=title,
        author=data.get("author"),
        published_at=date,
        image_url=absolute(final, data.get("image_url")),
        excerpt=data.get("excerpt") or excerpt,
        content_html=body,
        content_text=plain,
        word_count=count,
        paywalled=bool(data.get("paywalled")),
        reading_minutes=max(1, math.ceil(count / 230)),
    )
    if data.get("preview_unavailable"):
        prepared["preview_unavailable"] = True
    return prepared
