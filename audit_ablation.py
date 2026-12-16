"""Phase 3 descriptive ablation audit for optim2.

This script is deliberately separate from production notebooks. It uses the
local player snapshot, nominal weights, fixed position masks and the same FPL
constraints as audit_normalisation.ipynb. It writes only CSV diagnostics.
"""
from __future__ import annotations

import hashlib
import itertools
import json
from pathlib import Path

import numpy as np
import pandas as pd
from pulp import HiGHS, LpBinary, LpMaximize, LpProblem, LpSolveStatus, lpSum

DATA = Path("df_players.parquet")
OUT = Path("audit_ablation_results.csv")
BUDGETS = [1000, 1200, 1500]
QUOTAS = {"GKP": 2, "DEF": 5, "MID": 5, "FWD": 3}
WEIGHTS = {
    "points_per_cost": 0.2, "ict_index": 0.1, "minutes_last": 0.1,
    "total_points_last": 0.2, "ict_last": 0.2,
    "goals_conceded_per_90": -0.2, "xGI_last": 0.1,
    "saves_per_90": 0.1, "clean_sheets_per_90": 0.1,
    "defensive_contribution_per_90": 0.1, "fdr_next_6": -0.3,
    "total_points_last_per_xGI_last": 0.0,
}
MASKS = {
    "goals_conceded_per_90": {"GKP", "DEF"},
    "xGI_last": {"MID", "FWD"},
    "saves_per_90": {"GKP"},
    "clean_sheets_per_90": {"GKP", "DEF"},
    "defensive_contribution_per_90": {"GKP", "DEF"},
    "total_points_last_per_xGI_last": {"MID", "FWD"},
}
GROUPS = {
    "A_minutes": ["minutes_last"],
    "B_points_history": ["points_per_cost", "total_points_last"],
    "C_ict": ["ict_index", "ict_last"],
    "D_offensive_threat": ["xGI_last"],
    "E_fdr": ["fdr_next_6"],
    "F_defence": ["goals_conceded_per_90", "clean_sheets_per_90", "saves_per_90", "defensive_contribution_per_90"],
}
FACTORS = list(WEIGHTS)


def scale(values: pd.Series, method: str) -> pd.Series:
    if method == "original":
        return values.astype(float)
    if method == "position_z":
        return values.groupby(df.loc[values.index, "position"], group_keys=False).transform(
            lambda g: (g - g.mean()) / g.std(ddof=0) if g.std(ddof=0) > 0 else g * 0
        )
    if method == "percentile_position":
        return values.groupby(df.loc[values.index, "position"]).rank(method="average", pct=True)
    raise ValueError(method)


def contribution_table(method: str) -> pd.DataFrame:
    out = pd.DataFrame(0.0, index=df.index, columns=FACTORS)
    for factor, weight in WEIGHTS.items():
        positions = MASKS.get(factor)
        mask = df["position"].isin(positions) if positions else pd.Series(True, index=df.index)
        out.loc[mask, factor] = weight * scale(df.loc[mask, factor], method)
    return out


def solve(score: pd.Series, budget: int) -> tuple[str, list[int]]:
    problem = LpProblem("FPL_ablation_audit", LpMaximize)
    variables = [problem.add_variable(f"player_{i}", cat=LpBinary) for i in df.index]
    problem += lpSum(float(score.iloc[i]) * variables[i] for i in df.index)
    problem += lpSum(variables) == 15
    for position, quota in QUOTAS.items():
        problem += lpSum(variables[i] for i in df.index if df.iloc[i]["position"] == position) == quota
    for club in df["team_name"].unique():
        problem += lpSum(variables[i] for i in df.index if df.iloc[i]["team_name"] == club) <= 3
    problem += lpSum(float(df.iloc[i]["price"]) * variables[i] for i in df.index) <= budget
    result = problem.solve(HiGHS(msg=False))
    status = LpSolveStatus(result.status).name
    if status != "Optimal":
        raise RuntimeError(status)
    selected = [i for i, variable in enumerate(variables) if variable.value() is not None and abs(float(variable.value()) - 1) < 1e-6]
    return status, selected


