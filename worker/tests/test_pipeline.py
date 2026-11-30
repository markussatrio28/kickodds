"""Unit tests for KickOdds core invariants (PRD §18 TDD & §19 DoD)."""

from __future__ import annotations

import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import is_dini_hari_wib, is_whitelisted_url, to_wib
from model.dixon_coles import (
    calibrate_1x2,
    confidence_label,
    dominant_1x2,
    extract_top_scores,
    matrix_to_1x2,
    round_1x2_to_100,
    score_matrix,
    simulate_knockout_progression,
)
from model.elo import EloEngine
from model.research import RawFactor, apply_qualitative_cap, validate_news_factors
from predict import _clean_qual_note, _estimate_missing_dc_params
from sources.openfootball import normalize_team_name


class TestKickOddsCore(unittest.TestCase):
    def test_wib_conversion_and_dini_hari(self) -> None:
        # 20:00 UTC => 03:00 WIB next day (Dini hari!)
        dt_utc = datetime(2026, 11, 26, 20, 0, tzinfo=timezone.utc)
        dt_wib = to_wib(dt_utc)
        self.assertEqual(dt_wib.day, 27)
        self.assertEqual(dt_wib.hour, 3)
        self.assertTrue(is_dini_hari_wib(dt_utc))

        # 12:30 UTC => 19:30 WIB same day (NOT dini hari)
        dt_evening = datetime(2026, 11, 26, 12, 30, tzinfo=timezone.utc)
        self.assertEqual(to_wib(dt_evening).hour, 19)
        self.assertFalse(is_dini_hari_wib(dt_evening))

    def test_probabilities_sum_to_100_and_score_consistency(self) -> None:
        cases = [(2.6, 0.7), (1.3, 1.3), (0.8, 2.2), (1.1, 1.05), (3.1, 0.4)]
        for lh, la in cases:
            mat = score_matrix(lh, la)
            ph, pd, pa = matrix_to_1x2(mat)
            ih, id_, ia = round_1x2_to_100(ph, pd, pa)
            self.assertEqual(ih + id_ + ia, 100)
            self.assertGreaterEqual(min(ih, id_, ia), 1)

            top = extract_top_scores(mat, ih, id_, ia, top_k=3)
            self.assertEqual(len(top), 3)
            h0, a0 = map(int, top[0]["score"].split("-"))
            dom = dominant_1x2(ih, id_, ia)
            if dom == "H":
                self.assertGreater(h0, a0, f"Primary score {top[0]} must match home favorite ({ih}/{id_}/{ia})")
            elif dom == "A":
                self.assertGreater(a0, h0, f"Primary score {top[0]} must match away favorite ({ih}/{id_}/{ia})")
            else:
                self.assertEqual(h0, a0, f"Primary score {top[0]} must match draw ({ih}/{id_}/{ia})")

    def test_club_name_alignment_across_providers(self) -> None:
        pairs = [
            ("FC Internazionale Milano", "Internazionale"),
            ("Club Atlético de Madrid", "Atlético Madrid"),
            ("Real Sociedad de Fútbol", "Real Sociedad"),
            ("ACF Fiorentina", "Fiorentina"),
            ("Racing Club de Lens", "Lens"),
            ("1. FC Köln", "FC Cologne"),
            ("Hamburger SV", "Hamburg SV"),
            ("Stade Brestois 29", "Brest"),
        ]
        for a, b in pairs:
            self.assertEqual(normalize_team_name(a), normalize_team_name(b), f"Mismatch: {a} vs {b}")

    def test_confidence_tiers(self) -> None:
        self.assertEqual(confidence_label(62, 22, 16), "Tinggi")
        self.assertEqual(confidence_label(50, 27, 23), "Sedang")
        self.assertEqual(confidence_label(40, 30, 30), "Rendah")

    def test_knockout_progression_2nd_leg(self) -> None:
        mat = score_matrix(1.5, 1.1)
        # Home already leads 3-0 from leg 1 => very high qualification %
        qh, qa = simulate_knockout_progression(mat, 3, 0, 1.5, 1.1)
        self.assertEqual(qh + qa, 100)
        self.assertGreater(qh, 85)

    def test_anti_hallucination_whitelist_and_cap(self) -> None:
        self.assertTrue(is_whitelisted_url("https://www.bbc.co.uk/sport/football/articles/123")[0])
        self.assertTrue(is_whitelisted_url("https://www.theguardian.com/football/2026/nov/26/test")[0])
        self.assertFalse(is_whitelisted_url("https://random-fake-rumor-blog.xyz/story")[0])

        good_url = "https://www.bbc.co.uk/sport/football/articles/123"
        bad_url = "https://rumor-mill-untrusted.com/fake"
        factors = [
            RawFactor(team="home", direction="down", category="injury", summary="Pemain inti cedera berat", impact="besar", source_url=good_url),
            RawFactor(team="home", direction="down", category="coach", summary="Pelatih dipecat jelang laga", impact="besar", source_url=good_url),
            RawFactor(team="home", direction="down", category="morale", summary="Konflik ruang ganti", impact="besar", source_url=good_url),
            RawFactor(team="away", direction="down", category="injury", summary="Rumor tak berdasar", impact="besar", source_url=bad_url),
        ]
        valid = validate_news_factors(factors, {good_url})
        self.assertEqual(len(valid), 3)  # Unverified URL rejected!

        # 3x besar (-8% each = -24%) MUST be strictly capped at -15% (0.85)
        hm, am = apply_qualitative_cap(valid)
        self.assertEqual(hm, 0.85)
        self.assertEqual(am, 1.0)

    def test_temperature_calibration_damps_extreme_favorites(self) -> None:
        ph, pd, pa = calibrate_1x2(0.86, 0.09, 0.05, temperature=1.12)
        self.assertAlmostEqual(ph + pd + pa, 1.0, places=6)
        self.assertLess(ph, 0.86)
        self.assertGreater(ph, 0.78)

    def test_unknown_team_elo_and_dc_fallback_and_clean_note(self) -> None:
        elo = EloEngine()
        weak_ucl = elo.estimate_unknown_elo("UCL", rank=33, total_teams=36, ppg=0.5, gd_per_game=-1.6)
        strong_uel = elo.estimate_unknown_elo("UEL", rank=2, total_teams=36, ppg=2.4, gd_per_game=1.5)
        self.assertLess(weak_ucl, 1400.0)
        self.assertGreater(strong_uel, 1520.0)

        att, defn = _estimate_missing_dc_params("UCL", {"played": 5, "gf": 4, "ga": 14}, {"count": 0})
        self.assertLess(defn, -0.25)  # Conceding 2.8/game => weak defense

        note = _clean_qual_note('Momentum positif: "Champions League: Lille comeback adds to Bayer...')
        self.assertNotIn('"', note)
        self.assertEqual(note, "momentum positif")


if __name__ == "__main__":
    unittest.main()
