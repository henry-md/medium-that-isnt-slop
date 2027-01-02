"""Conservative checks on shared suggestions. Personal tags belong to the reader."""

import re
from urllib.parse import urlsplit

GENRES = {"fiction", "sci-fi", "science-fiction", "short-fiction", "short-stories", "fantasy"}
# Use only catalog evidence here. Personal classifications must never affect another reader.
SHARED_GENRE = """EXISTS (
    SELECT 1 FROM article_tags g JOIN tags genre ON genre.id=g.tag_id
    WHERE g.article_id=a.id AND genre.owner_user_id IS NULL AND genre.slug=ANY(%(genres)s)
) AS has_genre"""
FICTION_LABEL = re.compile(
    r"^(?:\[?(?:(?:science|short|flash) )?fiction(?:\]|:|\s*[-|]|\n|$)|"
    r"(?:a |an original )?(?:sci[ -]?fi |science fiction )?short story\b|"
    r"you can (?:now )?buy this story\b)|\b(?:a short story|an original short story)$",
    re.I,
)
# Weak matches often reflect incidental words ("writing" a file, "startup" time).
# Check the opening for subject evidence before publishing these suggestions.
TOPIC_TERMS = {
    "psychology": r"psych\w*|cogniti\w*|mind\w*|emotion\w*|behaviou?r\w*|brain\w*|mental|imagination|decision\w*",
    "business": r"business\w*|compan(?:y|ies)|management|managers?|revenue|customers?|sales|profits?|marketing",
    "startups": r"startups?|founders?|venture capital|entrepreneur\w*|fundraising|seed round",
    "networking": r"network\w*|dns|tcp(?:dump)?|udp|https?(?!:)|sockets?|routing|wi-?fi|ethernet|internet protocols?",
    "mathematics": r"math(?:emat\w*)?|geometry|algebra\w*|theorem\w*|proofs?|probability|equations?|conjecture\w*",
    "writing": r"essays?|authors?|draft\w*|prose|editing|documentation|man pages?|revising|writing (?:well|advice|style)",
}


def likely_fiction(article):
    host = article["source_domain"].lower().removeprefix("www.")
    path = urlsplit(article["url"]).path.lower().split("/")
    # qntm also publishes essays. Defer ambiguous pages to review instead of
    # inferring an academic subject from a story's premise.
    if article.get("has_genre") or host == "qntm.org" or GENRES.intersection(path):
        return True
    return any(
        FICTION_LABEL.search(text.strip())
        for text in (article["title"], article["excerpt"], article["content_text"][:512])
    )


def tag_warning(article, slug, similarity=None):
    """Return a review reason, or None. A reviewed topic can be assigned explicitly later."""
    if likely_fiction(article):
        if slug not in GENRES:
            return "Possible fiction. Review the subject before adding a topic."
    elif similarity is not None and similarity < 0.60 and slug in TOPIC_TERMS:
        # In technical prose, a writer may be a process and memory may be RAM.
        if slug == "psychology" and re.search(r"\b(memory|thoughts?)\b", article["title"], re.I):
            return None
        if slug == "writing" and re.search(r"\b(writers?|writing)\b", article["title"], re.I):
            return None
        opening = " ".join(
            (article["title"], article["excerpt"][:1024], article["content_text"][:6000])
        )
        if not re.search(rf"\b(?:{TOPIC_TERMS[slug]})\b", opening, re.I):
            return "Weak match without supporting terms in the opening."
    return None