def checks(selected: list[int], budget: int) -> dict[str, object]:
    chosen = df.iloc[selected]
    counts = chosen["position"].value_counts()
    return {
        "players": len(selected), "budget_ok": float(chosen.price.sum()) <= budget,
        "club_max_ok": int(chosen.team_name.value_counts().max()) <= 3,
        "quotas_ok": all(int(counts.get(p, 0)) == q for p, q in QUOTAS.items()),
        "cost_units": float(chosen.price.sum()), "margin_units": float(budget - chosen.price.sum()),
        "ownership": float(chosen.selected_by_percent.sum()),
    }


def spearman(a: pd.Series, b: pd.Series) -> float:
    ar, br = a.rank(method="average"), b.rank(method="average")
    return float(ar.corr(br)) if ar.nunique() > 1 and br.nunique() > 1 else float("nan")


df = pd.read_parquet(DATA).reset_index(names="id")
assert df.id.is_unique
assert all(df[f].notna().all() for f in FACTORS)
tables = {method: contribution_table(method) for method in ["original", "position_z", "percentile_position"]}
scores = {method: table.sum(axis=1) for method, table in tables.items()}

solutions: dict[tuple[str, str, int], list[int]] = {}
rows: list[dict[str, object]] = []
states = {"complete": [], **{name: factors for name, factors in GROUPS.items()}, "ABC_joint": GROUPS["A_minutes"] + GROUPS["B_points_history"] + GROUPS["C_ict"]}
for method, table in tables.items():
    full = table.sum(axis=1)
    full_selected_by_budget = {}
    for budget in BUDGETS:
        _, complete_selected = solve(full, budget)
        full_selected_by_budget[budget] = complete_selected
    for state, removed in states.items():
        score = full if state == "complete" else full - table[removed].sum(axis=1)
        for budget in BUDGETS:
            status, selected = solve(score, budget)
            solutions[(method, state, budget)] = selected
            selected_set = set(df.iloc[selected].id)
            complete_selected = full_selected_by_budget[budget]
            full_selected = set(df.iloc[complete_selected].id)
            overlap = len(selected_set & full_selected)
            row = {"method": method, "state": state, "removed_factors": ",".join(removed), "budget_units": budget,
                   "status": status, **checks(selected, budget), "overlap_with_complete": overlap,
                   "jaccard_with_complete": overlap / len(selected_set | full_selected),
                   "entrants": len(selected_set - full_selected), "exits": len(full_selected - selected_set),
                   "regret_complete_objective": float(full[df.id.isin(full_selected)].sum() - full.iloc[selected].sum()),
                   "ids": ",".join(str(x) for x in sorted(selected_set))}
            for position, quota in QUOTAS.items():
                a = set(df.iloc[selected].loc[df.iloc[selected].position == position, "id"])
                b = set(df.iloc[complete_selected].loc[df.iloc[complete_selected].position == position, "id"])
                row[f"overlap_{position}"] = len(a & b)
                row[f"rank_spearman_{position}"] = spearman(score[df.position == position], full[df.position == position])
                row[f"top_{position}_overlap"] = len(set(score[df.position == position].nlargest(quota).index) & set(full[df.position == position].nlargest(quota).index))
            rows.append(row)

pd.DataFrame(rows).to_csv(OUT, index=False)
meta = {
    "data_sha256": hashlib.sha256(DATA.read_bytes()).hexdigest(), "data_rows": len(df),
    "position_counts": df.position.value_counts().to_dict(), "short_history": int((df.history_n_matches < 4).sum()),
    "methods": list(tables), "budgets": BUDGETS, "groups": GROUPS, "states": list(states),
    "rows_written": len(rows), "factor_order": FACTORS,
}
Path("audit_ablation_metadata.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n")
print(json.dumps(meta, ensure_ascii=False))
