import json
import re
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen


def fetch_article(reference, locale="en-us"):
    """Accept a Zendesk ID or public Help Center URL, never a custom API host."""
    if re.fullmatch(r"[0-9]+", reference):
        article_id = reference
    else:
        url = urlparse(reference)
        match = re.fullmatch(r"/hc/(?:([a-zA-Z-]+)/)?articles/([0-9]+)(?:-[^/]*)?/?", url.path)
        if url.scheme != "https" or url.netloc != "support.optisigns.com" or not match:
            raise ValueError("Expected a numeric ID or an OptiSigns support article URL")
        locale = (match[1] or locale).lower()
        article_id = match[2]
    endpoint = f"https://support.optisigns.com/api/v2/help_center/{locale}/articles/{article_id}.json"
    article = fetch_json(endpoint)["article"]
    if str(article["id"]) != article_id or article.get("draft"):
        raise ValueError(f"Unexpected or unpublished article {article_id}")
    return article


def fetch_json(url):
    """Decode JSON, retrying network errors, rate limits and server errors twice."""
    for attempt in range(3):
        try:
            request = Request(url, headers={"User-Agent": "moss-lantern/0.1", "Accept": "application/json"})
            with urlopen(request, timeout=30) as response:
                return json.load(response)
        except HTTPError as error:
            if error.code != 429 and error.code < 500:
                raise
            if attempt == 2:
                raise
            retry_after = error.headers.get("Retry-After", "")
            delay = min(int(retry_after), 60) if retry_after.isdigit() else 2 ** attempt
            time.sleep(delay)
        except (URLError, TimeoutError):
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)


def fetch_articles(limit=30, locale="en-us"):
    """Return exactly the requested number of unique published articles.

    Reject unexpected pagination hosts, repeated pages and incomplete results
    so the caller can distinguish a failed scrape from an unchanged collection.
    """
    url = "https://support.optisigns.com/api/v2/help_center/" + locale + "/articles.json?" + urlencode({"per_page": 100})
    articles, ids, pages = [], set(), set()
    while url and len(articles) < limit:
        if url in pages:
            raise ValueError("Pagination loop detected")
        if urlparse(url).scheme != "https" or urlparse(url).netloc != "support.optisigns.com":
            raise ValueError("Unexpected pagination URL")
        pages.add(url)
        payload = fetch_json(url)
        for article in payload["articles"]:
            if article.get("draft") or article["id"] in ids:
                continue
            ids.add(article["id"])
            articles.append(article)
            if len(articles) == limit:
                break
        url = payload.get("next_page")
    if len(articles) < limit:
        raise ValueError(f"Requested {limit} articles, but only found {len(articles)}")
    return articles
