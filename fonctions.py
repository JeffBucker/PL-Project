"""Collecte FPL: aucune donnée inconnue n'est assimilée à zéro.

Compatible avec les deux fonctions publiques existantes; le client et le snapshot
sont facultatifs. Les calculs portent sur les N dernières lignes de history,
y compris les matchs à 0 minute, comme auparavant.
"""
from __future__ import annotations

import json
import math
import os
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

import httpx
import numpy as np
import pandas as pd

BASE_URL = "https://fantasy.premierleague.com/api"
STATS = {
    "minutes_last": "minutes",
    "xGI_last": "expected_goal_involvements",
    "xG_last": "expected_goals",
    "ict_last": "ict_index",
    "total_points_last": "total_points",
}
TRANSFERS = {"transfers_in": "transfers_in", "transfers_out": "transfers_out"}
FIELDS = tuple(STATS.values()) + tuple(TRANSFERS.values())


class FPLDataError(RuntimeError):
    """Réponse indisponible ou structure non conforme."""


class RateLimitError(FPLDataError):
    """Limite de requêtes: il faut interrompre la collecte."""


def _player_id(value):
    if isinstance(value, (bool, np.bool_)):
        raise ValueError("ID joueur invalide")
    try:
        value_as_int = int(value)
        if float(value) != value_as_int or value_as_int <= 0:
            raise ValueError
        return value_as_int
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError(f"ID joueur invalide: {value!r}") from exc


def _ids(df):
    if "id" in df.columns:
        values = df["id"]
    elif df.index.name == "id":
        values = df.index
    else:
        raise ValueError("Colonne id ou index nommé id requis")
    return [_player_id(v) for v in values]


def _window(n):
    if isinstance(n, (bool, np.bool_)) or not isinstance(n, (int, np.integer)) or n <= 0:
        raise ValueError("n_last_matches doit être un entier strictement positif")
    return int(n)


def _number(value, field):
    """None pour absent, invalide, infini ou incohérent; les vrais zéros restent 0."""
    if isinstance(value, (bool, np.bool_)):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(num) or (field != "total_points" and num < 0):
        return None
    if field in ("minutes", "total_points", "transfers_in", "transfers_out") and not num.is_integer():
        return None
    return num


def _validate_history(payload, player_id):
    if not isinstance(payload, dict) or not isinstance(payload.get("history"), list):
        raise FPLDataError("history absent ou non-liste")
    history = payload["history"]
    for row in history:
        if not isinstance(row, dict):
            raise FPLDataError("history: ligne non objet")
        if "element" in row:
            try:
                valid = _player_id(row["element"]) == player_id
            except ValueError:
                valid = False
            if not valid:
                raise FPLDataError("history: element ne correspond pas au joueur")
    return tuple(history)


def season_namespace(bootstrap):
    """Année de la GW1 (ID joueur réutilisable d'une saison à l'autre)."""
    try:
        gw1 = next(e for e in bootstrap["events"] if e["id"] == 1)
        year = datetime.fromisoformat(gw1["deadline_time"].replace("Z", "+00:00")).year
    except (KeyError, StopIteration, TypeError, ValueError, AttributeError) as exc:
        raise FPLDataError("Impossible de déterminer la saison via la GW1") from exc
    return f"{year}-{(year + 1) % 100:02d}"


@dataclass(frozen=True)
class HistoryResult:
    history: tuple | None
    source: str  # api, memory, disk, error
    fetched_at: float | None = None
    error: str | None = None


