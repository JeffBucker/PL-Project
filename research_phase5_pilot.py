"""Small, read-only Phase 5 source and as-of feasibility pilot.

The pilot downloads only four compressed Randdalf bootstrap snapshots and two
small Vaastav GW CSV samples into memory. It writes metadata and join counts,
never raw payloads. Historical Vaastav labels are marked retrospective unless
their pre-deadline availability can be independently verified.
"""
from __future__ import annotations

import hashlib
import io
import json
import lzma
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

import pandas as pd

OUT = Path("research_phase5_pilot.json")
RANDDALF_BASE = "https://raw.githubusercontent.com/Randdalf/fplcache/main/"
VAASTAV_BASE = "https://raw.githubusercontent.com/vaastav/Fantasy-Premier-League/master/"
SNAPSHOTS = (
    "cache/2024/10/18/0631.json.xz",
    "cache/2024/10/25/0631.json.xz",
    "cache/2026/9/30/0512.json.xz",
    "cache/2026/10/10/0529.json.xz",
)
LABEL_SAMPLES = (
    "data/2024-25/gws/gw8.csv",
    "data/2024-25/gws/gw9.csv",
)


def fetch(url: str) -> tuple[bytes, str]:
    request = Request(url, headers={"User-Agent": "PL-Project-phase5-pilot"})
    with urlopen(request, timeout=30) as response:
        raw = response.read()
    return raw, hashlib.sha256(raw).hexdigest()


def snapshot_timestamp(path: str) -> datetime:
    _, year, month, day, filename = path.split("/")[:5]
    hhmm = filename.split(".", 1)[0]
    return datetime.strptime(f"{year}-{month}-{day}T{hhmm[:2]}:{hhmm[2:]}:00+00:00", "%Y-%m-%dT%H:%M:%S%z")


def nearest_events(bootstrap: dict, snapshot_time: datetime) -> list[dict[str, object]]:
    events = []
    for event in bootstrap.get("events", []):
        raw_deadline = event.get("deadline_time")
        try:
            deadline = datetime.fromisoformat(raw_deadline.replace("Z", "+00:00"))
        except (AttributeError, TypeError, ValueError):
            continue
        events.append((abs((deadline - snapshot_time).total_seconds()), {
            "id": event.get("id"), "deadline_time": raw_deadline,
            "finished": event.get("finished"), "data_checked": event.get("data_checked"),
            "snapshot_strictly_before_deadline": snapshot_time < deadline,
        }))
    return [item for _, item in sorted(events)[:3]]


def inspect_snapshot(path: str) -> dict[str, object]:
    raw, digest = fetch(RANDDALF_BASE + path)
    bootstrap = json.loads(lzma.decompress(raw))
    snapshot_time = snapshot_timestamp(path)
    elements = bootstrap.get("elements", [])
    ids = [element.get("id") for element in elements]
    return {
        "source": "Randdalf/fplcache",
        "path": path,
        "snapshot_time_utc": snapshot_time.isoformat(),
        "sha256": digest,
        "compressed_bytes": len(raw),
        "players": len(elements),
        "unique_player_ids": len(set(ids)),
        "bootstrap_keys": sorted({key for element in elements for key in element}),
        "nearest_events": nearest_events(bootstrap, snapshot_time),
        "_player_ids": set(ids),
    }


def inspect_labels(path: str) -> dict[str, object]:
    raw, digest = fetch(VAASTAV_BASE + path)
    frame = pd.read_csv(io.BytesIO(raw))
    id_column = "element" if "element" in frame.columns else "id"
    duplicate_rows = int(frame.duplicated([id_column]).sum())
    return {
        "source": "vaastav/Fantasy-Premier-League",
        "path": path,
        "sha256": digest,
        "bytes": len(raw),
        "rows": len(frame),
        "columns": sorted(frame.columns.tolist()),
        "id_column": id_column,
        "unique_player_ids": int(frame[id_column].nunique()),
        "duplicate_player_rows": duplicate_rows,
        "has_xp": "xP" in frame.columns,
        "has_total_points": "total_points" in frame.columns,
        "_player_ids": set(frame[id_column].dropna().astype(int)),
    }


def main() -> None:
    snapshots = [inspect_snapshot(path) for path in SNAPSHOTS]
    labels = [inspect_labels(path) for path in LABEL_SAMPLES]
    candidate_pairs = ((0, 0, 8), (1, 1, 9))
    candidate_joins = []
    for snapshot_index, label_index, target_gw in candidate_pairs:
        snapshot = snapshots[snapshot_index]
        label = labels[label_index]
        overlap = snapshot["_player_ids"] & label["_player_ids"]
        candidate_joins.append({
            "snapshot": snapshot["path"],
            "label_sample": label["path"],
            "target_gw": target_gw,
            "candidate_as_of_before_deadline": snapshot["nearest_events"][0]["snapshot_strictly_before_deadline"],
            "snapshot_players": snapshot["players"],
            "label_players": label["unique_player_ids"],
            "inner_join_players": len(overlap),
            "labels_without_snapshot_player": label["unique_player_ids"] - len(overlap),
            "snapshot_players_without_label": snapshot["unique_player_ids"] - len(overlap),
        })
    report = {
        "collected_at_utc": datetime.now(timezone.utc).isoformat(),
        "scope": "small public-source feasibility pilot; no raw payload stored",
        "sources": {
            "vaastav": {"license_observed": "MIT for repository; data ownership disclaimer points to FPL/Understat", "historical_labels": True, "point_in_time_verified": False, "notes": "README warns xP may be post-match and recommends shifting/excluding it"},
            "randdalf": {"license_observed": "Unlicense", "bootstrap_snapshots": True, "point_in_time_verified": False, "notes": "four snapshots/day; timestamp is repository path timestamp"},
            "eicyer": {"license_observed": "not declared in repository metadata inspected", "raw_snapshots": True, "point_in_time_verified": "candidate only"},
            "topmarx": {"repository_path_checked": "TopMarx/official-fpl", "accessible": False},
        },
        "snapshots": snapshots,
        "labels": labels,
        "as_of_join": {
            "status": "reconstruction_only_not_certified",
            "rule": "candidate bootstrap snapshot must be strictly earlier than the decision deadline; target labels and ep_this are not used as features",
            "reason": "the sampled historical labels are published retrospectively and no independent pre-deadline publication timestamp was established for each target GW",
            "candidate_joins": candidate_joins,
            "join_keys": ["season", "player_id", "target_gw"],
            "required_before_certification": ["verified deadline UTC", "snapshot publication timestamp", "historical player identity mapping", "calendar version at cutoff", "label finalization timestamp"],
        },
        "conclusion": "No certified point-in-time backtest is admissible from this pilot alone; continue append-only acquisition and timestamp validation before 5B.",
    }
    for item in snapshots + labels:
        item.pop("_player_ids", None)
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"snapshots": len(snapshots), "label_samples": len(labels), "status": report["as_of_join"]["status"], "output": str(OUT)}))


if __name__ == "__main__":
    main()
