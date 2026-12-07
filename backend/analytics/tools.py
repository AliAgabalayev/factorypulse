from collections import defaultdict
from datetime import date, datetime, timedelta
from functools import cache
from itertools import combinations
from math import prod, sqrt

import numpy as np

from .data import (
    BASELINE, CURRENT, date_range, downtime, entity_ids, in_window, parse_window,
    production, read_rows, runs_by_id, select_entity,
)
from .evidence import register
from .kpi import (
    CORE_KPIS, FACTORS, KPI_PARTS, aggregate, difference, kitagawa, lmdi, measure, ratio,
    two_proportion_z,
)

RUN_FILES = ("production_runs.csv", "routings.csv")
DOWNTIME_FILES = ("production_runs.csv", "downtime_events.csv")
PERIODS = {"baseline": BASELINE, "current": CURRENT}
DIMENSIONS = ("material_lot_id", "shift", "operator_id")
LOG_FILES = {
    "logbook": "shift_logbook.csv",
    "work_orders": "maintenance_work_orders.csv",
    "downtime_notes": "downtime_events.csv",
}
DOWNTIME_METRICS = (
    "downtime_minutes", "downtime_minutes_per_planned_hour", "downtime_incidents",
)
BOOTSTRAP_SEED = 20261129
BOOTSTRAP_SAMPLES = 4096
BOOTSTRAP_SCALE = sqrt(8 / 7)
KPI_FLOORS = dict.fromkeys((*FACTORS, "oee"), 0.015) | {"scrap_rate": 0.005}
THROUGHPUT_FLOOR = 0.03
KPI_FAMILIES = {"quality_std": "scrap_rate", "units_per_run_hour": "performance",
                "good_per_planned_hour": "oee"}


def entity(kind, id_):
    return {"type": kind, "id": id_}


def group_rows(rows, *columns):
    groups = defaultdict(list)
    for row in rows:
        key = "|".join(row[column] if row[column] is not None else "(missing)" for column in columns)
        groups[key].append(row)
    return dict(sorted(groups.items()))


def output(result, rows, files, filters, entities):
    return dict(result=result, rows=rows, files=files, filters=filters, entities=entities)


def measures(rows, kpis):
    totals = aggregate(rows)
    return {kpi: measure(totals, kpi) for kpi in kpis}


def comparison(rows0, rows1, kpis):
    baseline = measures(rows0, kpis)
    current = measures(rows1, kpis)
    return {kpi: {
        "baseline": baseline[kpi],
        "current": current[kpi],
        "delta": difference(baseline[kpi]["value"], current[kpi]["value"]),
    } for kpi in kpis}


@cache
def plant_overview():
    runs = production()
    entities = [entity(kind, id_) for kind in ("plant", "line", "machine") for id_ in entity_ids(kind)]
    records = []
    for ref in entities:
        scoped = select_entity(runs, ref["type"], ref["id"])
        periods = [in_window(scoped, window) for window in PERIODS.values()]
        kpis = {
            kpi: {
                "baseline": metric["baseline"]["value"],
                "current": metric["current"]["value"],
                "delta": metric["delta"],
                "components": {period: metric[period] for period in PERIODS},
            }
            for kpi, metric in comparison(*periods, CORE_KPIS).items()
        }
        records.append({"entity": ref, "kpis": kpis})
    return output(
        {"entities": records, "windows": PERIODS, "synthetic": True},
        len(runs), RUN_FILES, {"windows": PERIODS}, entities,
    )


@cache
def bootstrap_windows():
    start = date.fromisoformat(BASELINE[0])
    return tuple(
        ((start + timedelta(weeks=week)).isoformat(),
         (start + timedelta(weeks=week, days=6)).isoformat())
        for week in range(8)
    )


@cache
def bootstrap_draws():
    return np.random.default_rng(BOOTSTRAP_SEED).integers(
        len(bootstrap_windows()), size=(BOOTSTRAP_SAMPLES, 12)
    )


def calibrated_threshold(blocks, floor=0, *, one_sided=False):
    # Rebuild an eight-week baseline and a four-week current period for each draw.
    weekly_pairs = np.asarray(blocks, dtype=float)
    samples = weekly_pairs[bootstrap_draws()]
    numerators0, denominators0 = samples[:, :8].sum(axis=1).T
    numerators1, denominators1 = samples[:, 8:].sum(axis=1).T
    valid = (denominators0 > 0) & (denominators1 > 0)
    deltas = numerators1[valid] / denominators1[valid] - numerators0[valid] / denominators0[valid]
    if not deltas.size:
        return None
    if not one_sided:
        deltas = np.abs(deltas)

    first_half = ratio(*weekly_pairs[:4].sum(axis=0))
    second_half = ratio(*weekly_pairs[4:].sum(axis=0))
    split = difference(first_half, second_half)
    return float(max(np.quantile(deltas, 0.99) * BOOTSTRAP_SCALE, abs(split or 0), floor))


