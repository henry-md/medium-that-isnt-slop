"""Medium's public article and feed formats."""

import re
from html import escape
from urllib.parse import unquote, urlsplit

from lxml import etree, html

ARTICLE_ID = re.compile(r"-([a-f0-9]{12})/?$")
PERMALINK_ID = re.compile(r"^/p/([a-f0-9]{12})/?$")
LOCKED = re.compile(
    r"Member.only story|This (?:story|article) is (?:for|only available to) Medium members"
    r'|"(?:isLocked|isMetered|locked|isMemberOnly)"\s*:\s*true'
    r'|"isAccessibleForFree"\s*:\s*(?:false|"false")'
    r'|"visibility"\s*:\s*"(?:LOCKED|UNLISTED_LOCKED)"'
    r"""|data-testid=["']paywall(?:-container)?["']""",
    re.I,
)
CONTINUE = re.compile(r"Continue reading on\s+.+$", re.I | re.S)
FOOTER = re.compile(
    r".+ was originally published in .+ on Medium, where people are continuing "
    r"the conversation by highlighting and responding to this story\.?",
    re.I,
)
PAYWALL = re.compile(
    r"Read the full story|Unlock (?:this|the full) story|"
    r"(?:Become a member|Upgrade to (?:a )?member(?:ship)?) to (?:continue reading|read (?:this|the full) story)"
    r"(?: on Medium)?[.!]?",
    re.I,
)
HIDDEN_STYLE = re.compile(
    r"(?:^|;)\s*(?:display\s*:\s*none|visibility\s*:\s*hidden|content-visibility\s*:\s*hidden)\b",
    re.I,
)


def is_medium(host):
    return host == "medium.com" or host.endswith(".medium.com")


def feed_url(url):
    return next(feed_urls(url), None)


def feed_urls(url):
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    if not is_medium(host):
        return
    path = parsed.path.strip("/").split("/")
    if profile := next((part for part in path if part.startswith("@") and len(part) > 1), None):
        yield f"https://medium.com/feed/{profile}"
    if host in ("medium.com", "www.medium.com"):
        if (
            path[0]
            and not path[0].startswith("@")
            and path[0] not in ("p", "feed")
            and not ARTICLE_ID.search(path[0])
        ):
            yield f"https://medium.com/feed/{path[0]}"
    else:
        yield f"https://{host}/feed"


def feed_items(raw):
    root = etree.fromstring(raw, parser=etree.XMLParser(resolve_entities=False, no_network=True))
    for node in root.xpath("//channel/item"):
        yield {etree.QName(el).localname: el.text or "" for el in node if isinstance(el.tag, str)}


def item_id(value):
    if re.fullmatch(r"[a-f0-9]{12}", value):
        return value
    try:
        path = urlsplit(value).path
    except ValueError:
        return None
    match = ARTICLE_ID.search(path) or PERMALINK_ID.fullmatch(path)
    return match.group(1) if match else None


def link_metadata(url):
    path = urlsplit(url).path.rstrip("/")
    post_id = item_id(url)
    if not post_id:
        return {}
    slug = path.rsplit("/", 1)[-1].removesuffix("-" + post_id)
    title = " ".join(unquote(slug).replace("-", " ").split())
    profile = next((unquote(part) for part in path.split("/") if part.startswith("@")), None)
    return {
        "title": title[:1].upper() + title[1:] if title and title != post_id else "Medium article",
        "author": profile,
    }


def preview_text(value):
    return CONTINUE.sub("", " ".join(value.split())).strip()[:1000]


def preview_paragraph(value):
    text = preview_text(value)
    return f"<p>{escape(text)}</p>" if text else ""


def feed_preview(description):
    doc = html.fragment_fromstring(description, create_parent="div")
    snippets = doc.find_class("medium-feed-snippet")
    if snippets:
        return preview_paragraph(" ".join(el.text_content() for el in snippets))
    for node in doc.find_class("medium-feed-link"):
        node.drop_tree()
    return preview_paragraph(doc.text_content())


def feed_is_locked(markup):
    if not markup or LOCKED.search(markup):
        return True
    doc = html.fragment_fromstring(markup, create_parent="div")
    if doc.find_class("medium-feed-link"):
        return True
    for node in doc.iter("p", "a"):
        text = " ".join(node.text_content().split())
        if CONTINUE.fullmatch(text) or PAYWALL.fullmatch(text):
            return True
    return False


def _hidden(node):
    return (
        node.tag in ("template", "script", "style", "noscript", "header", "footer", "aside", "nav")
        or any(attr in node.attrib for attr in ("hidden", "inert"))
        or node.get("aria-hidden") == "true"
        or HIDDEN_STYLE.search(node.get("style", ""))
    )


def public_preview(tree):
    # A member badge says the story is locked. Only an actual paywall boundary
    # lets us identify which DOM paragraphs form the public preview.
    article = tree.find(".//article")
    if article is not None and not any(map(_hidden, (*article.iterancestors(), article))):
        for node in list(article.iterdescendants()):
            if _hidden(node):
                node.drop_tree()
        paragraphs = []
        for event, node in etree.iterwalk(article, events=("start", "end")):
            if event == "start" and node.tag == "h1":
                paragraphs.clear()
            if event == "start" and node.get("data-testid") in {"paywall", "paywall-container"}:
                return "".join(paragraphs) or metadata_preview(tree)
            if event != "end" or node.tag not in ("p", "h2", "h3", "h4", "button", "a"):
                continue
            text = " ".join(node.text_content().split())
            if PAYWALL.fullmatch(text):
                return "".join(paragraphs) or metadata_preview(tree)
            if node.tag == "p" and text and not LOCKED.fullmatch(text):
                if cleaned := preview_text(text):
                    paragraphs.append(
                        html.tostring(node, encoding="unicode", with_tail=False)
                        if cleaned == text
                        else preview_paragraph(cleaned)
                    )
    return metadata_preview(tree)


def metadata_preview(tree):
    for key in ('@property="og:description"', '@name="description"', '@name="twitter:description"'):
        for description in tree.xpath(f"//head/meta[{key}]/@content"):
            if preview := preview_paragraph(description):
                return preview
    return ""
