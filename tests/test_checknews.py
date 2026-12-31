import gzip
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from checknews import __main__ as cli
from checknews import feeds, ranking, render
from checknews.feeds import Item

NOW = datetime(2026, 12, 30, 20, 17, tzinfo=timezone.utc)  # 日本時間 12/31 05:17

CONFIG = {
    "selection": {"per_category": 3, "per_source": 2, "lookback_hours": 48, "history_days": 14},
    "scoring": {"keywords": ["agent"]},
    "relevance": {"keywords": ["AI", "LLM"]},
    "categories": [
        {"id": "product", "name": "製品", "keywords": ["launches", "発表"]},
        {"id": "business", "name": "ビジネス", "keywords": ["funding", "EU"]},
    ],
    "sources": [
        {"name": "A", "url": "https://a.example/feed", "category": "product", "weight": 5},
        {"name": "B", "url": "https://b.example/feed", "category": "business", "weight": 1,
         "ai_only": True, "exclude_domains": ["x.com"]},
    ],
}


def item(title, url=None, source="A", hours=1, points=0):
    return Item(title, url or f"https://a.example/{abs(hash(title))}", source,
                NOW - timedelta(hours=hours), points)


def titles(items, seen=()):
    selected = ranking.select(items, CONFIG, NOW, list(seen))
    return {k: [i.title for i in v] for k, v in selected.items()}


class FeedTest(unittest.TestCase):
    def test_rss(self):
        body = """<rss><channel><item><title>A &amp;amp; B &lt;b&gt;x&lt;/b&gt;</title>
        <link>https://e.com/1</link><pubDate>Wed, 30 Dec 2026 00:00:00 GMT</pubDate></item>
        <item><title>bad</title><link>javascript:alert(1)</link>
        <pubDate>Wed, 30 Dec 2026 00:00:00 GMT</pubDate></item></channel></rss>""".encode()
        [only] = feeds.parse_feed(body, "S")
        self.assertEqual(only.title, "A & B x")
        self.assertTrue(only.date_only)

    def test_atom_prefers_published_and_alternate_link(self):
        body = b"""<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>T</title>
        <link rel="self" href="https://e.com/self"/><link rel="alternate" href="https://e.com/1"/>
        <updated>2026-12-30T10:00:00Z</updated><published>2026-12-29T10:00:00Z</published>
        </entry></feed>"""
        [only] = feeds.parse_feed(body, "S")
        self.assertEqual((only.url, only.published.day), ("https://e.com/1", 29))

    def test_arxiv_keeps_new_only(self):
        entry = """<item><title>{0}</title><link>https://arxiv.org/abs/{0}</link>
        <pubDate>Wed, 30 Dec 2026 00:00:00 -0500</pubDate>
        <x:announce_type>{0}</x:announce_type></item>"""
        body = ('<rss xmlns:x="u">' + entry.format("new") + entry.format("replace") + "</rss>").encode()
        self.assertEqual([i.title for i in feeds.parse_feed(body, "S")], ["new"])

    def test_unrequested_gzip_is_decompressed(self):
        self.assertEqual(feeds._gunzip(gzip.compress(b"<rss/>")), b"<rss/>")
        self.assertEqual(feeds._gunzip(b"<rss/>"), b"<rss/>")
        with mock.patch.object(feeds, "MAX_BYTES", 10), self.assertRaises(ValueError):
            feeds._gunzip(gzip.compress(b"x" * 1000))

    def test_rejects_entities(self):
        with self.assertRaises(ValueError):
            feeds.parse_feed(b'<!DOCTYPE a [<!ENTITY b "c">]><a/>', "S")

    def test_hackernews_without_url_links_to_discussion(self):
        body = json.dumps({"hits": [{"title": "Ask", "url": None, "objectID": "7",
                                     "created_at": "2026-12-30T10:00:00Z", "points": 5}]}).encode()
        [only] = feeds.parse_hackernews(body, "S")
        self.assertEqual(only.url, "https://news.ycombinator.com/item?id=7")


class RankingTest(unittest.TestCase):
    def test_keyword_boundaries(self):
        self.assertEqual(ranking.count_matches("Spain said", ["AI"]), 0)
        self.assertEqual(ranking.count_matches("最新AIを発表", ["AI", "発表"]), 2)

    def test_classification(self):
        result = titles([item("Startup gets funding"), item("Plain title")])
        self.assertEqual(result, {"product": ["Plain title"], "business": ["Startup gets funding"]})

    def test_filters_old_irrelevant_and_excluded(self):
        result = titles([
            item("Old news", hours=49),
            item("Cooking tips", source="B"),
            item("AI thread", "https://mobile.x.com/1", source="B"),
        ])
        self.assertEqual(result, {"product": [], "business": []})

    def test_deduplicates_url_title_and_history(self):
        result = titles(
            [
                item("Big model arrives", "https://www.a.example/1/?utm_source=rss"),
                item("Completely different words", "https://a.example/1", hours=2),
                item("Big model arrives!", "https://a.example/2", hours=3),
                item("Yesterday's topic", "https://a.example/3"),
            ],
            seen=[{"title": "whatever", "url": "https://a.example/3"}],
        )
        self.assertEqual(result["product"], ["Big model arrives"])

    def test_per_source_limit_keeps_newest(self):
        result = titles([item("Alpha", hours=3), item("Bravo", hours=2), item("Charlie", hours=1)])
        self.assertEqual(result["product"], ["Charlie", "Bravo"])


class PipelineTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for stream in ("stdout", "stderr"):
            patcher = mock.patch(f"sys.{stream}")
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_partial_failure_still_publishes_and_escapes(self):
        def fake(source, now, lookback):
            if source["name"] == "B":
                raise OSError("down")
            return [item("<script>alert(1)</script>", "https://a.example/1")]

        with mock.patch.object(feeds, "collect", fake):
            cli.collect(CONFIG, self.root / "data", NOW)
        self.assertEqual(render.build(self.root / "data", self.root / "site"), 1)
        page = (self.root / "site/index.html").read_text(encoding="utf-8")
        self.assertIn("2026年12月31日（木）", page)
        self.assertIn("取得できなかった情報源: B", page)
        self.assertNotIn("<script>alert", page)

    def test_total_failure_keeps_existing_data(self):
        with mock.patch.object(feeds, "collect", side_effect=OSError("down")):
            with self.assertRaises(SystemExit):
                cli.collect(CONFIG, self.root / "data", NOW)
        self.assertFalse((self.root / "data").exists())


if __name__ == "__main__":
    unittest.main()