class FPLClient:
    """Client séquentiel réutilisant les connexions HTTP et un cache TTL optionnel.

    Le cache disque est local, en JSON, par saison et ID; aucune erreur ni donnée
    partielle (champs numériques invalides) n'y est écrite. Pas de stale fallback.
    """
    def __init__(
        self, *, season=None, cache_dir=None, ttl_seconds=900, timeout=12,
        max_attempts=3, max_retry_wait=60, transport=None, clock=time.time,
        sleep=time.sleep,
    ):
        if not math.isfinite(ttl_seconds) or ttl_seconds < 0:
            raise ValueError("TTL invalide")
        if not isinstance(max_attempts, int) or max_attempts < 1:
            raise ValueError("max_attempts invalide")
        if not math.isfinite(max_retry_wait) or max_retry_wait < 0:
            raise ValueError("max_retry_wait invalide")
        if cache_dir is not None and (
            not isinstance(season, str) or not season or
            any(c not in "0123456789-" for c in season)
        ):
            raise ValueError("Le cache disque exige une saison explicite (ex. 2026-27)")
        self.cache_dir = Path(cache_dir) / season / "v1" if cache_dir is not None else None
        self.ttl_seconds = ttl_seconds
        self.max_attempts = max_attempts
        self.max_retry_wait = max_retry_wait
        self.clock, self.sleep = clock, sleep
        self.http = httpx.Client(
            timeout=httpx.Timeout(timeout), transport=transport,
            headers={"Accept": "application/json", "User-Agent": "PL-Project/1.0"},
        )
        self.memory = {}
        self.cache_warnings = []

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.http.close()

    def _retry_delay(self, attempt, header):
        delay = min(2 ** attempt, self.max_retry_wait)
        if header:
            try:
                requested = float(header)
            except ValueError:
                try:
                    requested = parsedate_to_datetime(header).timestamp() - self.clock()
                except (TypeError, ValueError, OverflowError):
                    requested = 0
            if math.isfinite(requested):
                delay = max(delay, requested)
        return delay

    def fetch_json(self, endpoint):
        """GET strict, avec timeout, tentatives bornées et Retry-After."""
        url = f"{BASE_URL}/{endpoint.strip('/')}/"
        for attempt in range(self.max_attempts):
            header = None
            error_class = FPLDataError
            try:
                response = self.http.get(url)
                status = response.status_code
                if status == 200:
                    try:
                        return response.json()
                    except (ValueError, UnicodeError) as exc:
                        raise FPLDataError(f"{endpoint}: JSON invalide") from exc
                if status not in (408, 429, 500, 502, 503, 504):
                    raise FPLDataError(f"{endpoint}: HTTP {status}")
                message = f"{endpoint}: HTTP {status}"
                header = response.headers.get("Retry-After")
                if status == 429:
                    error_class = RateLimitError
            except httpx.TransportError as exc:
                message = f"{endpoint}: {type(exc).__name__}"
            if attempt + 1 == self.max_attempts:
                raise error_class(message)
            delay = self._retry_delay(attempt, header)
            if delay > self.max_retry_wait:
                raise error_class(f"{message}; Retry-After trop long ({delay:.0f}s)")
            self.sleep(delay)
        raise AssertionError("Unreachable")

    def _fresh(self, timestamp):
        age = self.clock() - timestamp
        return 0 <= age < self.ttl_seconds

    def _cache_path(self, player_id):
        return self.cache_dir / f"element-summary-{player_id}.json"

    def _read_disk(self, player_id):
        if self.cache_dir is None:
            return None
        try:
            record = json.loads(self._cache_path(player_id).read_text(encoding="utf-8"))
            timestamp = float(record["fetched_at"])
            if record["player_id"] != player_id or not self._fresh(timestamp):
                return None
            history = _validate_history(record, player_id)
            if not self._cacheable(history):
                return None
            return HistoryResult(history, "disk", timestamp)
        except FileNotFoundError:
            return None
        except (OSError, ValueError, TypeError, KeyError, FPLDataError) as exc:
            self.cache_warnings.append(f"Cache {player_id}: {type(exc).__name__}")
            return None

    @staticmethod
    def _cacheable(history):
        return all(_number(row.get(field), field) is not None for row in history for field in FIELDS)

    def _write_disk(self, player_id, result):
        if self.cache_dir is None:
            return
        tmp = None
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.cache_dir,
                                             delete=False) as out:
                tmp = Path(out.name)
                json.dump({"player_id": player_id, "fetched_at": result.fetched_at,
                           "history": result.history}, out, allow_nan=False)
            os.replace(tmp, self._cache_path(player_id))
        except (OSError, ValueError, TypeError) as exc:
            self.cache_warnings.append(f"Écriture cache {player_id}: {type(exc).__name__}")
        finally:
            if tmp is not None:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass

    def history(self, player_id):
        player_id = _player_id(player_id)
        cached = self.memory.get(player_id)
        if cached is not None and self._fresh(cached.fetched_at):
            return HistoryResult(cached.history, "memory", cached.fetched_at)
        self.memory.pop(player_id, None)
        disk = self._read_disk(player_id)
        if disk is not None:
            self.memory[player_id] = disk
            return disk
        payload = self.fetch_json(f"element-summary/{player_id}")
        history = _validate_history(payload, player_id)
        result = HistoryResult(history, "api", self.clock())
        if self._cacheable(history):
            self.memory[player_id] = result
            self._write_disk(player_id, result)
        return result


