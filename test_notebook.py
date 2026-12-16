"""Exécution du notebook sur un faux serveur FPL, sans réseau ni moteur parquet."""
import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
import pandas as pd

import fonctions as f
from test_fonctions import match


NOTEBOOK = json.loads(Path(__file__).with_name("data.ipynb").read_text())


def fake_bootstrap():
    team_fields = ("strength", "strength_overall_home", "strength_overall_away",
                   "strength_attack_home", "strength_attack_away",
                   "strength_defence_home", "strength_defence_away")
    teams = [dict(id=i, name=f"Club {i}", short_name=f"C{i}",
                  **{key: 100 for key in team_fields}) for i in range(1, 6)]
    types = [dict(id=i, singular_name_short=pos)
             for i, pos in enumerate(["GKP", "DEF", "MID", "FWD"], 1)]
    numeric = ("now_cost total_points ict_index selected_by_percent selected_rank form "
               "transfers_in transfers_in_event transfers_out transfers_out_event minutes "
               "assists goals_scored expected_goals expected_assists expected_goal_involvements "
               "expected_goals_per_90 saves_per_90 expected_assists_per_90 "
               "expected_goal_involvements_per_90 expected_goals_conceded_per_90 "
               "goals_conceded_per_90 defensive_contribution_per_90 clean_sheets_per_90").split()
    elements = []
    for i, pos in enumerate([1]*2 + [2]*5 + [3]*5 + [4]*3, 1):
        element = {key: 1 for key in numeric}
        element.update(id=100+i, first_name=f"First{i}", web_name=f"Player{i}",
                       team=(i-1)%5+1, element_type=pos, now_cost=50, minutes=90)
        elements.append(element)
    bootstrap = dict(elements=elements, teams=teams, element_types=types,
                     events=[{"id": 1, "deadline_time": "2026-08-15T12:00:00Z"}])
    fixtures = [dict(id=i, team_h=i, team_a=i%5+1, event=5, finished=False,
                     team_h_difficulty=3, team_a_difficulty=3) for i in range(1,6)]
    return bootstrap, fixtures


class NotebookTests(unittest.TestCase):
    def run_notebook(self, *, fail=False):
        bootstrap, fixtures = fake_bootstrap()
        calls, written = [], {}
        real_client = f.FPLClient

        def handler(request):
            path = request.url.path
            calls.append(path)
            if "bootstrap-static" in path:
                return httpx.Response(200, json=bootstrap)
            if "fixtures" in path:
                return httpx.Response(200, json=fixtures)
            player = int(path.strip("/").split("/")[-1])
            if fail and player == 101:
                return httpx.Response(500)
            return httpx.Response(200, json={"history": [match(player, xgi="0")]})

        def factory(**kwargs):
            return real_client(**kwargs, transport=httpx.MockTransport(handler),
                               max_attempts=1, sleep=lambda _: None)

        def write_parquet(df, path, **kwargs):
            written[str(path)] = df.copy()

        old_cwd = os.getcwd()
        namespace = {}
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            os.chdir(tmp)
            try:
                with patch.object(f, "FPLClient", side_effect=factory), patch.object(pd.DataFrame, "to_parquet", write_parquet):
                    for i in range(10):
                        exec(compile("".join(NOTEBOOK["cells"][i]["source"]), f"cell-{i}", "exec"), namespace)
                    export = compile("".join(NOTEBOOK["cells"][11]["source"]), "cell-11", "exec")
                    if fail:
                        with self.assertRaisesRegex(f.FPLDataError, "Export solveur bloqué"):
                            exec(export, namespace)
                        self.assertTrue(Path("df_players_excluded.csv").exists())
                    else:
                        exec(export, namespace)
            finally:
                os.chdir(old_cwd)
        self.assertEqual(sum("element-summary" in x for x in calls), 15)
        self.assertEqual(len(written["df_players_audit.parquet"]), 15)
        self.assertEqual(len(written["df_transfers_recent.parquet"]), 15)
        self.assertTrue(written["df_players_audit.parquet"]["total_points_last_per_xGI_last"].isna().all())
        if fail:
            self.assertNotIn("df_players.parquet", written)
            self.assertEqual(written["df_players_audit.parquet"].loc[101, "history_status"], "api_error")
        else:
            self.assertEqual(len(written["df_players.parquet"]), 15)
            self.assertTrue((written["df_players.parquet"]["total_points_last_per_xGI_last"] == 0).all())

    def test_19_success(self):
        self.run_notebook()

    def test_20_failure_blocks_optimizer_export(self):
        self.run_notebook(fail=True)


if __name__ == "__main__":
    unittest.main()
