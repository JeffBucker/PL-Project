"""Offline regression checks for Phase 3 ID/index diagnostics."""

import unittest

import pandas as pd


def selected_ids(frame: pd.DataFrame, positions: list[int]) -> set[int]:
    return set(frame.iloc[positions]["id"])


def regret_by_id(score: pd.Series, frame: pd.DataFrame, reference_ids: set[int], candidate_ids: set[int]) -> float:
    reference_score = score[frame["id"].isin(reference_ids)].sum()
    candidate_score = score[frame["id"].isin(candidate_ids)].sum()
    return float(reference_score - candidate_score)


class AblationIndexChecks(unittest.TestCase):
    def setUp(self):
        self.frame = pd.DataFrame(
            {"id": [27, 54, 109, 411], "position": ["GKP", "DEF", "MID", "FWD"]},
            index=[8, 21, 34, 55],
        )
        self.score = pd.Series([10.0, 7.0, 5.0, 2.0], index=self.frame.index)

    def test_selection_uses_fpl_ids_with_nonconsecutive_index(self):
        self.assertEqual(selected_ids(self.frame, [0, 2]), {27, 109})
        self.assertEqual(len(selected_ids(self.frame, [0, 2])), 2)

    def test_regret_is_computed_by_id_and_is_exact(self):
        regret = regret_by_id(self.score, self.frame, {27, 109}, {54, 411})
        self.assertEqual(regret, 6.0)
        self.assertGreaterEqual(regret, -1e-9)

    def test_regret_is_invariant_to_row_order(self):
        shuffled = self.frame.iloc[[2, 0, 3, 1]]
        shuffled_scores = self.score.reindex(shuffled.index)
        self.assertEqual(
            regret_by_id(shuffled_scores, shuffled, {27, 109}, {54, 411}),
            6.0,
        )

    def test_fpl_ids_are_unique(self):
        self.assertTrue(self.frame["id"].is_unique)


if __name__ == "__main__":
    unittest.main()
