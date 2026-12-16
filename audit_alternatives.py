"""Second-optimum diagnostics for the nine Phase 2 witness portfolios."""
from pathlib import Path

import pandas as pd
from pulp import HiGHS, LpBinary, LpMaximize, LpProblem, LpSolveStatus, lpSum

DATA = Path("df_players.parquet")
WEIGHTS = {
    "points_per_cost": 0.2, "ict_index": 0.1, "minutes_last": 0.1,
    "total_points_last": 0.2, "ict_last": 0.2, "goals_conceded_per_90": -0.2,
    "xGI_last": 0.1, "saves_per_90": 0.1, "clean_sheets_per_90": 0.1,
    "defensive_contribution_per_90": 0.1, "fdr_next_6": -0.3,
    "total_points_last_per_xGI_last": 0.0,
}
MASKS = {
    "goals_conceded_per_90": {"GKP", "DEF"}, "xGI_last": {"MID", "FWD"},
    "saves_per_90": {"GKP"}, "clean_sheets_per_90": {"GKP", "DEF"},
    "defensive_contribution_per_90": {"GKP", "DEF"},
    "total_points_last_per_xGI_last": {"MID", "FWD"},
}
QUOTAS = {"GKP": 2, "DEF": 5, "MID": 5, "FWD": 3}
BUDGETS = [1000, 1200, 1500]


df = pd.read_parquet(DATA).reset_index(names="id")


def contributions(method):
    out = pd.DataFrame(0.0, index=df.index, columns=WEIGHTS)
    for factor, weight in WEIGHTS.items():
        positions = MASKS.get(factor)
        mask = df.position.isin(positions) if positions else pd.Series(True, index=df.index)
        values = df.loc[mask, factor]
        if method == "position_z":
            values = values.groupby(df.loc[mask, "position"], group_keys=False).transform(
                lambda g: (g - g.mean()) / g.std(ddof=0) if g.std(ddof=0) > 0 else g * 0
            )
        elif method == "percentile_position":
            values = values.groupby(df.loc[mask, "position"]).rank(method="average", pct=True)
        out.loc[mask, factor] = weight * values
    return out


def solve(score, budget, excluded_ids=None):
    problem = LpProblem("FPL_alternative_optimum", LpMaximize)
    variables = [problem.add_variable(f"player_{i}", cat=LpBinary) for i in df.index]
    problem += lpSum(float(score.iloc[i]) * variables[i] for i in df.index)
    problem += lpSum(variables) == 15
    for position, quota in QUOTAS.items():
        problem += lpSum(variables[i] for i in df.index if df.iloc[i].position == position) == quota
    for club in df.team_name.unique():
        problem += lpSum(variables[i] for i in df.index if df.iloc[i].team_name == club) <= 3
    problem += lpSum(float(df.iloc[i].price) * variables[i] for i in df.index) <= budget
    if excluded_ids is not None:
        problem += lpSum(variables[i] for i in df.index if df.iloc[i].id in excluded_ids) <= len(excluded_ids) - 1
    result = problem.solve(HiGHS(msg=False))
    status = LpSolveStatus(result.status).name
    selected = [i for i, variable in enumerate(variables) if variable.value() is not None and abs(float(variable.value()) - 1) < 1e-6]
    return status, selected


rows = []
for method in ["original", "position_z", "percentile_position"]:
    score = contributions(method).sum(axis=1)
    for budget in BUDGETS:
        status, primary = solve(score, budget)
        primary_ids = set(df.iloc[primary].id)
        second_status, second = solve(score, budget, primary_ids)
        second_ids = set(df.iloc[second].id)
        primary_value = float(score.iloc[primary].sum())
        second_value = float(score.iloc[second].sum())
        rows.append({
            "method": method, "budget_units": budget, "primary_status": status,
            "primary_score_full_precision": primary_value,
            "primary_cost_units": float(df.iloc[primary].price.sum()),
            "primary_ids": ",".join(str(x) for x in sorted(primary_ids)),
            "second_status": second_status,
            "second_score_full_precision": second_value,
            "objective_gap": primary_value - second_value,
            "second_cost_units": float(df.iloc[second].price.sum()),
            "second_overlap": len(primary_ids & second_ids),
            "second_jaccard": len(primary_ids & second_ids) / len(primary_ids | second_ids),
            "second_ids": ",".join(str(x) for x in sorted(second_ids)),
        })

pd.DataFrame(rows).to_csv("audit_alternatives_results.csv", index=False)
print(pd.DataFrame(rows).to_string(index=False))