def bootstrap_method(*, one_sided=False):
    return {
        "name": "baseline-only non-overlapping weekly block bootstrap",
        "statistic": "q99 of signed increases in ratios of sums" if one_sided else
                     "q99 of absolute differences between ratios of sums",
        "block_weeks": 1,
        "baseline_blocks_per_draw": 8,
        "current_blocks_per_draw": 4,
        "draws": BOOTSTRAP_SAMPLES,
        "seed": BOOTSTRAP_SEED,
        "baseline": BASELINE,
        "eligible_blocks": bootstrap_windows(),
        "calendar": "Monday through Sunday, with production exposures on working days",
        "resampling": "Weeks drawn independently with replacement for each simulated period",
        "q99_scale": BOOTSTRAP_SCALE,
        "threshold_rule": "Maximum of scaled q99, the absolute ratio change from baseline weeks 1–4 "
                          "to weeks 5–8, and the floor",
    }


@cache
def scan_anomalies():
    overview = plant_overview()
    records = {record["entity"]["id"]: record for record in overview["result"]["entities"]}
    runs = production()
    runs0 = in_window(runs, BASELINE)
    thresholds = {}
    candidates = []
    for id_, record in records.items():
        ref = record["entity"]
        scoped = select_entity(runs0, ref["type"], id_)
        blocks = [measures(in_window(scoped, block), CORE_KPIS) for block in bootstrap_windows()]
        thresholds[id_] = {}
        for kpi, metric in record["kpis"].items():
            baseline = metric["baseline"]
            floor = KPI_FLOORS[kpi] if kpi in KPI_FLOORS else THROUGHPUT_FLOOR * (baseline or 0)
            pairs = [(block[kpi]["numerator"], block[kpi]["denominator"]) for block in blocks]
            threshold = calibrated_threshold(pairs, floor)
            thresholds[id_][kpi] = threshold
            delta = metric["delta"]
            if delta is None or threshold is None:
                continue
            adverse_delta = delta if kpi == "scrap_rate" else -delta
            if adverse_delta <= threshold:
                continue
            severity = adverse_delta / threshold if threshold else None
            candidates.append({
                "candidate_id": f"{id_}:{kpi}",
                "entity": ref,
                "entity_type": ref["type"],
                "entity_id": id_,
                "kpi": kpi,
                "baseline": metric["baseline"],
                "current": metric["current"],
                "delta": delta,
                "threshold": threshold,
                "ratio": severity,
                "severity": severity,
            })
    mark_derivatives(candidates, records, {row["machine_id"]: row["line_id"] for row in runs})
    candidates.sort(key=lambda row: (bool(row.get("derivative_of")), *severity_order(row)))
    return output(
        {
            "candidates": candidates,
            "thresholds": thresholds,
            "method": {
                **bootstrap_method(), "calibration_scope": "Each entity and KPI",
                "floors": KPI_FLOORS,
                "throughput_floor_fraction_of_baseline": THROUGHPUT_FLOOR,
                "rollup_check": "Remove one flagged child machine from both periods and check whether "
                                "the adverse change still exceeds the rollup threshold",
            },
        },
        overview["rows"], RUN_FILES, {"windows": PERIODS}, overview["entities"],
    )


def severity_order(row):
    return row["severity"] is None, -(row["severity"] or 0), row["candidate_id"]


def mark_derivatives(candidates, records, machine_lines):
    flags = {(row["entity_id"], row["kpi"]): row for row in candidates}
    machine_flags = sorted(
        (row for row in candidates if row["entity_type"] == "machine"), key=severity_order,
    )
    for row in candidates:
        id_, kpi, kind = row["entity_id"], row["kpi"], row["entity_type"]
        if kpi in ("oee", "good_per_planned_hour"):
            factors = [flags[id_, factor] for factor in FACTORS if (id_, factor) in flags]
            if factors:
                row["derivative_of"] = min(factors, key=severity_order)["candidate_id"]
                continue
        if kind == "machine" or (
            kind == "line" and kpi == "units_per_run_hour" and (id_, "performance") not in flags
        ):
            continue

        rollup = records[id_]["kpis"][kpi]["components"]
        for child in machine_flags:
            machine, child_kpi = child["entity_id"], child["kpi"]
            if kind == "line" and machine_lines[machine] != id_:
                continue
            if KPI_FAMILIES.get(kpi, kpi) != KPI_FAMILIES.get(child_kpi, child_kpi):
                continue
            components = records[machine]["kpis"][kpi]["components"]
            remaining = [ratio(
                rollup[period]["numerator"] - components[period]["numerator"],
                rollup[period]["denominator"] - components[period]["denominator"],
            ) for period in PERIODS]
            delta = difference(*remaining)
            adverse = delta if kpi == "scrap_rate" or delta is None else -delta
            if (adverse is not None and adverse <= row["threshold"]) or remaining == [None, None]:
                row["derivative_of"] = child["candidate_id"]
                break


