"""Fetch publisher metadata for external chat cards without importing the article."""

from concurrent.futures import ThreadPoolExecutor, wait
from urllib.parse import urlsplit

import httpx
from lxml import etree, html

from . import scraper

POOL = ThreadPoolExecutor(max_workers=8, thread_name_prefix="preview")
BATCH_TIMEOUT = 4.0


def base_card(url):
    domain = urlsplit(url).hostname
    return {
        "id": None,
        "url": url,
        "title": None,
        "author": None,
        "site_name": domain,
        "source_domain": domain,
        "image_url": None,
        "excerpt": None,
    }


def fetch_metadata(url):
    try:
        raw, base = scraper.download(url, timeout=2, byte_limit=384 * 1024, allow_partial=True)
        if scraper.CHALLENGE.search(raw[:4000].decode("utf-8", "ignore")):
            return {}
        tree = html.fromstring(raw)
    except (ValueError, httpx.InvalidURL, etree.LxmlError):
        return {}

    meta = {}
    for tag in tree.xpath("//head/meta[@content]"):
        key = tag.get("property") or tag.get("name") or ""
        meta.setdefault(key.casefold(), tag.get("content"))

    def first(values, limit):
        for value in values:
            if value and (cleaned := " ".join(value.split())):
                return cleaned[:limit]
        return None

    title = first(
        [
            meta.get("og:title"),
            meta.get("twitter:title"),
            tree.xpath("string((//article//h1 | //main//h1 | //h1)[1])"),
            tree.findtext(".//head/title"),
        ],
        300,
    )
    if title and scraper.CHALLENGE.search(title):
        return {}
    image = first(
        [
            meta.get("og:image:secure_url"),
            meta.get("og:image"),
            meta.get("twitter:image"),
            meta.get("twitter:image:src"),
        ],
        2048,
    )
    host = urlsplit(base).hostname or ""
    return {
        "title": title,
        "author": first(
            [scraper.author_from_html(tree), scraper.HOST_AUTHORS.get(host.removeprefix("www."))],
            200,
        ),
        "site_name": first([meta.get("og:site_name"), meta.get("application-name"), host], 150),
        "image_url": scraper.absolute(base, image),
        "excerpt": first(
            [meta.get("og:description"), meta.get("description"), meta.get("twitter:description")],
            350,
        ),
    }


def enrich(cards):
    """Bound total tool wait even if a publisher or DNS stalls."""
    pending = {
        POOL.submit(fetch_metadata, card["url"]): card
        for card in cards
        if card["id"] is None and not card.get("title")
    }
    done, remaining = wait(pending, timeout=BATCH_TIMEOUT)
    for future in done:
        pending[future].update({k: v for k, v in future.result().items() if v})
    for future in remaining:
        future.cancel()
