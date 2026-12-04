"""Offline regressions for request identity and fail-closed RSS ingestion."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
_original_exists = Path.exists
with patch.object(Path, "exists", lambda p: False if p.name == ".env" else _original_exists(p)):
    from sources import rss


class RssLiveAuditTests(unittest.TestCase):
    def test_mandatory_feeds_have_hosted_runner_coverage(self):
        self.assertEqual({domain for _, domain, _ in rss.RSS_FEEDS},
                         {'bbc.co.uk', 'theguardian.com', 'skysports.com'})

    def test_feed_request_identifies_rss_client_not_browser(self):
        client_type = httpx.Client
        feed_url = "https://www.theguardian.com/football/rss"

        def serve(request):
            # Live differential: Chrome UA receives 403; RSS-reader UA receives XML.
            if request.headers["user-agent"] != "KickOdds/1.0 RSS reader":
                return httpx.Response(403, text="Forbidden")
            return httpx.Response(200, content=b"<rss><channel><item><title>Team news</title><link>https://www.theguardian.com/football/team-news</link><pubDate>Thu, 03 Dec 2026 06:00:00 GMT</pubDate></item></channel></rss>")

        def client(**kwargs):
            return client_type(transport=httpx.MockTransport(serve), **kwargs)

        with patch.object(rss, "RSS_FEEDS", [("The Guardian", "theguardian.com", feed_url)]), \
             patch.object(rss, "WHITELIST_GNEWS_QUERIES", []), \
             patch.object(rss.httpx, "Client", side_effect=client):
            articles = rss.fetch_rss_articles()
        self.assertEqual(len(articles), 1)
        self.assertEqual(articles[0]["source_name"], "The Guardian")
        self.assertEqual(articles[0]["published_at"], "2026-12-03T06:00:00+00:00")


if __name__ == "__main__":
    unittest.main()