def compare_kpi(entity_type, entity_id, kpi, window_a=None, window_b=None):
    runs = select_entity(production(), entity_type, entity_id)
    a, b = parse_window(window_a, BASELINE), parse_window(window_b, CURRENT)
    rows0, rows1 = in_window(runs, a), in_window(runs, b)
    result = comparison(rows0, rows1, [kpi])[kpi]
    return output(
        {"kpi": kpi, **result}, len(rows0) + len(rows1), RUN_FILES,
        {"windows": {"baseline": a, "current": b}, "kpi": kpi},
        [entity(entity_type, entity_id)],
    )


def kitagawa_decompose(line_id, kpi, dim="sku"):
    if kpi not in ("units_per_run_hour", "scrap_rate") or dim != "sku":
        raise ValueError("Kitagawa supports units_per_run_hour or scrap_rate by sku")
    runs = select_entity(production(), "line", line_id)
    rows0, rows1 = [in_window(runs, window) for window in PERIODS.values()]
    periods = []
    for rows in (rows0, rows1):
        segments = {}
        for sku, group in group_rows(rows, "sku_id").items():
            metric = measure(aggregate(group), kpi)
            segments[sku] = (metric["denominator"], metric["numerator"])
        periods.append(segments)
    result = {
        "kpi": kpi, "dim": dim, **kitagawa(*periods),
        "interpretation": "Arithmetic attribution to SKU rates and mix. Operational causes require separate evidence.",
    }
    if kpi == "scrap_rate":
        totals = [aggregate(rows) for rows in (rows1, rows0)]
        result["z"] = two_proportion_z(*(
            part[key] for part in totals for key in ("scrap_units", "produced_units")
        ))
    refs = [entity("line", line_id)] + [entity("sku", sku) for sku in result["segments"]]
    return output(result, len(rows0) + len(rows1), RUN_FILES, {"windows": PERIODS}, refs)


def lmdi_oee(entity_type, entity_id):
    if entity_type not in ("line", "machine"):
        raise ValueError("LMDI supports line or machine")
    runs = select_entity(production(), entity_type, entity_id)
    rows0, rows1 = [in_window(runs, window) for window in PERIODS.values()]
    result = lmdi(aggregate(rows0), aggregate(rows1))
    result["interpretation"] = "Arithmetic attribution to OEE factors. Operational causes require separate evidence."
    return output(result, len(rows0) + len(rows1), RUN_FILES,
                  {"windows": PERIODS}, [entity(entity_type, entity_id)])


def downtime_counts(events, planned_hours):
    minutes = sum(row["duration_min"] for row in events)
    return {
        "minutes": minutes,
        "events": len(events),
        "incidents": len({row["incident_id"] for row in events}),
        "minutes_per_planned_hour": ratio(minutes, planned_hours),
    }


