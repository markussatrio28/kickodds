"""Free RSS & trusted-domain news fetcher (PRD §7.1 whitelist strictly enforced)."""

from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from config import RSS_FEEDS, is_whitelisted_url, utc_now

HEADERS = {"User-Agent": "KickOdds/1.0 RSS reader"}
TAG_RE = re.compile(r"<[^>]+>")

# Targeted injury/suspension/squad Google News RSS restricted strictly to PRD §7.1 whitelist domains
WHITELIST_GNEWS_QUERIES = [
    "https://news.google.com/rss/search?q=(Premier+League+OR+Champions+League)+injury+OR+suspended+OR+%22ruled+out%22+(site:bbc.co.uk+OR+site:theguardian.com+OR+site:skysports.com+OR+site:espn.com+OR+site:goal.com)+when:7d&hl=en-GB&gl=GB&ceid=GB:en",
    "https://news.google.com/rss/search?q=(La+Liga+OR+Serie+A+OR+Bundesliga+OR+Ligue+1+OR+Europa+League)+injury+OR+suspended+OR+%22ruled+out%22+(site:bbc.co.uk+OR+site:theguardian.com+OR+site:skysports.com+OR+site:espn.com+OR+site:goal.com)+when:7d&hl=en-GB&gl=GB&ceid=GB:en",
]


def _clean_text(raw: str | None) -> str:
    if not raw:
        return ""
    txt = html.unescape(TAG_RE.sub(" ", raw))
    return re.sub(r"\s+", " ", txt).strip()[:500]


def _parse_pubdate(raw: str | None) -> str:
    if not raw:
        return utc_now().isoformat()
    try:
        dt = parsedate_to_datetime(raw.strip())
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    except Exception:
        pass
    try:
        s = raw.strip().replace("Z", "+00:00")
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    except Exception:
        return utc_now().isoformat()


def fetch_rss_articles(max_per_feed: int = 35) -> list[dict[str, Any]]:
    """Fetch RSS articles from trusted sports feeds, keeping only whitelisted URLs."""
    articles: list[dict[str, Any]] = []
    seen_urls: set[str] = set()

    with httpx.Client(headers=HEADERS, timeout=15.0, follow_redirects=True) as client:
        for default_source, _dom, feed_url in RSS_FEEDS:
            try:
                r = client.get(feed_url)
                if r.status_code != 200:
                    raise RuntimeError(f"RSS HTTP {r.status_code}")
                root = ET.fromstring(r.content)
            except Exception as exc:
                raise RuntimeError("RSS incomplete snapshot; source failed") from exc

            items = root.findall(".//item") or root.findall(".//{http://www.w3.org/2005/Atom}entry")
            for item in items[:max_per_feed]:
                title = _clean_text(
                    item.findtext("title")
                    or item.findtext("{http://www.w3.org/2005/Atom}title")
                )
                link = (item.findtext("link") or "").strip()
                if not link:
                    link_el = item.find("{http://www.w3.org/2005/Atom}link")
                    if link_el is not None:
                        link = (link_el.attrib.get("href") or "").strip()
                desc = _clean_text(
                    item.findtext("description")
                    or item.findtext("{http://www.w3.org/2005/Atom}summary")
                )
                pub = (
                    item.findtext("pubDate")
                    or item.findtext("{http://www.w3.org/2005/Atom}updated")
                    or item.findtext("{http://www.w3.org/2005/Atom}published")
                )

                if not title or not link or link in seen_urls:
                    continue
                allowed, matched_dom, label = is_whitelisted_url(link)
                if not allowed:
                    continue
                seen_urls.add(link)
                articles.append(
                    {
                        "url": link,
                        "domain": matched_dom,
                        "source_name": label or default_source,
                        "title": title,
                        "summary": desc,
                        "published_at": _parse_pubdate(pub),
                    }
                )

        # Also fetch targeted injury/suspension news from whitelisted outlets via Google News RSS
        for gn_url in WHITELIST_GNEWS_QUERIES:
            try:
                r = client.get(gn_url)
                if r.status_code != 200:
                    raise RuntimeError(f"RSS HTTP {r.status_code}")
                root = ET.fromstring(r.content)
            except Exception as exc:
                raise RuntimeError("RSS incomplete snapshot; source failed") from exc
            for item in root.findall(".//item")[:40]:
                src_el = item.find("source")
                src_url = (src_el.attrib.get("url") or "").strip() if src_el is not None else ""
                allowed, matched_dom, label = is_whitelisted_url(src_url)
                if not allowed:
                    continue
                title = _clean_text(item.findtext("title"))
                # Strip trailing " - BBC Sport" publisher suffix
                title = re.sub(r"\s+-\s+[^-]+$", "", title).strip()
                link = (item.findtext("link") or "").strip()
                pub = item.findtext("pubDate")
                if not title or not link or link in seen_urls:
                    continue
                seen_urls.add(link)
                articles.append(
                    {
                        "url": link,
                        "domain": matched_dom,
                        "source_name": label or (src_el.text.strip() if src_el is not None and src_el.text else matched_dom),
                        "title": title,
                        "summary": _clean_text(item.findtext("description")),
                        "published_at": _parse_pubdate(pub),
                    }
                )
    return articles


def tag_article_teams(
    article: dict[str, Any],
    teams: list[dict[str, Any]],
) -> list[str]:
    """Match an article's title/summary against team names (word-boundary safe)."""
    blob = f" {article.get('title', '')} {article.get('summary', '')} ".lower()
    matched: list[str] = []
    # Useful short aliases for major clubs in headlines
    extra_aliases = {
        "manchester united": ["man utd", "man united"],
        "manchester city": ["man city"],
        "tottenham hotspur": ["spurs", "tottenham"],
        "wolverhampton wanderers": ["wolves"],
        "nottingham forest": ["forest", "nottm forest"],
        "paris saint-germain": ["psg", "paris sg"],
        "bayern munich": ["bayern"],
        "borussia dortmund": ["dortmund", "bvb"],
        "bayer leverkusen": ["leverkusen"],
        "atletico madrid": ["atletico", "atlético"],
        "real madrid": ["real madrid"],
        "internazionale": ["inter milan", "inter"],
        "ac milan": ["ac milan"],
        "newcastle united": ["newcastle"],
        "west ham united": ["west ham"],
        "aston villa": ["aston villa"],
        "crystal palace": ["crystal palace"],
        "brighton & hove albion": ["brighton"],
    }
    for t in teams:
        candidates = {t["name"].lower(), (t.get("short_name") or "").lower()}
        for full_k, als in extra_aliases.items():
            if full_k in t["name"].lower():
                candidates.update(als)
        for cand in candidates:
            if len(cand) < 4:
                continue
            if re.search(rf"(?<![a-z0-9]){re.escape(cand)}(?![a-z0-9])", blob):
                matched.append(t["id"])
                break
    return matched
