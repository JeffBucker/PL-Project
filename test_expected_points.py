"""Offline contract tests for the Phase 4 expected-points prototype."""

import unittest

import pandas as pd

from research_expected_points import aggregate_horizon, fit_baselines


class ExpectedPointsContract(unittest.TestCase):
    def setUp(self):
        self.players = pd.DataFrame({"id": [27, 54, 109], "position": ["GKP", "DEF", "MID"]})
        self.observations = pd.DataFrame([
            {"id": 27, "fixture": 1, "kickoff_time": "2026-08-01T12:00:00Z", "minutes": 0, "total_points": 0},
            {"id": 27, "fixture": 2, "kickoff_time": "2026-08-08T12:00:00Z", "minutes": 30, "total_points": -1},
            {"id": 27, "fixture": 3, "kickoff_time": "2026-08-15T12:00:00Z", "minutes": 90, "total_points": 6},
            {"id": 54, "fixture": 4, "kickoff_time": "2026-08-01T15:00:00Z", "minutes": 90, "total_points": 8},
            {"id": 54, "fixture": 5, "kickoff_time": "2026-08-08T15:00:00Z", "minutes": 0, "total_points": 0},
        ])

    def test_probabilities_sum_and_negative_points_are_supported(self):
        result = fit_baselines(self.observations, self.players, "2026-08-20T00:00:00Z")
        estimable = result.dropna(subset=["p_zero", "p_short", "p_long"])
        self.assertTrue(((estimable[["p_zero", "p_short", "p_long"]] >= 0) &
                         (estimable[["p_zero", "p_short", "p_long"]] <= 1)).all().all())
        self.assertTrue((estimable.probability_sum - 1).abs().lt(1e-12).all())
        self.assertTrue((estimable.p_long <= (1 - estimable.p_zero) + 1e-12).all())
        self.assertGreaterEqual(estimable.b1_variance_fixture.min(), -1e-12)
        self.assertLess(result.loc[result.id.eq(27), "b0_recent_xp"].iloc[0], 3)

    def test_post_cutoff_label_cannot_change_prediction(self):
        before = fit_baselines(self.observations, self.players, "2026-08-20T00:00:00Z")
        future = pd.concat([self.observations, pd.DataFrame([{
            "id": 27, "fixture": 99, "kickoff_time": "2026-08-21T12:00:00Z", "minutes": 90, "total_points": 20,
        }])], ignore_index=True)
        after = fit_baselines(future, self.players, "2026-08-20T00:00:00Z")
        pd.testing.assert_frame_equal(before, after)

    def test_unknown_player_is_not_zero_and_horizon_handles_double_blank(self):
        result = fit_baselines(self.observations, self.players, "2026-08-20T00:00:00Z")
        self.assertEqual(result.loc[result.id.eq(109), "b1_status"].iloc[0], "not_estimable")
        fixtures = pd.DataFrame([
            {"fixture_id": 10, "event": 1, "player_id": 27, "kickoff_time": "2026-08-22T12:00:00Z"},
            {"fixture_id": 11, "event": 1, "player_id": 27, "kickoff_time": "2026-08-23T12:00:00Z"},
        ])
        horizon = aggregate_horizon(result, fixtures, first_gw=1, horizon=1, calendar_complete=True)
        self.assertGreater(horizon.loc[horizon.id.eq(27), "expected_points"].iloc[0], 0)
        self.assertEqual(horizon.loc[horizon.id.eq(54), "expected_points"].iloc[0], 0)
        unknown = aggregate_horizon(result, None, first_gw=1, horizon=1)
        self.assertTrue(unknown.expected_points.isna().all())
        self.assertTrue((unknown.status == "calendar_not_versioned").all())

    def test_order_and_index_do_not_change_fit(self):
        shuffled = self.observations.iloc[[2, 0, 4, 1, 3]].set_index(pd.Index([8, 21, 34, 55, 89]))
        a = fit_baselines(self.observations, self.players, "2026-08-20T00:00:00Z").sort_values("id").reset_index(drop=True)
        b = fit_baselines(shuffled, self.players, "2026-08-20T00:00:00Z").sort_values("id").reset_index(drop=True)
        pd.testing.assert_frame_equal(a, b)


if __name__ == "__main__":
    unittest.main()