def downtime_breakdown(machine_id, window=None):
    selected = parse_window(window, CURRENT)
    runs = select_entity(production(), "machine", machine_id)
    events = select_entity(downtime(), "machine", machine_id)
    periods = {"baseline": BASELINE, "current": selected}
    run_periods = {label: in_window(runs, dates) for label, dates in periods.items()}
    event_periods = {label: in_window(events, dates) for label, dates in periods.items()}
    hours_by_day = {
        label: {day: sum(row["planned_busy_min"] for row in group) / 60
                for day, group in group_rows(rows, "date").items()}
        for label, rows in run_periods.items()
    }
    planned_hours = {label: sum(days.values()) for label, days in hours_by_day.items()}

    def breakdown(column):
        grouped = {label: group_rows(rows, column) for label, rows in event_periods.items()}
        result = {}
        for key in sorted(grouped["baseline"].keys() | grouped["current"].keys()):
            row = {label: downtime_counts(groups.get(key, []), planned_hours[label])
                   for label, groups in grouped.items()}
            if column == "reason_code":
                examples = grouped["baseline"].get(key) or grouped["current"][key]
                row["reason_group"] = examples[0]["reason_group"]
            row["delta_minutes_per_planned_hour"] = difference(
                row["baseline"]["minutes_per_planned_hour"], row["current"]["minutes_per_planned_hour"]
            )
            row["first_date_of_increase"] = None
            if (row["delta_minutes_per_planned_hour"] or 0) > 0:
                daily_rates = {
                    label: {
                        day: sum(event["duration_min"] for event in day_events) / hours_by_day[label][day]
                        for day, day_events in group_rows(groups.get(key, []), "date").items()
                    }
                    for label, groups in grouped.items()
                }
                baseline_max = max(daily_rates["baseline"].values(), default=0)
                row["first_date_of_increase"] = next(
                    (day for day, rate in daily_rates["current"].items() if rate > baseline_max), None
                )
            result[key] = row
        return result

    by_code = breakdown("reason_code")
    top_changes = sorted(
        ({"reason_code": code, "current_minutes": row["current"]["minutes"], **row}
         for code, row in by_code.items()
         if row["delta_minutes_per_planned_hour"] not in (None, 0)),
        key=lambda row: (-abs(row["delta_minutes_per_planned_hour"]), row["reason_code"]),
    )
    top_adverse = next((row for row in top_changes if row["delta_minutes_per_planned_hour"] > 0), None)
    result = {
        "by_reason_code": by_code,
        "by_reason_group": breakdown("reason_group"),
        "planned_hours": planned_hours,
        "top_changes": top_changes,
        "first_date_of_increase": top_adverse["first_date_of_increase"] if top_adverse else None,
        "onset_method": "First selected-window shift date above the baseline daily maximum "
                        "for the reason with the largest increase in minutes per planned hour",
    }
    return output(result, sum(map(len, (*run_periods.values(), *event_periods.values()))),
                  DOWNTIME_FILES, {"windows": periods}, [entity("machine", machine_id)])


def daily_series(entity_type, entity_id, kpi, reason_code=None):
    selected = select_entity(production(), entity_type, entity_id)
    bounds = (BASELINE[0], CURRENT[1])
    rows = in_window(selected, bounds)
    groups = group_rows(rows, "date")
    events = []
    is_downtime = kpi in DOWNTIME_METRICS or kpi in ("downtime", "minutes_per_planned_hour")
    if is_downtime:
        events = in_window(select_entity(downtime(), entity_type, entity_id), bounds)
        if reason_code is not None:
            events = [row for row in events if row["reason_code"] == reason_code]
        event_groups = group_rows(events, "date")
        field = {
            "downtime_incidents": "incidents",
            "downtime_minutes_per_planned_hour": "minutes_per_planned_hour",
            "minutes_per_planned_hour": "minutes_per_planned_hour",
        }.get(kpi, "minutes")
        points = []
        for day, runs in groups.items():
            hours = sum(row["planned_busy_min"] for row in runs) / 60
            counts = downtime_counts(event_groups.get(day, []), hours)
            points.append({"date": day, "value": counts[field], **counts, "planned_hours": hours})
    else:
        if reason_code is not None:
            raise ValueError("reason_code requires a downtime KPI")
        if kpi not in KPI_PARTS:
            raise ValueError(f"Unknown KPI: {kpi}")
        points = [{"date": day, **measure(aggregate(group), kpi)} for day, group in groups.items()]
    return output(
        {"kpi": kpi, "reason_code": reason_code, "points": points},
        len(rows) + len(events), DOWNTIME_FILES if is_downtime else RUN_FILES,
        {"window": bounds, "reason_code": reason_code}, [entity(entity_type, entity_id)],
    )


def scrap_crosstab(machine_id, dims, window=None):
    if not isinstance(dims, list) or not dims or not all(dim in DIMENSIONS for dim in dims):
        raise ValueError(f"dims must contain one or more of {', '.join(DIMENSIONS)}")
    if len(set(dims)) != len(dims):
        raise ValueError("dims cannot repeat")
    selected = parse_window(window, CURRENT)
    rows = in_window(select_entity(production(), "machine", machine_id), selected)
    total_produced = sum(row["produced_units"] for row in rows)
    total_scrap = sum(row["scrap_units"] for row in rows)
    ordered_dims = [dim for dim in DIMENSIONS if dim in dims]
    tables = {}
    for size in (1, 2):
        for axes in combinations(ordered_dims, size):
            table = {}
            for key, group in group_rows(rows, *axes).items():
                produced = sum(row["produced_units"] for row in group)
                scrap = sum(row["scrap_units"] for row in group)
                table[key] = {
                    **dict(zip(axes, key.split("|"))),
                    "runs": len(group),
                    "produced": produced,
                    "scrap": scrap,
                    "rate": ratio(scrap, produced),
                    "z_vs_rest": two_proportion_z(
                        scrap, produced, total_scrap - scrap, total_produced - produced
                    ),
                }
            tables["|".join(axes)] = table
    result = {
        "tables": tables,
        "rows": list(tables["|".join(dim for dim in ordered_dims if dim in dims[:2])].values()),
        "total": {"runs": len(rows), "produced": total_produced,
                  "scrap": total_scrap, "rate": ratio(total_scrap, total_produced)},
        "interpretation": "Exploratory subgroup comparisons. The two-proportion z assumes independent units "
                          "and can overstate evidence when units cluster within runs.",
    }
    return output(result, len(rows), ("production_runs.csv",),
                  {"window": selected, "dims": ordered_dims}, [entity("machine", machine_id)])


