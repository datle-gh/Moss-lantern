"""Run one scrape and optionally sync the local collection to OpenAI.

Run from the project root with python -m pipeline.main. Scrape state is
independent of upload state so a failed upload can be retried separately.
"""

import argparse
import hashlib
import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path

from .converter import to_markdown
from .scraper import fetch_article, fetch_articles
from .storage import atomic_write


def sync_articles(articles, data_dir):
    """Write new or changed Markdown, repair missing files and return run counts.

    Article IDs keep filenames stable across title changes. Articles outside
    the current selection remain in the manifest for future uploads.
    """
    data_dir = Path(data_dir)
    state_path = data_dir / "state.json"
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {"version": 1, "articles": {}}

    if state.get("version") != 1 or not isinstance(state.get("articles"), dict):
        raise ValueError("Unsupported or invalid state file")

    prepared = [(article, to_markdown(article)) for article in articles]
    counts = {
        "fetched": len(prepared), 
        "added": 0, "updated": 0, 
        "skipped": 0
    }
    for article, markdown in prepared:
        key = str(article["id"])
        digest = hashlib.sha256(markdown.encode("utf-8")).hexdigest()
        previous = state["articles"].get(key)

        slug = re.sub(r"[^a-z0-9]+", "-", article["title"].lower()).strip("-")[:80] or "article"

        filename = previous["filename"] if previous else f"{key}-{slug}.md"
        if Path(filename).name != filename:
            raise ValueError("Invalid filename in state")
            
        target = data_dir / "articles" / filename
        intact = target.exists() and hashlib.sha256(target.read_bytes()).hexdigest() == digest
        status = "added" if previous is None else "updated" if previous["content_hash"] != digest or not intact else "skipped"
        if status != "skipped":
            atomic_write(target, markdown)
        counts[status] += 1
        state["articles"][key] = {
            "filename": filename, 
            "content_hash": digest, 
            "url": article["html_url"], 
            "source_updated_at": article.get("updated_at")
        }

    atomic_write(state_path, json.dumps(state, ensure_ascii=False, indent=2) + "\n")

    report = {"completed_at": datetime.now(timezone.utc).isoformat(), **counts}

    atomic_write(data_dir / "last_run.json", json.dumps(report, indent=2) + "\n")

    return report


def main():
    """Parse the article selection and return the job exit code."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, help="Fetch this many recent articles in addition to --article")
    parser.add_argument("--article", action="append", default=[], help="Article ID or URL (repeatable)")
    parser.add_argument("--auto-upload", action="store_true", help="Upload when an API key is configured")
    parser.add_argument(
        "--upload", action=argparse.BooleanOptionalAction,
        help="Force or disable OpenAI upload, overriding --auto-upload",
    )
    parser.add_argument("--locale", default="en-us")
    parser.add_argument("--data-dir", type=Path, default=Path("data"))

    args = parser.parse_args()

    if (args.limit is not None and args.limit < 1) or not re.fullmatch(r"[a-z]{2}(?:-[a-z]{2})?", args.locale):
        parser.error("limit must be positive and locale must look like en-us")

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    try:
        limit = args.limit if args.limit is not None else (0 if args.article else 30)
        articles = fetch_articles(limit, args.locale) if limit else []
        articles.extend(fetch_article(ref, args.locale) for ref in args.article)
        unique = {str(article["id"]): article for article in articles}
        report = sync_articles(unique.values(), args.data_dir)
    except Exception:
        logging.exception("Scrape failed; no successful run report generated")
        return 1

    logging.info(json.dumps(report))
    if args.auto_upload and args.upload is None:
        from .uploader import get_api_key
        args.upload = bool(get_api_key())
        if not args.upload:
            logging.info("No OpenAI API key configured. Skipping upload.")

    if args.upload:
        from .uploader import run_upload
        return run_upload(args.data_dir)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
