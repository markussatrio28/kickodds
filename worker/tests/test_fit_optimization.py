"""Offline fitter regressions; no config, network, or application database."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from scipy.optimize import OptimizeResult

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from model import dixon_coles as dc


MATCHES = [
    dict(home_key=home, away_key=away, home_goals=hg, away_goals=ag, date=date)
    for home, away, hg, ag, date in [
        ("a", "b", 2, 0, "2024-01-01"),
        ("b", "c", 0, 1, "2024-01-05"),
        ("c", "a", 1, 1, "2024-01-09"),
        ("b", "a", 3, 2, "2024-01-13"),
        ("c", "b", 0, 0, "2024-01-17"),
        ("a", "c", 1, 3, "2024-01-21"),
    ]
]


class FitOptimizationTests(unittest.TestCase):
    def test_gradient_matches_finite_difference_inside_and_beyond_clipping(self):
        def inspect_objective(objective, x0, **kwargs):
            probes = [
                x0,
                np.array([-4., 4., 0., .8, -.8, 0., .25, 0.]),
                np.array([4., -4., 0., -.8, .8, 0., .25, 0.]),
                np.array([0., 0., 0., 0., 0., 0., 4., -4.]),
                np.array([0., 0., 0., 0., 0., 0., -4., 4.]),
            ]
            for params in probes:
                with self.subTest(params=params.tolist()):
                    _, actual = objective(params)
                    expected = np.empty_like(params)
                    for i in range(len(params)):
                        step = np.zeros_like(params)
                        step[i] = 1e-6
                        expected[i] = (objective(params + step)[0] - objective(params - step)[0]) / 2e-6
                    np.testing.assert_allclose(actual, expected, rtol=1e-6, atol=1e-7)
            return OptimizeResult(success=True, x=x0, fun=objective(x0)[0])

        with patch.object(dc, "minimize", side_effect=inspect_objective):
            dc.fit_dixon_coles_league(MATCHES)

    def test_failed_or_nonfinite_optimizer_result_raises(self):
        invalid_results = [
            dict(success=False),
            *[dict(fun=value) for value in (np.nan, np.inf, -np.inf)],
            *[dict(bad_parameter=value) for value in (np.nan, np.inf, -np.inf)],
        ]
        for invalid in invalid_results:
            with self.subTest(invalid=invalid):
                def invalid_optimizer(objective, x0, **kwargs):
                    result = OptimizeResult(success=True, x=x0.copy(), fun=objective(x0)[0], message="test failure")
                    result.update({key: value for key, value in invalid.items() if key != "bad_parameter"})
                    if "bad_parameter" in invalid:
                        result.x[0] = invalid["bad_parameter"]
                    return result

                with patch.object(dc, "minimize", side_effect=invalid_optimizer):
                    with self.assertRaisesRegex(RuntimeError, "Dixon-Coles optimization failed"):
                        dc.fit_dixon_coles_league(MATCHES)


if __name__ == "__main__":
    unittest.main()