def material_trace(material_lot_id=None, material_code=None):
    if not material_lot_id and not material_code:
        raise ValueError("Specify material_lot_id or material_code")
    receipts = [
        row for row in read_rows("material_receipts")
        if (material_lot_id is None or row["material_lot_id"] == material_lot_id)
        and (material_code is None or row["material_code"] == material_code)
    ]
    receipts = [{
        **row,
        "qty_received": float(row["qty_received"]),
        "days_vs_promised": (
            date.fromisoformat(row["received_date"]) - date.fromisoformat(row["promised_date"])
        ).days,
    } for row in receipts]
    lot_ids = {row["material_lot_id"] for row in receipts}
    usage = [row for row in production() if row["material_lot_id"] in lot_ids]
    by_machine_shift = []
    for group in group_rows(usage, "material_lot_id", "machine_id", "shift").values():
        totals = aggregate(group)
        by_machine_shift.append({
            **{key: group[0][key] for key in ("material_lot_id", "machine_id", "shift")},
            "runs": len(group),
            "produced_units": totals["produced_units"],
            "good_units": totals["good_units"],
            "scrap_units": totals["scrap_units"],
            "first_date": min(row["date"] for row in group),
            "last_date": max(row["date"] for row in group),
        })
    result = {"receipts": receipts, "usage_by_machine_shift": by_machine_shift}
    refs = [entity("machine", machine) for machine in sorted({row["machine_id"] for row in usage})]
    return output(result, len(receipts) + len(usage), ("material_receipts.csv", "production_runs.csv"),
                  {"material_lot_id": material_lot_id, "material_code": material_code}, refs)


@cache
def log_rows(source):
    if source == "logbook":
        return read_rows("shift_logbook")
    if source == "downtime_notes":
        return tuple(row for row in downtime() if row["note"])
    lines = {row["machine_id"]: row["line_id"] for row in read_rows("machines")}
    orders = []
    for row in read_rows("maintenance_work_orders"):
        created = datetime.fromisoformat(row["created_ts"])
        shift_date = created.date() - timedelta(days=created.hour < 6)
        orders.append({**row, "line_id": lines[row["machine_id"]], "date": shift_date.isoformat()})
    return tuple(orders)


def logs_search(date_from, date_to, machine_id=None, line_id=None, sources=None):
    bounds = date_range(date_from, date_to)
    if sources is None:
        sources = list(LOG_FILES)
    if not isinstance(sources, list) or not sources or not all(source in LOG_FILES for source in sources):
        raise ValueError("sources must contain logbook, work_orders, or downtime_notes")
    sources = list(dict.fromkeys(sources))
    machine_line = None
    if machine_id is not None and "logbook" in sources:
        machine = select_entity(read_rows("machines"), "machine", machine_id)
        machine_line = machine[0]["line_id"]
    result = {}
    for source in sources:
        rows = in_window(log_rows(source), bounds)
        if machine_id is not None:
            machine_rows = select_entity(rows, "machine", machine_id)
            if source == "logbook":
                machine_rows.extend(row for row in rows if row["machine_id"] is None and row["line_id"] == machine_line)
            rows = machine_rows
        if line_id is not None:
            rows = select_entity(rows, "line", line_id)
        result[source] = sorted(rows, key=lambda row: row["date"])

    files = [LOG_FILES[source] for source in sources]
    if "work_orders" in sources or machine_line is not None:
        files.append("machines.csv")
    if "downtime_notes" in sources:
        files.append("production_runs.csv")
    refs = [entity(kind, id_) for kind, id_ in (("machine", machine_id), ("line", line_id)) if id_]
    return output(result, sum(map(len, result.values())), files,
                  {"window": bounds, "machine_id": machine_id, "line_id": line_id}, refs)


