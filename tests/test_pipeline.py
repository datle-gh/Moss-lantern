import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pipeline.converter import to_markdown
from pipeline.main import sync_articles
from pipeline.scraper import fetch_articles


def article(i=1):
    return {"id": i, "title": "Example", "html_url": f"https://example.com/{i}", "body": '<nav>Menu</nav><h2>Steps</h2><p><a href="/guide">Guide</a></p><pre><code>print(1)\n  x = 2</code></pre>', "updated_at": "2026-01-01"}


class PipelineTests(unittest.TestCase):
    def test_markdown_preserves_structure(self):
        result = to_markdown(article())
        for expected in ["## Steps", "[Guide](/guide)", "```", "print(1)\n  x = 2", "Article URL: https://example.com/1"]:
            self.assertIn(expected, result)
        self.assertNotIn("Menu", result)

    def test_changes_and_file_recovery(self):
        with tempfile.TemporaryDirectory() as directory:
            item = article()
            self.assertEqual(sync_articles([item], directory)["added"], 1)
            path = next((Path(directory) / "articles").glob("*.md"))
            timestamp = path.stat().st_mtime_ns
            self.assertEqual(sync_articles([item], directory)["skipped"], 1)
            self.assertEqual(path.stat().st_mtime_ns, timestamp)
            item["body"] += "<p>Changed</p>"
            self.assertEqual(sync_articles([item], directory)["updated"], 1)
            path.unlink()
            self.assertEqual(sync_articles([item], directory)["updated"], 1)
            self.assertTrue(path.exists())

    @patch("pipeline.scraper.fetch_json")
    def test_pagination_deduplicates(self, fetch):
        fetch.side_effect = [{"articles": [article(1)], "next_page": "https://support.optisigns.com/page2"}, {"articles": [article(1), article(2)], "next_page": None}]
        self.assertEqual([a["id"] for a in fetch_articles(2)], [1, 2])

    @patch("pipeline.scraper.fetch_json", return_value={"articles": [], "next_page": None})
    def test_insufficient_articles_fails(self, fetch):
        with self.assertRaises(ValueError):
            fetch_articles(30)

    def test_bad_content_does_not_commit_state(self):
        with tempfile.TemporaryDirectory() as directory:
            item = article()
            item["body"] = ""
            with self.assertRaises(ValueError):
                sync_articles([item], directory)
            self.assertFalse((Path(directory) / "state.json").exists())


if __name__ == "__main__":
    unittest.main()
