import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from pipeline.main import sync_articles
from pipeline.scraper import fetch_article
from pipeline.uploader import chunks, sync_uploads


class UploadTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.article = dict(id=12, title="Guide", body="<p>Start</p>",
                            html_url="https://support.optisigns.com/hc/en-us/articles/12-Guide")
        sync_articles([self.article], self.folder)
        self.client = MagicMock()
        self.client.vector_stores.create.return_value.id = "vs_test"
        self.files = self.client.vector_stores.files
        self.files.list.return_value = [SimpleNamespace(id="file-old", status="completed")]

    def state(self):
        return json.loads((self.folder / "upload_state.json").read_text())

    def test_specific_article(self):
        with patch("pipeline.scraper.fetch_json", return_value={"article": self.article}) as fetch:
            self.assertEqual(fetch_article(self.article["html_url"] + "?x=1#step"), self.article)
            fetch.assert_called_once_with("https://support.optisigns.com/api/v2/help_center/en-us/articles/12.json")
            with self.assertRaises(ValueError):
                fetch_article("https://example.org/hc/en-us/articles/12")

    def test_chunk_boundaries(self):
        head = "# Test\n\nArticle URL: https://support.optisigns.com/hc/1\n\n"
        body = "😃Ắ" * 1800 + "\n\nEnd."
        parts = list(chunks(head + body))
        self.assertGreater(len(parts), 1)
        self.assertTrue(all(len(p) <= 3800 and p.startswith(head.encode()) for p in parts))
        self.assertEqual("".join(p.decode()[len(head):] for p in parts), body)

    @patch("pipeline.uploader.index_part")
    def test_delta_and_failed_replacement(self, index):
        index.return_value = "file-old"
        self.assertEqual(sync_uploads(self.client, self.folder)["added"], 1)
        self.assertEqual(sync_uploads(self.client, self.folder)["skipped"], 1)
        index.assert_called_once()
        self.article["body"] = "<p>" + "x" * 4200 + "</p>"
        sync_articles([self.article], self.folder)
        index.side_effect = ["partial", RuntimeError("failed indexing")]
        with self.assertLogs(level="ERROR"):
            self.assertEqual(sync_uploads(self.client, self.folder)["failed"], 1)
        self.assertEqual(self.state()["articles"]["12"]["file_ids"], ["file-old"])
        self.files.delete.assert_called_once_with("partial", vector_store_id="vs_test")
        index.side_effect = ["part1", "part2"]
        report = sync_uploads(self.client, self.folder)
        self.assertEqual((report["updated"], report["chunks_indexed"]), (1, 2))
        self.files.delete.assert_called_with("file-old", vector_store_id="vs_test")
        self.assertCountEqual(self.state()["articles"]["12"]["file_ids"], ["part1", "part2"])
