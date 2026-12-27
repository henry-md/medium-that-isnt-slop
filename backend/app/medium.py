"""Medium's public article and feed formats."""

import re
from html import escape
from urllib.parse import urlsplit

from lxml import etree

ARTICLE_ID = re.compile(r"-([a-f0-9]{12})(?:/)?$")
LOCKED = re.compile(
    r"Member.only story|This (?:story|article) is (?:for|only available to) Medium members"
    r'|"(?:isLocked|isMetered|locked|isMemberOnly)"\s*:\s*true'
    r'|"isAccessibleForFree"\s*:\s*(?:false|"false")'
    r'|"visibility"\s*:\s*"(?:LOCKED|UNLISTED_LOCKED)"',
    re.I,
)


def is_medium(host):
    return host == "medium.com" or host.endswith(".medium.com")


def feed_url(url):
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    if not is_medium(host):
        return None
    path = parsed.path.strip("/").split("/")
    if host in ("medium.com", "www.medium.com"):
        if not path[0] or ARTICLE_ID.search(path[0]):
            return None
        return f"https://medium.com/feed/{path[0]}"
    return f"https://{host}/feed"


def feed_items(raw):
    root = etree.fromstring(raw, parser=etree.XMLParser(resolve_entities=False, no_network=True))
    for node in root.xpath("//channel/item"):
        yield {etree.QName(el).localname: el.text or "" for el in node if isinstance(el.tag, str)}


def public_preview(tree):
    description = tree.xpath('//meta[@property="og:description" or @name="description"]/@content')
    return "<p>" + escape(description[0].strip()[:1000] if description else "") + "</p>"
