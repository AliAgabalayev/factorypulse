import csv
from datetime import date
from functools import cache
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "synthetic" / "kaspia_v1"
BASELINE = ("2026-09-07", "2026-11-01")
CURRENT = ("2026-11-02", "2026-11-29")
WINDOWS = {"baseline": BASELINE, "current": CURRENT}
ENTITY_COLUMNS = {"line": "line_id", "machine": "machine_id", "sku": "sku_id"}

RUN_NUMBERS = (
    "planned_busy_min", "run_min", "produced_units", "good_units", "scrap_units",
    "short_stop_count",
)


@cache
def read_rows(name):
    with (DATA_DIR / f"{name}.csv").open(encoding="utf-8", newline="") as source:
        return tuple({key: value or None for key, value in row.items()} for row in csv.DictReader(source))


@cache
def production():
    cycles = {
        (row["machine_id"], row["sku_id"]): float(row["ideal_cycle_min"])
        for row in read_rows("routings")
    }
    runs = []
    for row in read_rows("production_runs"):
        run = {**row, **{key: int(row[key]) for key in RUN_NUMBERS}}
        cycle = cycles[run["machine_id"], run["sku_id"]]
        run["ideal_x_produced"] = cycle * run["produced_units"]
        run["ideal_x_good"] = cycle * run["good_units"]
        runs.append(run)
    return tuple(runs)


@cache
def runs_by_id():
    return {row["run_id"]: row for row in production()}


@cache
def downtime():
    return tuple({
        **row,
        "date": runs_by_id()[row["run_id"]]["date"],
        "line_id": runs_by_id()[row["run_id"]]["line_id"],
        "sku_id": runs_by_id()[row["run_id"]]["sku_id"],
        "duration_min": int(row["duration_min"]),
    } for row in read_rows("downtime_events"))


@cache
def entity_ids(entity_type):
    if entity_type == "plant":
        return ("PLANT",)
    if entity_type not in ENTITY_COLUMNS:
        raise ValueError(f"Unknown entity type: {entity_type}")
    column = ENTITY_COLUMNS[entity_type]
    return tuple(sorted({row[column] for row in production()}))


def select_entity(rows, entity_type, entity_id):
    if entity_id not in entity_ids(entity_type):
        raise ValueError(f"Unknown {entity_type}: {entity_id}")
    if entity_type == "plant":
        return rows
    column = ENTITY_COLUMNS[entity_type]
    return [row for row in rows if row[column] == entity_id]


def parse_window(window, default):
    if window is None:
        return default
    if isinstance(window, str) and window in WINDOWS:
        return WINDOWS[window]
    if isinstance(window, dict):
        return date_range(window.get("date_from"), window.get("date_to"))
    raise ValueError("Window must be baseline, current, or an object with date_from and date_to")


def date_range(date_from, date_to):
    try:
        start, end = [date.fromisoformat(value).isoformat() for value in (date_from, date_to)]
    except (ValueError, TypeError) as error:
        raise ValueError("Use ISO dates for date_from and date_to") from error
    if start > end:
        raise ValueError("date_from must be on or before date_to")
    return start, end


def in_window(rows, window):
    start, end = window
    return [row for row in rows if start <= row["date"] <= end]
