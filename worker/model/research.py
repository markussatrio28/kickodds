"""Layer 2: Qualitative Research Engine (Gemini API + deterministic NLP fallback).

Enforces PRD §9.2 anti-hallucination rules:
- Only whitelisted URLs from the retrieved news bundle may be cited.
- Impact converted cleanly: kecil=±2%, sedang=±5%, besar=±8%.
- Total qualitative lambda adjustment strictly capped at ±15% per team.
- Conclusion in Bahasa Indonesia verified consistent with final 1X2 & score.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field

from config import is_whitelisted_url

IMPACT_MAP = {"kecil": 0.02, "sedang": 0.05, "besar": 0.08}
IMPACT_EN_TO_ID = {"small": "kecil", "medium": "sedang", "large": "besar"}
MAX_QUAL_ADJ = 0.15  # PRD §9.2 strict ±15% cap


class RawFactor(BaseModel):
    team: Literal["home", "away", "both"]
    direction: Literal["up", "down", "neutral"]
    category: str = "other"
    summary: str = Field(..., min_length=6, max_length=240)
    impact: str = "kecil"
    source_name: str = "Analisis Data"
    source_url: str | None = None
    source_date: str | None = None
    already_priced: bool = False


class ResearchResult(BaseModel):
    factors: list[RawFactor] = Field(default_factory=list)
    home_lambda_mult: float = 1.0
    away_lambda_mult: float = 1.0
    conclusion_id: str = ""
    used_llm: bool = False


# Rules for deterministic NLP extraction from real whitelisted news headlines
NEWS_SIGNALS: list[tuple[re.Pattern[str], str, str, str, str]] = [
    (
        re.compile(r"\b(sack(?:ed)?|fired|dismissed|part ways|resign(?:s|ed)?|interim boss|crisis)\b", re.I),
        "coach",
        "down",
        "sedang",
        "Isu pergantian/tekanan di kursi pelatih",
    ),
    (
        re.compile(r"\b(under pressure|faces axe|future in doubt|winless run|dressing room|unrest|row)\b", re.I),
        "morale",
        "down",
        "kecil",
        "Tekanan internal / performa tim menjadi sorotan",
    ),
    (
        re.compile(r"\b(ruled out|sidelined|out for|injury blow|hamstring|acl|knee injury|ankle injury|surgery|misses)\b", re.I),
        "injury",
        "down",
        "sedang",
        "Kabar cedera pemain kunci dari laporan media",
    ),
    (
        re.compile(r"\b(suspend(?:ed)?|red card|ban(?:ned)?)\b", re.I),
        "injury",
        "down",
        "sedang",
        "Pemain absen karena hukuman/skorsing",
    ),
    (
        re.compile(r"\b(returns? to|back in training|fitness boost|injury boost|cleared to play|available again)\b", re.I),
        "injury",
        "up",
        "kecil",
        "Tambahan tenaga dari pemain yang pulih/kembali",
    ),
    (
        re.compile(r"\b(new manager|appointed|new boss|bounce|unbeaten|winning streak|dominant)\b", re.I),
        "morale",
        "up",
        "kecil",
        "Momentum positif & kepercayaan diri skuad meningkat",
    ),
    (
        re.compile(r"\b(rotat(?:e|ion)|rest(?:ing|ed)? key|tired|fatigue|fixture congestion)\b", re.I),
        "fatigue",
        "down",
        "kecil",
        "Potensi rotasi/kelelahan akibat jadwal padat",
    ),
]


def apply_qualitative_cap(factors: list[RawFactor]) -> tuple[float, float]:
    """Compute bounded [0.85, 1.15] lambda multipliers for home & away from validated factors."""
    adj_h = 0.0
    adj_a = 0.0
    for f in factors:
        if f.already_priced or f.direction == "neutral":
            continue
        imp_id = IMPACT_EN_TO_ID.get(f.impact.lower(), f.impact.lower())
        mag = IMPACT_MAP.get(imp_id, 0.02)
        signed = mag if f.direction == "up" else -mag
        if f.team == "home":
            adj_h += signed
        elif f.team == "away":
            adj_a += signed
    adj_h = max(-MAX_QUAL_ADJ, min(MAX_QUAL_ADJ, adj_h))
    adj_a = max(-MAX_QUAL_ADJ, min(MAX_QUAL_ADJ, adj_a))
    return round(1.0 + adj_h, 4), round(1.0 + adj_a, 4)


def validate_news_factors(
    raw_factors: list[RawFactor],
    allowed_urls: set[str],
) -> list[RawFactor]:
    """PRD §9.2 anti-hallucination gate: discard any factor citing non-whitelisted or unretrieved URLs."""
    clean: list[RawFactor] = []
    for f in raw_factors:
        if f.source_url:
            ok, _dom, label = is_whitelisted_url(f.source_url)
            if not ok:
                continue
            if allowed_urls and f.source_url not in allowed_urls:
                continue
            if label:
                f.source_name = label
        else:
            # Qualitative news claims MUST carry a citation URL
            if f.category in ("injury", "coach", "morale", "tactical", "other"):
                continue
        f.impact = IMPACT_EN_TO_ID.get(f.impact.lower(), f.impact.lower())
        if f.impact not in IMPACT_MAP:
            f.impact = "kecil"
        clean.append(f)
    return clean


_GEMINI_CIRCUIT_OPEN = False


def _call_gemini(
    match_ctx: dict[str, Any],
    news_items: list[dict[str, Any]],
) -> ResearchResult | None:
    """Gemini 3 Flash-Lite structured JSON call with model fallback & quota circuit breaker."""
    global _GEMINI_CIRCUIT_OPEN
    if _GEMINI_CIRCUIT_OPEN:
        return None
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key or not news_items:
        return None
    configured = os.environ.get("GEMINI_MODEL", "gemini-3.1-flash-lite").strip()
    # Auto-upgrade deprecated gemini-2.5-flash to gemini-3.1-flash-lite
    if configured == "gemini-2.5-flash":
        configured = "gemini-3.1-flash-lite"
    candidate_models = list(dict.fromkeys([configured, "gemini-3.1-flash-lite", "gemini-flash-lite-latest"]))

    compact_news = [
        {
            "title": n["title"],
            "summary": (n.get("summary") or "")[:240],
            "source_name": n["source_name"],
            "source_url": n["url"],
            "source_date": (n.get("published_at") or "")[:10],
        }
        for n in news_items[:8]
    ]
    prompt = (
        "Anda adalah analis sepak bola objektif (bukan taruhan). "
        "Analisis HANYA berita berikut untuk laga "
        f"{match_ctx['home_name']} (home) vs {match_ctx['away_name']} (away) di {match_ctx['competition_name']}.\n"
        "ATURAN KETAT:\n"
        "1. Jangan mengarang fakta di luar berita yang diberikan.\n"
        "2. Setiap faktor WAJIB menyertakan source_url persis seperti yang ada di daftar berita.\n"
        "3. Kembalikan JSON dengan field: factors (array max 4 item: team [home|away], direction [up|down], "
        "category [injury|coach|morale|motivation|fatigue|tactical|other], summary [Bahasa Indonesia jelas max 130 char, tanpa tanda kutip mentah], "
        "impact [kecil|sedang|besar], source_name, source_url, source_date) dan conclusion_id (ringkasan isu 1 kalimat Bahasa Indonesia).\n"
        f"BERITA:\n{json.dumps(compact_news, ensure_ascii=False)}"
    )

    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.2,
            "responseMimeType": "application/json",
        },
    }

    allowed_urls = {n["url"] for n in news_items}
    rate_limited = 0
    for model_name in candidate_models:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={api_key}"
        try:
            r = httpx.post(url, json=payload, timeout=18.0)
            if r.status_code == 429:
                rate_limited += 1
                if rate_limited >= 2:
                    _GEMINI_CIRCUIT_OPEN = True
                    return None
                continue
            if r.status_code != 200:
                continue
            data = r.json()
            parts = ((data.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
            text = next((p["text"] for p in reversed(parts) if not p.get("thought") and "text" in p), "")
            if not text:
                continue
            parsed = json.loads(text)
            raw_list = [RawFactor(**item) for item in (parsed.get("factors") or [])[:4]]
            valid = validate_news_factors(raw_list, allowed_urls)
            hm, am = apply_qualitative_cap(valid)
            return ResearchResult(
                factors=valid,
                home_lambda_mult=hm,
                away_lambda_mult=am,
                conclusion_id=str(parsed.get("conclusion_id") or "")[:240],
                used_llm=True,
            )
        except Exception:
            continue
    return None


def analyze_qualitative(
    match_ctx: dict[str, Any],
    home_news: list[dict[str, Any]],
    away_news: list[dict[str, Any]],
    home_avail_names: set[str],
    away_avail_names: set[str],
    allow_llm: bool = True,
) -> ResearchResult:
    """Run Layer 2 research: Gemini API if key set & allow_llm, else deterministic NLP over whitelist news."""
    combined_news = home_news[:5] + away_news[:5]
    if allow_llm and os.environ.get("GEMINI_API_KEY", "").strip() and combined_news:
        gem = _call_gemini(match_ctx, combined_news)
        if gem is not None:
            return gem

    factors: list[RawFactor] = []
    seen_urls: set[str] = set()

    for side, news_list, avail_names, team_name in (
        ("home", home_news, home_avail_names, match_ctx["home_name"]),
        ("away", away_news, away_avail_names, match_ctx["away_name"]),
    ):
        for art in news_list[:6]:
            u = art.get("url")
            if not u or u in seen_urls:
                continue
            ok, _dom, label = is_whitelisted_url(u)
            if not ok:
                continue
            blob = f"{art.get('title', '')}. {art.get('summary', '')}"
            for pattern, cat, direction, impact, prefix_id in NEWS_SIGNALS:
                if pattern.search(blob):
                    already = False
                    if cat == "injury" and any(pn.lower() in blob.lower() for pn in avail_names if len(pn) > 3):
                        already = True
                    headline_short = art["title"][:115]
                    factors.append(
                        RawFactor(
                            team=side,
                            direction=direction,
                            category=cat,
                            summary=f"{prefix_id}: \"{headline_short}\"",
                            impact=impact,
                            source_name=label or art.get("source_name") or "Media Terpercaya",
                            source_url=u,
                            source_date=(art.get("published_at") or "")[:10],
                            already_priced=already,
                        )
                    )
                    seen_urls.add(u)
                    break
            if len([x for x in factors if x.team == side]) >= 2:
                break

    allowed_urls = {a["url"] for a in combined_news if a.get("url")}
    valid = validate_news_factors(factors, allowed_urls)
    hm, am = apply_qualitative_cap(valid)
    return ResearchResult(
        factors=valid,
        home_lambda_mult=hm,
        away_lambda_mult=am,
        conclusion_id="",
        used_llm=False,
    )


def build_consistent_conclusion_id(
    home_name: str,
    away_name: str,
    comp_name: str,
    p_home: int,
    p_draw: int,
    p_away: int,
    primary_score: str,
    confidence: str,
    home_form_pts: int | None,
    away_form_pts: int | None,
    home_rank: int | None,
    away_rank: int | None,
    key_qual_note: str | None = None,
) -> str:
    """Compose a natural Bahasa Indonesia conclusion strictly aligned with final 1X2 & score (PRD §9.4)."""
    from model.dixon_coles import dominant_1x2

    dom = dominant_1x2(p_home, p_draw, p_away)
    if dom == "H":
        lead = (
            f"{home_name} diunggulkan kuat meraih kemenangan kandang atas {away_name} ({p_home}%)"
            if p_home >= 55
            else f"{home_name} sedikit lebih diunggulkan di kandang melawan {away_name} ({p_home}% vs {p_away}%)"
        )
    elif dom == "A":
        lead = (
            f"Meski bermain tandang, {away_name} lebih diunggulkan mengatasi {home_name} ({p_away}%)"
            if p_away >= 52
            else f"{away_name} unggul tipis secara probabilitas tandang atas {home_name} ({p_away}% vs {p_home}%)"
        )
    else:
        lead = f"Pertandingan {home_name} kontra {away_name} berimbang ketat ({p_home}% vs {p_away}%) dengan peluang seri signifikan ({p_draw}%)"

    # Evidence sentence from form & standings
    ev_parts: list[str] = []
    if home_form_pts is not None and away_form_pts is not None:
        ev_parts.append(f"tren 5 laga terakhir ({home_name} {home_form_pts}/15 poin vs {away_name} {away_form_pts}/15 poin)")
    if home_rank is not None and away_rank is not None:
        ev_parts.append(f"posisi klasemen {comp_name} (#{home_rank} vs #{away_rank})")

    mid = ""
    if ev_parts:
        mid = " Hal ini didukung oleh " + " serta ".join(ev_parts) + "."

    qual_tail = ""
    if key_qual_note:
        clean_note = key_qual_note.strip().rstrip(".:\"' ")
        if clean_note:
            qual_tail = f" Catatan berita: {clean_note}."
    end = f" Skor paling mungkin adalah {primary_score} dengan tingkat keyakinan {confidence.lower()}."
    return (lead + "." + mid + qual_tail + end).replace("..", ".")