def correlate_check(machine_id, kpi):
    if kpi not in KPI_PARTS:
        raise ValueError(f"Unknown KPI: {kpi}")
    all_runs = select_entity(production(), "machine", machine_id)
    all_events = select_entity(downtime(), "machine", machine_id)
    orders = [row for row in select_entity(log_rows("work_orders"), "machine", machine_id)
              if row["wo_type"] == "CM"]
    rejects = [
        {**row, "date": runs_by_id()[row["run_id"]]["date"],
         "reject_units": int(row["reject_units"])}
        for row in read_rows("quality_rejects") if runs_by_id()[row["run_id"]]["machine_id"] == machine_id
    ]
    sources = {
        "downtime_reason": (all_events, "reason_code", "duration_min", "planned_hours"),
        "reject_defect": (rejects, "defect_code", "reject_units", "produced_units"),
        "work_order": (orders, "wo_type", None, "workdays"),
    }
    bounds = (BASELINE[0], CURRENT[1])
    windows = [*PERIODS.values(), *bootstrap_windows()]
    minimum_count = 3
    denominators = []
    totals = []
    for window in windows:
        rows = in_window(all_runs, window)
        sums = aggregate(rows)
        totals.append(sums)
        denominators.append({
            "workdays": len({row["date"] for row in rows}),
            "planned_hours": sums["planned_busy_min"] / 60,
            "run_hours": sums["run_min"] / 60,
            "produced_units": sums["produced_units"],
        })

    def check_series(kind, key, counts, denominator, observation_counts=None):
        if observation_counts is None:
            observation_counts = counts[:2]
        pairs = [(count, base[denominator]) for count, base in zip(counts, denominators)]
        before, after = [ratio(*pair) for pair in pairs[:2]]
        delta = difference(before, after)
        threshold = calibrated_threshold(pairs[2:], one_sided=True)
        changed = (delta is not None and threshold is not None and delta > threshold
                   and observation_counts[1] >= minimum_count)
        return {
            "type": kind, "key": key, "per": denominator,
            "baseline": before, "current": after, "delta": delta, "threshold": threshold,
            "changed": changed, "counts": dict(zip(PERIODS, counts[:2])),
            "observation_counts": dict(zip(PERIODS, observation_counts)),
            "denominators": {label: base[denominator] for label, base in zip(PERIODS, denominators)},
        }

    checks = [
        check_series("short_stops", "short_stop_count",
                     [sums["short_stop_count"] for sums in totals], "run_hours")
    ]
    for kind, (rows, column, count_column, denominator) in sources.items():
        for key, group in group_rows(in_window(rows, bounds), column).items():
            matches = [in_window(group, window) for window in windows]
            counts = [sum(row[count_column] for row in rows) if count_column else len(rows)
                      for rows in matches]
            incidents = None
            if kind == "downtime_reason":
                incidents = [len({row["incident_id"] for row in rows}) for rows in matches[:2]]
            checks.append(check_series(kind, key, counts, denominator, incidents))
    changed = [row for row in checks if row["changed"]]
    result = {
        "kpi": kpi,
        "kpi_comparison": comparison(
            in_window(all_runs, BASELINE), in_window(all_runs, CURRENT), [kpi]
        )[kpi],
        "checks": checks,
        "changed": changed,
        "no_structured_correlate_changed": not changed,
        "checks_not_covered": ["log text", "mix", "lot", "operator"],
        "conclusion": "Structured correlates increased" if changed else
                      "No checked structured correlate crossed its adverse threshold",
        "method": {**bootstrap_method(one_sided=True), "minimum_current_count": minimum_count,
                   "count_units": {"downtime_reason": "distinct incidents", "short_stops": "stops",
                                   "reject_defect": "rejected units", "work_order": "corrective orders"}},
        "interpretation": "The checks describe increases in structured signals. Consider the uncovered "
                          "checks before drawing a conclusion about cause.",
    }
    files = (*RUN_FILES, "downtime_events.csv", "quality_rejects.csv",
             "maintenance_work_orders.csv", "machines.csv")
    row_count = sum(len(in_window(rows, bounds)) for rows in (all_runs, all_events, rejects, orders))
    return output(result, row_count, files, {"windows": PERIODS, "kpi": kpi},
                  [entity("machine", machine_id)])