def fetch_histories(df_players, client=None, *, max_consecutive_errors=5):
    """Une acquisition par ID distinct, y compris en cas d'erreur, par snapshot.

    Après un 429 persistant ou plusieurs erreurs consécutives, protège l'API.
    Les IDs restants sont explicitement marqués indisponibles.
    """
    if max_consecutive_errors < 1:
        raise ValueError("max_consecutive_errors doit être positif")
    ids = list(dict.fromkeys(_ids(df_players)))
    if client is None:
        with FPLClient() as own:
            return fetch_histories(df_players, own, max_consecutive_errors=max_consecutive_errors)
    results = {}
    consecutive = 0
    stop_reason = None
    for pid in ids:
        if stop_reason is not None:
            results[pid] = HistoryResult(None, "error", error=stop_reason)
            continue
        try:
            results[pid] = client.history(pid)
            consecutive = 0
        except FPLDataError as exc:
            results[pid] = HistoryResult(None, "error", error=str(exc))
            consecutive += 1
            if isinstance(exc, RateLimitError) or consecutive >= max_consecutive_errors:
                stop_reason = "Collecte interrompue: limite API ou erreurs consécutives"
    return results


def _summarize(result, n, fields, *, aggregate):
    values = {name: np.nan for name in fields}
    missing = []
    count = None
    if result.history is None:
        status = "api_error"
    else:
        recent = result.history[-n:]
        count = len(recent)
        if not recent:
            status = "no_history"
        else:
            for name, field in fields.items():
                numbers = [_number(row.get(field), field) for row in recent]
                if any(v is None for v in numbers):
                    missing.append(name)
                else:
                    values[name] = sum(numbers) / count if aggregate == "mean" else sum(numbers)
            status = "partial_data" if missing else "short_history" if count < n else "ok"
    return values, {
        "status": status, "n_matches": count, "missing_fields": ",".join(missing),
        "source": result.source, "fetched_at": (
            datetime.fromtimestamp(result.fetched_at, timezone.utc).isoformat()
            if result.fetched_at is not None else None
        ), "error": result.error,
    }


def _summaries(df_players, n, fields, aggregate, client, snapshot):
    n = _window(n)
    ids = _ids(df_players)
    if snapshot is None:
        snapshot = fetch_histories(df_players, client)
    absent = set(ids) - set(snapshot)
    if absent:
        raise ValueError(f"Snapshot incomplet, IDs absents: {sorted(absent)}")
    by_id = {pid: _summarize(snapshot[pid], n, fields, aggregate=aggregate) for pid in dict.fromkeys(ids)}
    return ids, [by_id[pid] for pid in ids]


def _add_metadata(frame, summaries, prefix, n):
    meta = [m for _, m in summaries]
    for key in ("status", "n_matches", "missing_fields", "source", "fetched_at", "error"):
        vals = [m[key] for m in meta]
        frame[f"{prefix}_{key}"] = pd.array(vals, dtype="Int64" if key == "n_matches" else "string")
    frame[f"{prefix}_window"] = pd.array([n] * len(frame), dtype="Int64")


