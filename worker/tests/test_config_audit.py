"""Regression checks for trusted-source URL parsing."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import extract_domain, is_whitelisted_url


class TrustedSourceTests(unittest.TestCase):
    def test_rejects_userinfo_disguising_destination(self):
        for url in ["https://bbc.co.uk:443@evil.invalid/story", "https://evil@bbc.co.uk/story"]:
            with self.subTest(url=url):
                self.assertFalse(is_whitelisted_url(url)[0])

    def test_requires_http_and_well_formed_authority(self):
        for url in ["javascript://bbc.co.uk/story", "//bbc.co.uk/story", "bbc.co.uk/story", "https://bbc.co.uk:bad/story", "https://[bbc.co.uk/story", "https://bbc.co.uk\\@evil.invalid/story", "https://bbc.co.uk/\npath"]:
            with self.subTest(url=url):
                self.assertFalse(is_whitelisted_url(url)[0])

    def test_allows_real_subdomains_without_lookalikes(self):
        self.assertEqual(extract_domain("https://WWW.BBC.CO.UK:443/sport"), "bbc.co.uk")
        self.assertTrue(is_whitelisted_url("https://sport.bbc.co.uk/news")[0])
        self.assertFalse(is_whitelisted_url("https://bbc.co.uk.evil.invalid/news")[0])


if __name__ == "__main__":
    unittest.main()
