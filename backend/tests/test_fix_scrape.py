import pytest

from app import library, scraper
from app.db import db

POST_ID = "012345abcdef"
PROFILE_POST = f"https://medium.com/@ada/a-lesson-in-debugging-{POST_ID}"
PUBLICATION_POST = f"https://medium.com/example/a-lesson-in-debugging-{POST_ID}"
PROFILE_FEED = "https://medium.com/feed/@ada"
PUBLICATION_FEED = "https://medium.com/feed/example"


def mock_download(monkeypatch, pages):
    calls = []

    def download(url):
        calls.append(url)
        if url not in pages:
            raise ValueError("Publisher blocked the fetch (bot challenge)")
        return pages[url].encode(), url

    monkeypatch.setattr(scraper, "download", download)
    return calls


def feed(*, description="", body="", link=PROFILE_POST):
    return f"""<rss xmlns:content="http://purl.org/rss/1.0/modules/content/"
        xmlns:dc="http://purl.org/dc/elements/1.1/">
        <channel><item><title>A Lesson in Debugging</title>
        <link>{link}</link><guid>{link}</guid><dc:creator>Ada Example</dc:creator>
        <description><![CDATA[{description}]]></description>
        <content:encoded><![CDATA[{body}]]></content:encoded>
        </item></channel></rss>"""


@pytest.mark.parametrize(
    "url,feed_url",
    [
        (PUBLICATION_POST, PUBLICATION_FEED),
        (PROFILE_POST, PROFILE_FEED),
    ],
)
def test_qa6_01_blocked_old_medium_post_is_added(client, monkeypatch, url, feed_url):
    unrelated = feed(link="https://medium.com/@example/another-story-000000000000")
    calls = mock_download(monkeypatch, {feed_url: unrelated})
    response = client.post("/api/articles", json={"url": url})
    assert response.status_code == 200, response.text
    article = library.detail(response.json()["article_id"], True, include_text=True)
    assert article["url"] == url
    assert article["title"] == "A lesson in debugging"
    assert article["author"] == ("@ada" if url == PROFILE_POST else None)
    assert article["paywalled"] and article["word_count"] == 0
    assert article["content_text"] == article["content_html"] == article["excerpt"] == ""
    assert feed_url in calls


def test_qa6_01_profile_feed_can_supply_a_preview(monkeypatch):
    calls = mock_download(monkeypatch, {PROFILE_FEED: feed(description="A public subtitle.")})
    result = scraper.prepare(PROFILE_POST)
    assert calls == [PROFILE_POST, PROFILE_FEED]
    assert result["url"] == PROFILE_POST
    assert result["title"] == "A Lesson in Debugging"
    assert result["author"] == "Ada Example"
    assert result["content_text"] == "A public subtitle."
    assert result["paywalled"]


def test_qa6_01_tries_redirected_author_feed_after_publication_miss(monkeypatch):
    calls = []

    def download(url):
        calls.append(url)
        if url == PUBLICATION_POST:
            raise scraper.PublisherResponseError("Blocked", PROFILE_POST)
        if url == PROFILE_FEED:
            return feed(description="A public subtitle.").encode(), url
        return b"<rss><channel/></rss>", url

    monkeypatch.setattr(scraper, "download", download)
    result = scraper.prepare(PUBLICATION_POST)
    assert calls == [PUBLICATION_POST, PUBLICATION_FEED, PROFILE_FEED]
    assert result["url"] == PUBLICATION_POST
    assert result["content_text"] == "A public subtitle."


def test_qa6_01_rescrape_preserves_body_when_public_sources_are_unavailable(client, monkeypatch):
    words = ("A public explanation of a programming technique. " * 50).strip()
    mock_download(monkeypatch, {PROFILE_FEED: feed(body=f"<p>{words}</p>")})
    article_id = library.add_article(PROFILE_POST)["article_id"]
    mock_download(monkeypatch, {})
    result = library.rescrape(article_id)
    assert result["preview_unavailable"] and not result["changed"]
    article = library.detail(article_id, True, include_text=True)
    assert article["content_text"] == words
    assert article["paywalled"] is False


@pytest.mark.parametrize(
    "description",
    [
        '<p class="medium-feed-snippet">Public subtitle.</p>'
        '<p class="medium-feed-link"><a href="/">Continue reading on Example »</a></p>',
        'Public subtitle.<a href="/">Continue reading on Example »</a>',
        "Public subtitle.Continue reading on Example »",
    ],
)
def test_qa6_02_feed_preview_drops_continuation(monkeypatch, description):
    mock_download(monkeypatch, {PROFILE_FEED: feed(description=description)})
    result = scraper.prepare(PROFILE_POST)
    assert result["paywalled"] is True
    assert result["content_text"] == result["excerpt"] == "Public subtitle."
    assert result["content_html"] == "<p>Public subtitle.</p>"


