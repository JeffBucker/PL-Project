"""Tests reproductibles et hors réseau: python -m unittest -v."""
import json
import tempfile
import unittest
from pathlib import Path

import httpx
import numpy as np
import pandas as pd

import fonctions as f


def match(pid, points=6, *, minutes=90, xgi="0.5", transfers=10):
    return {
        "element": pid, "minutes": minutes, "expected_goal_involvements": xgi,
        "expected_goals": "0.3", "ict_index": "4.2", "total_points": points,
        "transfers_in": transfers, "transfers_out": 2,
    }


def client(handler, **kwargs):
    return f.FPLClient(transport=httpx.MockTransport(handler), sleep=lambda _: None, **kwargs)


def pid(request):
    return int(request.url.path.strip("/").split("/")[-1])


def players(ids=(101, 202), index=(27, 54)):
    return pd.DataFrame({"id": ids, "web_name": ["A", "B"]}, index=index)


class Tests(unittest.TestCase):
    def test_01_original_creates_parasites(self):
        df = players()
        df["minutes_last"] = 0.0
        for idx, player in enumerate(df["id"]):
            df.at[idx, "minutes_last"] = 90 if player == 101 else 45
        self.assertEqual(df.index.tolist(), [27, 54, 0, 1])
        self.assertTrue(df.loc[[0, 1], "id"].isna().all())
        self.assertEqual(df.loc[[27, 54], "minutes_last"].tolist(), [0, 0])

    def test_02_nonconsecutive_index(self):
        df = players()
        with client(lambda r: httpx.Response(200, json={"history": [
            match(pid(r), 7 if pid(r) == 101 else 2)
        ]})) as c:
            result = f.enrich_players_with_last_n_matches_data(df, 1, client=c)
        pd.testing.assert_frame_equal(result[df.columns], df)
        self.assertEqual(result["total_points_last"].tolist(), [7, 2])
        self.assertNotIn("minutes_last", df)

    def test_03_reordered_and_duplicate_index(self):
        for index in ([1, 0], [27, 27], ["b", "a"]):
            df = players(index=index)
            with client(lambda r: httpx.Response(200, json={"history": [match(pid(r), pid(r))]})) as c:
                enriched = f.enrich_players_with_last_n_matches_data(df, 1, client=c)
            self.assertEqual(enriched.index.tolist(), list(index))
            self.assertEqual(enriched["total_points_last"].tolist(), [101, 202])

    def test_04_failure_not_zero(self):
        with client(lambda r: httpx.Response(500), max_attempts=1) as c:
            snap = f.fetch_histories(players(), c)
        out = f.enrich_players_with_last_n_matches_data(players(), snapshot=snap)
        t = f.get_recent_transfers(players(), snapshot=snap)
        self.assertTrue(out[list(f.STATS)].isna().all().all())
        self.assertTrue(t["total_transfers"].isna().all())
        self.assertEqual(out["history_status"].tolist(), ["api_error"] * 2)
        self.assertTrue(out["history_n_matches"].isna().all())
        self.assertIn("500", out["history_error"].iloc[0])

    def test_05_empty_vs_actual_zero(self):
        def handler(r):
            zero = {k: 0 for k in f.FIELDS}
            zero["element"] = 202
            return httpx.Response(200, json={"history": [] if pid(r) == 101 else [zero]})
        with client(handler) as c:
            snap = f.fetch_histories(players(), c)
        out = f.enrich_players_with_last_n_matches_data(players(), 1, snapshot=snap)
        t = f.get_recent_transfers(players(), 1, snapshot=snap)
        self.assertEqual(out["history_status"].tolist(), ["no_history", "ok"])
        self.assertEqual(out["history_n_matches"].tolist(), [0, 1])
        self.assertTrue(out.loc[27, list(f.STATS)].isna().all())
        self.assertTrue((out.loc[54, list(f.STATS)] == 0).all())
        self.assertTrue(pd.isna(t["total_transfers"].iloc[0]))
        self.assertEqual(t["total_transfers"].iloc[1], 0)

    def test_06_partial_metric_strict_denominator(self):
        a, b = match(101, 4), match(101, 8)
        a.pop("expected_goals")
        a["transfers_in"] = "bad"
        with client(lambda r: httpx.Response(200, json={"history": [a, b]})) as c:
            df = players().iloc[:1]
            snap = f.fetch_histories(df, c)
            self.assertFalse(c.memory)
        out = f.enrich_players_with_last_n_matches_data(df, 4, snapshot=snap)
        t = f.get_recent_transfers(df, 4, snapshot=snap)
        self.assertEqual(out["history_status"].iloc[0], "partial_data")
        self.assertEqual(out["history_n_matches"].iloc[0], 2)
        self.assertTrue(pd.isna(out["xG_last"].iloc[0]))
        self.assertEqual(out["total_points_last"].iloc[0], 6)
        self.assertTrue(pd.isna(t["total_transfers"].iloc[0]))
        self.assertEqual(t["transfers_out"].iloc[0], 4)

    def test_07_windows_zero_minutes_and_negative_points(self):
        df = players().iloc[:1]
        rows = [match(101, 50), match(101, 2, minutes=0), match(101, -2)]
        with client(lambda r: httpx.Response(200, json={"history": rows})) as c:
            snap = f.fetch_histories(df, c)
        out = f.enrich_players_with_last_n_matches_data(df, 2, snapshot=snap)
        self.assertEqual(out["minutes_last"].iloc[0], 45)
        self.assertEqual(out["total_points_last"].iloc[0], 0)
        out = f.enrich_players_with_last_n_matches_data(df, 4, snapshot=snap)
        self.assertEqual(out["history_status"].iloc[0], "short_history")
        self.assertEqual(out["history_n_matches"].iloc[0], 3)

    def test_08_shared_snapshot_dedup_even_on_failure(self):
        df = pd.DataFrame({"id": [101, 101, 202], "web_name": ["A", "A", "B"]}, index=[27, 54, 90])
        calls = []
        def handler(r):
            calls.append(pid(r))
            return httpx.Response(503) if pid(r) == 202 else httpx.Response(200, json={"history": [match(101)]})
        with client(handler, max_attempts=1) as c:
            snap = f.fetch_histories(df, c)
            a = f.enrich_players_with_last_n_matches_data(df, 4, snapshot=snap)
            b = f.get_recent_transfers(df, 1, snapshot=snap)
        self.assertEqual(calls, [101, 202])
        self.assertEqual(a["total_points_last"].iloc[:2].tolist(), [6, 6])
        self.assertEqual(b["total_transfers"].iloc[:2].tolist(), [12, 12])
        self.assertTrue(pd.isna(b["total_transfers"].iloc[-1]))

    def test_09_retry_and_retry_after(self):
        waits, calls = [], []
        def handler(r):
            calls.append(r)
            if len(calls) == 1:
                raise httpx.ReadTimeout("timeout", request=r)
            if len(calls) == 2:
                return httpx.Response(429, headers={"Retry-After": "5"})
            return httpx.Response(200, json={"history": [match(101)]})
        with f.FPLClient(transport=httpx.MockTransport(handler), sleep=waits.append) as c:
            result = c.history(101)
        self.assertEqual(waits, [1, 5])
        self.assertEqual(len(calls), 3)
        self.assertEqual(result.source, "api")

    def test_10_rate_limit_stops_batch(self):
        calls = []
        def handler(r):
            calls.append(r)
            return httpx.Response(429, headers={"Retry-After": "1000"})
        with client(handler) as c:
            results = f.fetch_histories(players(), c)
        self.assertEqual(len(calls), 1)
        self.assertIn("interrompue", results[202].error)

    def test_11_validation_http_json_schema_identity(self):
        for response in [
            httpx.Response(404), httpx.Response(200, text="<html>oops</html>"),
            httpx.Response(200, json={"error": "oops"}),
            httpx.Response(200, json={"history": {}}),
            httpx.Response(200, json={"history": [None]}),
            httpx.Response(200, json={"history": [match(999)]}),
        ]:
            with client(lambda _: response, max_attempts=1) as c:
                snap = f.fetch_histories(players().iloc[:1], c)
                self.assertEqual(snap[101].source, "error")
                self.assertFalse(c.memory)

    def test_12_cache_memory_disk_ttl_and_season(self):
        calls, now = [], [1000.]
        def handler(r):
            calls.append(pid(r))
            return httpx.Response(200, json={"history": [match(pid(r))]})
        with tempfile.TemporaryDirectory() as tmp:
            args = dict(cache_dir=tmp, season="2026-27", ttl_seconds=10, clock=lambda: now[0])
            with client(handler, **args) as c:
                self.assertEqual(c.history(101).source, "api")
                self.assertEqual(c.history(101).source, "memory")
            with client(handler, **args) as c:
                self.assertEqual(c.history(101).source, "disk")
            now[0] += 10
            with client(handler, **args) as c:
                self.assertEqual(c.history(101).source, "api")
            with client(handler, **(args | {"season": "2027-28"})) as c:
                self.assertEqual(c.history(101).source, "api")
            self.assertEqual(calls, [101, 101, 101])

    def test_13_cache_corrupt_stale_and_failure_not_cached(self):
        with tempfile.TemporaryDirectory() as tmp:
            args = dict(cache_dir=tmp, season="2026-27", ttl_seconds=10, max_attempts=1)
            with client(lambda _: httpx.Response(200, json={"history": [match(101)]}), **args, clock=lambda: 1000) as c:
                c.history(101)
                path = c._cache_path(101)
            with client(lambda _: httpx.Response(500), **args, clock=lambda: 1100) as c:
                with self.assertRaises(f.FPLDataError):
                    c.history(101)
            path.write_text("corrupt")
            with client(lambda _: httpx.Response(200, json={"history": [match(101)]}), **args) as c:
                self.assertEqual(c.history(101).source, "api")
                self.assertTrue(c.cache_warnings)
            # Une erreur pour un nouvel ID ne crée aucun fichier.
            with client(lambda _: httpx.Response(500), **args) as c:
                with self.assertRaises(f.FPLDataError):
                    c.history(202)
                self.assertFalse(c._cache_path(202).exists())

    def test_14_empty_frame_invalid_n_and_snapshot(self):
        df = players().iloc[0:0]
        with client(lambda _: self.fail("Aucun appel attendu")) as c:
            out = f.enrich_players_with_last_n_matches_data(df, client=c)
            self.assertEqual(len(out), 0)
            for n in [0, -2, 1.5, True]:
                with self.assertRaises(ValueError):
                    f.enrich_players_with_last_n_matches_data(players(), n, client=c)
            with self.assertRaises(ValueError):
                f.enrich_players_with_last_n_matches_data(players(), snapshot={})
            with self.assertRaises(ValueError):
                f.fetch_histories(players().assign(id=[1.5, 2]), c)

    def test_15_ratio_and_optimizer_guard(self):
        ratios = f.safe_divide(pd.Series([5, 0, 3, 8]), pd.Series([0, 2, np.nan, 4]))
        self.assertTrue(pd.isna(ratios.iloc[0]))
        self.assertEqual(ratios.iloc[1], 0)
        self.assertTrue(pd.isna(ratios.iloc[2]))
        self.assertEqual(ratios.iloc[3], 2)
        df = pd.DataFrame({k: [1., 1.] for k in f.OPTIM_NUMERIC}, index=pd.Index([101, 202], name="id"))
        df["web_name"] = ["A", "B"]
        df["position"] = ["GKP", "MID"]
        df["team_name"] = ["X", "Y"]
        df["xGI_last"] = [0., np.nan]
        df["total_points_last_per_xGI_last"] = np.nan
        df["history_status"] = ["ok", "api_error"]
        with self.assertRaises(f.FPLDataError):
            f.prepare_optimizer_input(df)
        ready, excluded = f.prepare_optimizer_input(df, allow_exclusion=True)
        self.assertEqual(ready.index.tolist(), [101])
        self.assertEqual(excluded.index.tolist(), [202])
        self.assertEqual(ready.loc[101, "total_points_last_per_xGI_last"], 0)
        self.assertTrue(pd.isna(df.loc[101, "total_points_last_per_xGI_last"]))
        self.assertTrue(np.isfinite(ready[list(f.OPTIM_NUMERIC)]).all().all())

    def test_16_id_index_and_no_hidden_missing(self):
        df = players().set_index("id")
        with client(lambda r: httpx.Response(200, json={"history": [match(pid(r))]})) as c:
            out = f.enrich_players_with_last_n_matches_data(df, client=c)
            t = f.get_recent_transfers(df, client=c)
        self.assertEqual(out.index.tolist(), [101, 202])
        self.assertEqual(t["id"].tolist(), [101, 202])
        self.assertEqual(t["total_transfers"].tolist(), [12, 12])

    def test_17_invalid_numeric(self):
        for value in [None, "", "NaN", "inf", -1, True]:
            self.assertIsNone(f._number(value, "expected_goals"))
        self.assertEqual(f._number("-2", "total_points"), -2)
        self.assertIsNone(f._number("1.5", "transfers_in"))

    def test_18_notebook_source_compiles(self):
        notebook = json.loads(Path(__file__).with_name("data.ipynb").read_text())
        for i, cell in enumerate(notebook["cells"]):
            if cell["cell_type"] == "code":
                compile("".join(cell["source"]), f"cell-{i}", "exec")


if __name__ == "__main__":
    unittest.main()
