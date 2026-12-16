"""Inventory API fields relevant to the FPL point-in-time research.

Research-only diagnostic: it fetches the two public current endpoints, keeps
only field names/counts/hashes in the report, and never writes raw API payloads.
It does not change production extraction or model weights.
"""
from __future__ import annotations

import hashlib
import json
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

BASE_URL = "https://fantasy.premierleague.com/api"
OUT = Path("research_data_inventory.json")
CACHE = Path(".fpl_cache/2026-27/v1")

CURRENTLY_EXTRACTED = {
    "id", "first_name", "web_name", "team", "element_type", "now_cost",
    "total_points", "ict_index", "selected_by_percent", "selected_rank",
    "form", "transfers_in", "transfers_in_event", "transfers_out",
    "transfers_out_event", "minutes", "assists", "goals_scored",
    "expected_goals", "expected_assists", "expected_goal_involvements",
    "expected_goals_per_90", "saves_per_90", "expected_assists_per_90",
    "expected_goal_involvements_per_90", "expected_goals_conceded_per_90",
    "goals_conceded_per_90", "defensive_contribution_per_90",
    "clean_sheets_per_90",
}

CANDIDATES = (
    "status", "chance_of_playing_this_round", "chance_of_playing_next_round",
    "news", "news_added", "starts", "ep_this", "ep_next", "saves",
    "clean_sheets", "bonus", "bps", "defensive_contribution",
    "expected_goals_conceded", "penalties_order", "direct_freekicks_order",
    "corners_and_indirect_freekicks_order", "team_code", "code",
)


def fetch_json(path: str) -> tuple[object, bytes]:
    request = urllib.request.Request(f"{BASE_URL}/{path}", headers={"User-Agent": "PL-Project-research"})
    with urllib.request.urlopen(request, timeout=30) as response:
        raw = response.read()
    return json.loads(raw), raw


def local_history_inventory() -> dict[str, object]:
    rows = []
    files = sorted(CACHE.glob("*.json"))
    for file in files:
        payload = json.loads(file.read_text())
        rows.extend(payload.get("history", []))
    key_counts = Counter(key for row in rows for key in row)
    return {
        "cache_directory": str(CACHE),
        "files": len(files),
        "rows": len(rows),
        "keys": sorted(key_counts),
        "key_non_null_rows": {key: count for key, count in sorted(key_counts.items())},
    }


def main() -> None:
    collected_at = datetime.now(timezone.utc).isoformat()
    bootstrap, bootstrap_raw = fetch_json("bootstrap-static/")
    fixtures, fixtures_raw = fetch_json("fixtures/")
    elements = bootstrap["elements"]
    element_keys = sorted({key for element in elements for key in element})
    players = pd.read_parquet("df_players.parquet")
    parquet_columns = set(players.columns)
    api_nulls = {}
    api_present = {}
    for key in CANDIDATES:
        values = [element.get(key) for element in elements]
        api_nulls[key] = sum(value is None for value in values)
        api_present[key] = sum(value is not None for value in values)
    fixture_keys = sorted({key for fixture in fixtures for key in fixture})
    report = {
        "collected_at_utc": collected_at,
        "scope": "current public API only; not a historical point-in-time snapshot",
        "endpoints": {
            "bootstrap_static": {"url": f"{BASE_URL}/bootstrap-static/", "sha256": hashlib.sha256(bootstrap_raw).hexdigest()},
            "fixtures": {"url": f"{BASE_URL}/fixtures/", "sha256": hashlib.sha256(fixtures_raw).hexdigest()},
        },
        "bootstrap": {
            "players": len(elements),
            "api_element_keys": element_keys,
            "api_keys_not_in_current_extraction": sorted(set(element_keys) - CURRENTLY_EXTRACTED),
            "current_extraction_keys_not_in_api": sorted(CURRENTLY_EXTRACTED - set(element_keys)),
            "candidate_non_null_counts": api_present,
            "candidate_null_counts": api_nulls,
        },
        "current_extraction_manifest": sorted(CURRENTLY_EXTRACTED),
        "parquet": {"rows": len(players), "columns": sorted(parquet_columns)},
        "history_cache": local_history_inventory(),
        "fixtures": {
            "rows": len(fixtures),
            "keys": fixture_keys,
            "finished": sum(bool(f.get("finished")) for f in fixtures),
            "unfinished": sum(not bool(f.get("finished")) for f in fixtures),
        },
        "interpretation": {
            "missing_in_extraction": "not_collected is distinct from zero or null",
            "historical_status": "current API fields cannot be used as historical point-in-time labels",
            "next_step": "version bootstrap and fixtures snapshots before using availability/news/set-piece fields in a backtest",
        },
    }
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({
        "players": len(elements),
        "api_keys_not_in_current_extraction": len(report["bootstrap"]["api_keys_not_in_current_extraction"]),
        "history_rows": report["history_cache"]["rows"],
        "fixture_rows": len(fixtures),
        "output": str(OUT),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