def test_qa6_02_fetchable_page_keeps_only_visible_pre_paywall_paragraphs(monkeypatch):
    page = """<html><head><title>A Lesson in Debugging</title>
      <meta property="og:description" content="Public subtitle.">
      <script type="application/ld+json">{"isAccessibleForFree":false,
        "articleBody":"Private serialized text."}</script>
      </head><body><article>
        <h1>A Lesson in Debugging</h1><p>Member-only story</p>
        <p>First public paragraph.</p><div hidden><p>Hidden paragraph.</p></div>
        <section><p>Second <em>public</em> paragraph.</p>
          <div><h2>Read the full story</h2><p>Become a member to continue reading.</p></div>
          <p>Private paragraph after the wall.</p>
        </section>
      </article></body></html>"""
    calls = mock_download(monkeypatch, {PROFILE_POST: page})
    result = scraper.prepare(PROFILE_POST)
    assert calls == [PROFILE_POST]
    assert result["paywalled"] is True
    assert result["content_text"] == "First public paragraph.\nSecond public paragraph."
    assert result["content_html"].endswith("<p>Second <em>public</em> paragraph.</p>")
    assert result["excerpt"] == "First public paragraph. Second public paragraph."


def test_qa6_02_ambiguous_page_boundary_uses_only_metadata(monkeypatch):
    page = """<html><head><title>A Lesson in Debugging</title>
      <meta property="og:description" content="Public subtitle.">
      <script type="application/ld+json">{"isAccessibleForFree":false}</script>
      </head><body><article><h1>A Lesson in Debugging</h1>
        <p>Member-only story</p><p>Paragraph with no verified public boundary.</p>
      </article></body></html>"""
    mock_download(monkeypatch, {PROFILE_POST: page})
    result = scraper.prepare(PROFILE_POST)
    assert result["content_text"] == "Public subtitle."
    assert result["paywalled"]


def test_qa6_02_locked_page_without_metadata_uses_feed_description(monkeypatch):
    page = """<html><head><title>A Lesson in Debugging</title></head><body>
    <article><div data-testid="paywall"><p>Private page text.</p></div></article></body></html>"""
    mock_download(
        monkeypatch,
        {
            PROFILE_POST: page,
            PROFILE_FEED: feed(
                description="A public subtitle.",
                body="<p>Body that cannot be trusted once the page is confirmed locked.</p>",
            ),
        },
    )
    result = scraper.prepare(PROFILE_POST)
    assert result["paywalled"] is True
    assert result["content_text"] == "A public subtitle."


def test_qa6_03_free_medium_feed_drops_footer_and_keeps_body(monkeypatch):
    paragraph = "Debugging is easier with a small reproducible example and a focused test. "
    body = "<p>" + paragraph * 14 + "</p><p>Save a copy of your failing test.</p>"
    markup = (
        body + '<img src="https://medium.com/_/stat?event=post.clientViewed" width="1" height="1">'
        '<hr><p><a href="/example">A Lesson in Debugging</a> was originally published in '
        '<a href="/example">Example</a> on Medium, where people are continuing the conversation '
        "by highlighting and responding to this story.</p>"
    )
    mock_download(monkeypatch, {PROFILE_FEED: feed(body=markup)})
    result = scraper.prepare(PROFILE_POST)
    assert result["paywalled"] is False
    assert result["content_text"].startswith(paragraph)
    assert result["content_text"].endswith("Save a copy of your failing test.")
    assert "originally published" not in result["content_html"]
    assert "/_/stat" not in result["content_html"]
    assert "<hr>" not in result["content_html"]


def test_rescrape_removes_medium_footer_from_existing_article(client, monkeypatch):
    words = ("A public explanation of a programming technique. " * 50).strip()
    mock_download(monkeypatch, {PROFILE_FEED: feed(body=f"<p>{words}</p>")})
    article_id = library.add_article(PROFILE_POST)["article_id"]
    # Simulate a row stored by the old cleaner, then reload the same public feed.
    footer = (
        "A Lesson in Debugging was originally published in Example on Medium, where people "
        "are continuing the conversation by highlighting and responding to this story."
    )
    with db() as connection:
        connection.execute(
            "UPDATE articles SET content_text = content_text || %s, "
            "content_html = content_html || %s WHERE id = %s",
            ("\n" + footer, f"<p>{footer}</p>", article_id),
        )
    mock_download(monkeypatch, {PROFILE_FEED: feed(body=f"<p>{words}</p><p>{footer}</p>")})
    result = library.rescrape(article_id)
    assert result["changed"] and result["article_id"] == article_id
    article = library.detail(article_id, True, include_text=True)
    assert article["content_text"] == words
    assert footer not in article["content_html"]


@pytest.mark.parametrize("ending", ["<br><strong>Related:</strong>", "</p><h3>Related:</h3><p>"])
def test_qa6_04_graham_drops_only_dangling_related_heading(ending):
    url = "https://www.paulgraham.com/makersschedule.html"
    body = (
        "<p><strong>Related:</strong> A point I return to later.</p>"
        "<p>Thanks to everyone for reading drafts of this." + ending + "</p>"
    )
    markup, plain = scraper.clean(body, url, {"title": "Example essay", "base": url})
    assert plain.count("Related:") == 1
    assert plain.rstrip().endswith("Thanks to everyone for reading drafts of this.")
    assert markup.count("Related:") == 1
