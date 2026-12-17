"""Convert Zendesk HTML to Markdown while preserving relative links and code."""

from bs4 import BeautifulSoup
from markdownify import markdownify


def to_markdown(article):
    """Return a title, source URL and cleaned body separated by blank lines.

    The uploader repeats the first two fields in each chunk for citations.
    Raise ValueError if removing navigation and ads leaves no usable content.
    """
    soup = BeautifulSoup(article.get("body") or "", "html.parser")
    for tag in soup.select("script, style, nav, aside, footer, .advertisement, .ads, [role=navigation]"):
        tag.decompose()
    body = markdownify(str(soup), heading_style="ATX", bullets="-", wrap=False).strip()
    if not body:
        raise ValueError(f"Article {article['id']} has no usable content")
    title = " ".join(article["title"].split())
    return f"# {title}\n\nArticle URL: {article['html_url']}\n\n{body}\n"