def whatif(scenario, line_id=None, weight=None, machine_id=None, lot=None):
    if scenario == "restore_mix":
        if line_id is None or weight is None or not 0 <= weight <= 1:
            raise ValueError("restore_mix requires line_id and a weight between 0 and 1")
        kind, id_, kpi = "line", line_id, "units_per_run_hour"
    elif scenario in ("restore_availability", "remove_lot"):
        if machine_id is None or (scenario == "remove_lot" and not lot):
            raise ValueError("A machine_id is required, and remove_lot also requires lot")
        kind, id_ = "machine", machine_id
        kpi = "oee" if scenario == "restore_availability" else "scrap_rate"
    else:
        raise ValueError(f"Unknown scenario: {scenario}")

    runs = select_entity(production(), kind, id_)
    rows0, rows1 = [in_window(runs, window) for window in PERIODS.values()]
    sums0, sums1 = aggregate(rows0), aggregate(rows1)
    current = measure(sums1, kpi)["value"]
    if scenario == "restore_mix":
        minutes0 = {sku: sum(row["run_min"] for row in group)
                    for sku, group in group_rows(rows0, "sku_id").items()}
        segments1 = {sku: aggregate(group) for sku, group in group_rows(rows1, "sku_id").items()}
        segments = {}
        for sku in sorted(minutes0.keys() | segments1.keys()):
            share0 = ratio(minutes0.get(sku, 0), sums0["run_min"])
            share1 = ratio(segments1.get(sku, {}).get("run_min", 0), sums1["run_min"])
            target_share = share1 if weight == 0 else (
                (1 - weight) * share1 + weight * share0
                if share0 is not None and share1 is not None else None
            )
            observed = measure(segments1[sku], kpi)["value"] if sku in segments1 else None
            segments[sku] = {
                "baseline_share": share0, "current_share": share1,
                "target_share": target_share, "current_rate": observed,
            }
        details = {
            "weight": weight, "segments": segments,
            "projected_shares": {sku: row["target_share"] for sku, row in segments.items()},
            "assumption": "Blend current and baseline run-hour shares at observed current SKU rates",
        }
        projected = None
        if current is None or (weight and not sums0["run_min"]):
            details["abstention"] = "A required period has no observed run hours"
        elif weight == 0:
            projected = current
        elif any(row["target_share"] and row["current_rate"] is None for row in segments.values()):
            details["abstention"] = "A SKU in the projected mix has no observed current rate"
        else:
            projected = sum(row["target_share"] * (row["current_rate"] or 0) for row in segments.values())
    elif scenario == "restore_availability":
        availability = measure(sums0, "availability")["value"]
        performance = measure(sums1, "performance")["value"]
        quality = measure(sums1, "quality_std")["value"]
        factors = (availability, performance, quality)
        projected = prod(factors) if current is not None and None not in factors else None
        details = {
            "restored_availability": availability, "current_performance": performance,
            "current_quality_std": quality,
            "assumption": "Set availability to baseline and hold current performance and quality constant",
        }
        if projected is None:
            details["abstention"] = "A required period has an undefined OEE factor or OEE"
    else:
        lot_rows = [row for row in rows1 if row["material_lot_id"] == lot]
        if not lot_rows:
            raise ValueError(f"Lot {lot} did not occur on {machine_id} in the current window")
        others = [row for row in rows1 if row["material_lot_id"] != lot]
        peer_groups = group_rows(others, "sku_id")
        replacements = {}
        for sku, group in group_rows(lot_rows, "sku_id").items():
            quantity = sum(row["produced_units"] for row in group)
            peers = measure(aggregate(peer_groups.get(sku, [])), kpi)
            peer_rate = peers["value"]
            replacements[sku] = {
                "replaced_units": quantity,
                "peer_scrap": peers,
                "projected_scrap_units": None if quantity and peer_rate is None else quantity * (peer_rate or 0),
            }
        remaining = measure(aggregate(others), kpi)
        details = {
            "lot": lot, "excluded": measure(aggregate(lot_rows), kpi),
            "remaining": remaining, "replacements_by_sku": replacements,
            "assumption": "Replace excluded units at the current scrap rate of other lots of the same SKU "
                          "and preserve the observed volume per SKU",
        }
        replacement_scrap = [row["projected_scrap_units"] for row in replacements.values()]
        projected = None
        if current is None:
            details["abstention"] = "The current window has no produced units"
        elif None in replacement_scrap:
            details["abstention"] = "An affected SKU has no produced units from other lots in the current window"
        else:
            projected = ratio(remaining["numerator"] + sum(replacement_scrap), sums1["produced_units"])

    result = {
        "scenario": scenario, "kpi": kpi, "current": current,
        "projected": projected, "delta": difference(current, projected), **details,
        "interpretation": "A projection under the stated assumptions. The effect of an intervention remains untested.",
    }
    windows = {"current": CURRENT} if scenario == "remove_lot" else PERIODS
    rows = len(rows1) if scenario == "remove_lot" else len(rows0) + len(rows1)
    return output(result, rows, RUN_FILES, {"windows": windows}, [entity(kind, id_)])