def enrich_players_with_last_n_matches_data(df_players, n_last_matches=4, *, client=None, snapshot=None):
    """Copie enrichie: ordre, nombre de lignes et index inchangés."""
    _, summaries = _summaries(df_players, n_last_matches, STATS, "mean", client, snapshot)
    out = df_players.copy()
    for col in STATS:
        # Assignation positionnelle d'un tableau, jamais .at avec un compteur.
        out[col] = np.array([values[col] for values, _ in summaries], dtype=float)
    _add_metadata(out, summaries, "history", n_last_matches)
    return out


def get_recent_transfers(df_players, n_last_matches=4, *, client=None, snapshot=None):
    """Même contrat id/web_name/3 totaux; informations de qualité en plus."""
    if "web_name" not in df_players.columns:
        raise ValueError("Colonne web_name requise")
    ids, summaries = _summaries(df_players, n_last_matches, TRANSFERS, "sum", client, snapshot)
    out = pd.DataFrame({"id": ids, "web_name": df_players["web_name"].to_numpy()})
    for col in TRANSFERS:
        out[col] = pd.array([values[col] for values, _ in summaries], dtype="Int64")
    # Si l'un des deux est inconnu, le total est inconnu aussi.
    out["total_transfers"] = out["transfers_in"] + out["transfers_out"]
    _add_metadata(out, summaries, "transfers", n_last_matches)
    return out


def safe_divide(numerator, denominator):
    """Un quotient non défini reste NaN, notamment si le dénominateur est nul."""
    a = pd.to_numeric(numerator, errors="coerce").replace([np.inf, -np.inf], np.nan)
    b = pd.to_numeric(denominator, errors="coerce").replace([np.inf, -np.inf], np.nan)
    return (a / b.where(b > 0)).replace([np.inf, -np.inf], np.nan)


# Colonnes effectivement lues dans optim1/optim2, y compris termes de poids nul:
# en Python 0 * NaN vaut NaN, puis PuLP refuse les coefficients non finis.
OPTIM_NUMERIC = (
    "price", "minutes", "points_per_cost", "selected_by_percent", "ict_index",
    "minutes_last", "total_points_last", "ict_last", "goals_conceded_per_90",
    "xGI_last", "saves_per_90", "clean_sheets_per_90",
    "defensive_contribution_per_90", "fdr_next_6", "total_points_last_per_xGI_last",
)


def prepare_optimizer_input(df, *, allow_exclusion=False):
    """Sépare l'audit brut de la table solveur, sans modifier les coefficients.

    Convention héritée, UNIQUEMENT sur la copie solveur: ratio points/xGI = 0
    si xGI est réellement mesuré à zéro ET points connus. Jamais pour une
    indisponibilité API. Les autres valeurs requises doivent être finies.
    """
    if df.index.name != "id" or not df.index.is_unique or df.index.hasnans:
        raise ValueError("Index id unique et non nul requis avant export")
    out = df.copy()
    zero_ratio = (out["xGI_last"].eq(0) & np.isfinite(out["total_points_last"]))
    out.loc[zero_ratio, "total_points_last_per_xGI_last"] = 0.0
    numeric = out[list(OPTIM_NUMERIC)].apply(pd.to_numeric, errors="coerce").astype(float)
    invalid = ~np.isfinite(numeric)
    invalid["position"] = ~out["position"].isin(["GKP", "DEF", "MID", "FWD"])
    invalid["team_name"] = out["team_name"].isna() | out["team_name"].eq("")
    invalid["history_status"] = ~out["history_status"].isin(["ok", "short_history", "partial_data"])
    invalid["price_positive"] = ~(numeric["price"] > 0)
    mask = invalid.any(axis=1)
    reasons = pd.Series([",".join(row.index[row]) for _, row in invalid.loc[mask].iterrows()],
                        index=out.index[mask], dtype="string")
    excluded = out.loc[mask, ["web_name", "history_status"]].copy()
    excluded["reason"] = reasons
    if mask.any() and not allow_exclusion:
        raise FPLDataError(
            f"{int(mask.sum())} joueurs incomplets; export solveur bloqué. "
            "Examiner l'audit; allow_exclusion=True uniquement après décision explicite."
        )
    out[list(OPTIM_NUMERIC)] = numeric
    return out.loc[~mask].copy(), excluded
