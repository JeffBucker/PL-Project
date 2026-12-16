"""Offline Phase 4 prototype for expected FPL points.

The module deliberately does not fetch data or modify production artifacts.
It estimates descriptive fixture-level baselines from raw local histories:
B0 (historical mean) and B1 (minutes-state mixture). A missing vintage
calendar remains an explicit diagnostic rather than an implicit blank.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

STATES = ("zero", "short", "long")
STATE_ORDER = {"zero": 0, "short": 1, "long": 2}
DEFAULT_PRIOR_WEIGHT = 4.0


def minute_state(minutes: float) -> str:
    if pd.isna(minutes):
        raise ValueError("minutes inconnues: état non estimable")
    if minutes == 0:
        return "zero"
    if minutes < 60:
        return "short"
    return "long"


def _variance(values: pd.Series) -> float:
    return float(values.var(ddof=0)) if len(values) else float("nan")


def fit_baselines(observations: pd.DataFrame, players: pd.DataFrame, as_of: str | pd.Timestamp,
                  *, recent_n: int = 4, prior_weight: float = DEFAULT_PRIOR_WEIGHT) -> pd.DataFrame:
    """Fit B0/B1 using only match rows published before ``as_of``.

    B1 uses a fixed prior weight of four position-level observations for state
    frequencies, conditional points and conditional minutes. Missing player
    history stays non-estimable; no missing value is converted to zero.
    """
    if prior_weight < 0 or recent_n < 1:
        raise ValueError("prior_weight et recent_n doivent être valides")
    obs = observations.copy()
    obs["kickoff_dt"] = pd.to_datetime(obs["kickoff_time"], utc=True, errors="coerce")
    cutoff = pd.Timestamp(as_of, tz="UTC") if pd.Timestamp(as_of).tzinfo is None else pd.Timestamp(as_of)
    obs = obs.loc[obs["kickoff_dt"] < cutoff].copy()
    if obs.empty:
        raise ValueError("aucune observation avant le cutoff")
    obs["state"] = obs["minutes"].map(minute_state)
    obs = obs.merge(players[["id", "position"]], on="id", how="left", validate="many_to_one")
    if obs["position"].isna().any():
        raise ValueError("joueur sans poste vérifié")

    position_counts = obs.groupby(["position", "state"], observed=False).size().unstack(fill_value=0)
    position_counts = position_counts.reindex(columns=STATES, fill_value=0)
    position_probs = position_counts.div(position_counts.sum(axis=1), axis=0)
    position_points = obs.groupby(["position", "state"], observed=False)["total_points"].agg(
        mean="mean", var=lambda values: values.var(ddof=0)
    )
    position_minutes = obs.groupby(["position", "state"], observed=False)["minutes"].mean()

    rows = []
    for player_id, player in players.set_index("id").iterrows():
        own = obs.loc[obs.id == player_id].sort_values(["kickoff_dt", "fixture"])
        recent = own.tail(recent_n)
        row = {"id": player_id, "position": player.position, "n_observations": len(own),
               "b0_recent_xp": recent.total_points.mean() if len(recent) else np.nan,
               "b0_season_xp": own.total_points.mean() if len(own) else np.nan}
        if own.empty:
            row.update({"b1_status": "not_estimable", "p_zero": np.nan, "p_short": np.nan,
                        "p_long": np.nan, "b1_xp_fixture": np.nan, "b1_expected_minutes": np.nan,
                        "b1_variance_fixture": np.nan})
            rows.append(row)
            continue
        pos = player.position
        prior_p = position_probs.loc[pos]
        counts = own.state.value_counts().reindex(STATES, fill_value=0).astype(float)
        probs = (counts + prior_weight * prior_p) / (len(own) + prior_weight)
        means = {}
        variances = {}
        expected_minutes = {}
        for state in STATES:
            if state == "zero":
                means[state] = 0.0
                variances[state] = 0.0
                expected_minutes[state] = 0.0
                continue
            state_rows = own.loc[own.state == state]
            prior_mean = position_points.loc[(pos, state), "mean"] if (pos, state) in position_points.index else np.nan
            prior_var = position_points.loc[(pos, state), "var"] if (pos, state) in position_points.index else np.nan
            prior_min = position_minutes.get((pos, state), np.nan)
            means[state] = ((state_rows.total_points.sum() + prior_weight * prior_mean) /
                            (len(state_rows) + prior_weight)) if pd.notna(prior_mean) else np.nan
            variances[state] = prior_var if pd.notna(prior_var) else np.nan
            expected_minutes[state] = ((state_rows.minutes.sum() + prior_weight * prior_min) /
                                       (len(state_rows) + prior_weight)) if pd.notna(prior_min) else np.nan
        def weighted(values):
            if any(probs[s] > 0 and pd.isna(values[s]) for s in STATES):
                return np.nan
            return sum(probs[s] * (values[s] if pd.notna(values[s]) else 0.0) for s in STATES)

        expected = weighted(means)
        row.update({"b1_status": "ok" if pd.notna(expected) else "not_estimable",
                    "p_zero": probs["zero"], "p_short": probs["short"], "p_long": probs["long"],
                    "b1_xp_fixture": expected, "b1_expected_minutes": weighted(expected_minutes)})
        second_moment = weighted({s: (variances[s] + means[s] ** 2) if pd.notna(variances[s]) and pd.notna(means[s]) else np.nan for s in STATES})
        row["b1_variance_fixture"] = second_moment - expected ** 2 if pd.notna(second_moment) and pd.notna(expected) else np.nan
        rows.append(row)
    result = pd.DataFrame(rows)
    probability_sum = result[["p_zero", "p_short", "p_long"]].sum(axis=1, min_count=1)
    result["probability_sum"] = probability_sum
    return result


def aggregate_horizon(predictions: pd.DataFrame, fixtures: pd.DataFrame | None,
                      *, first_gw: int, horizon: int, calendar_complete: bool = False) -> pd.DataFrame:
    """Sum fixture xP over H Gameweeks, preserving unknown-calendar diagnostics."""
    if horizon not in (1, 4, 6):
        raise ValueError("horizon doit être 1, 4 ou 6 Gameweeks")
    if fixtures is None or not calendar_complete:
        out = predictions[["id"]].copy()
        out["horizon"] = horizon
        out["expected_points"] = np.nan
        out["status"] = "calendar_not_versioned"
        return out
    needed = {"fixture_id", "event", "player_id", "kickoff_time"}
    if not needed.issubset(fixtures.columns):
        raise ValueError(f"colonnes calendrier manquantes: {sorted(needed - set(fixtures.columns))}")
    selected = fixtures.loc[fixtures.event.between(first_gw, first_gw + horizon - 1)]
    counts = selected.groupby("player_id").size().rename("fixture_count")
    out = predictions[["id", "b1_xp_fixture"]].copy()
    out["expected_points"] = out["b1_xp_fixture"] * out.id.map(counts).fillna(0)
    out["horizon"] = horizon
    out["status"] = "ok"
    return out.drop(columns=["b1_xp_fixture"])


def load_local_observations(cache_dir: str | Path = ".fpl_cache/2026-27/v1") -> pd.DataFrame:
    rows = []
    for path in sorted(Path(cache_dir).glob("element-summary-*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        player_id = int(path.stem.split("-")[-1])
        for row in payload.get("history", []):
            rows.append({"id": player_id, "fixture": row.get("fixture"), "kickoff_time": row.get("kickoff_time"),
                         "minutes": row.get("minutes"), "total_points": row.get("total_points")})
    return pd.DataFrame(rows)


def main() -> None:
    players = pd.read_parquet("df_players.parquet").reset_index(names="id")[["id", "position"]]
    observations = load_local_observations()
    predictions = fit_baselines(observations, players, "2026-12-16T15:00:00Z")
    predictions.to_csv("research_expected_points_snapshot.csv", index=False)
    metadata = {"as_of": "2026-12-16T15:00:00Z", "observations": len(observations),
                "players": len(players), "horizons": [1, 4, 6],
                "calendar_status": "calendar_not_versioned", "prior_weight": DEFAULT_PRIOR_WEIGHT}
    Path("research_expected_points_metadata.json").write_text(json.dumps(metadata, indent=2) + "\n")
    print(json.dumps(metadata))


if __name__ == "__main__":
    main()