def spec(name, description, properties=None, required=()):
    return {
        "type": "function",
        "function": {
            "name": name, "description": description,
            "parameters": {
                "type": "object", "properties": properties or {},
                "required": list(required), "additionalProperties": False,
            },
        },
    }


def choices(*values):
    return {"type": "string", "enum": list(values)}


STRING = {"type": "string"}
DATE = {"type": "string", "format": "date"}
ENTITY_TYPE = choices("plant", "line", "machine", "sku")
KPI = choices(*KPI_PARTS)
WINDOW = {"anyOf": [
    choices("baseline", "current"),
    {
        "type": "object", "properties": {"date_from": DATE, "date_to": DATE},
        "required": ["date_from", "date_to"], "additionalProperties": False,
    },
]}
TOOL_SPECS = [
    spec("plant_overview", "Compare baseline and current KPIs for the plant, lines and machines."),
    spec("scan_anomalies", "Rank adverse KPI changes above historical bootstrap thresholds."),
    spec("compare_kpi", "Compare ratios of sums across two windows for one entity.", {
        "entity_type": ENTITY_TYPE, "entity_id": STRING, "kpi": KPI,
        "window_a": WINDOW, "window_b": WINDOW,
    }, ("entity_type", "entity_id", "kpi")),
    spec("kitagawa_decompose", "Decompose a line KPI change into SKU-level rate and mix effects.", {
        "line_id": STRING, "kpi": choices("units_per_run_hour", "scrap_rate"),
        "dim": {**choices("sku"), "default": "sku"},
    }, ("line_id", "kpi")),
    spec("lmdi_oee", "Attribute an OEE change to availability, performance, and standard quality.", {
        "entity_type": choices("line", "machine"), "entity_id": STRING,
    }, ("entity_type", "entity_id")),
    spec("downtime_breakdown", "Compare downtime minutes and incidents by reason and find increases.", {
        "machine_id": STRING, "window": WINDOW,
    }, ("machine_id",)),
    spec("daily_series", "Get KPI values for each production day, optionally for one downtime reason.", {
        "entity_type": ENTITY_TYPE, "entity_id": STRING,
        "kpi": choices(*KPI_PARTS, *DOWNTIME_METRICS, "downtime", "minutes_per_planned_hour"),
        "reason_code": STRING,
    }, ("entity_type", "entity_id", "kpi")),
    spec("scrap_crosstab", "Compare scrap by each requested dimension and each pair of dimensions.", {
        "machine_id": STRING,
        "dims": {"type": "array", "items": choices(*DIMENSIONS), "minItems": 1, "uniqueItems": True},
        "window": WINDOW,
    }, ("machine_id", "dims")),
    spec("material_trace", "Trace receipts and machine/shift usage by material lot or code.", {
        "material_lot_id": STRING, "material_code": STRING,
    }),
    spec("logs_search", "Retrieve raw shift notes, work orders, and downtime notes for a date range.", {
        "machine_id": STRING, "line_id": STRING, "date_from": DATE, "date_to": DATE,
        "sources": {"type": "array", "items": choices(*LOG_FILES), "minItems": 1, "uniqueItems": True},
    }, ("date_from", "date_to")),
    spec("correlate_check", "Check for adverse increases in structured correlates and show gaps in coverage.", {
        "machine_id": STRING, "kpi": KPI,
    }, ("machine_id", "kpi")),
    spec("whatif", "Project a KPI with restored SKU mix or availability, or replace a lot with same-SKU peers.", {
        "scenario": choices("restore_mix", "restore_availability", "remove_lot"),
        "line_id": STRING, "weight": {"type": "number", "minimum": 0, "maximum": 1},
        "machine_id": STRING, "lot": STRING,
    }, ("scenario",)),
]
TOOLS = {function.__name__: function for function in (
    plant_overview, scan_anomalies, compare_kpi, kitagawa_decompose, lmdi_oee, downtime_breakdown,
    daily_series, scrap_crosstab, material_trace, logs_search, correlate_check, whatif,
)}


def run_tool(name: str, args: dict) -> dict:
    if name not in TOOLS:
        raise ValueError(f"Unknown tool: {name}")
    if not isinstance(args, dict):
        raise ValueError("Tool arguments must be an object")
    return register(name, args, **TOOLS[name](**args))
