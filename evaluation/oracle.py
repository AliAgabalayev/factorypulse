"""Independent oracle for the Kaspia synthetic dataset (FactoryPulse).

Independent CSV-only implementation of the fixture evaluation.
Python standard library only. Reads the visible CSVs and nothing else; it never reads the
generator or its design targets. Every ratio is computed as a ratio of sums with exact
fractions; LMDI-I and z statistics need logarithms and square roots, so they are floats.

Usage:
    python evaluation/oracle.py [--data DIR] [--out FILE]
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
from datetime import date, datetime, timedelta
from fractions import Fraction

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DEFAULT_DATA = os.path.join(ROOT, "data", "synthetic", "kaspia_v1")
DEFAULT_OUT = os.path.join(HERE, "kaspia_v1", "oracle_metrics.json")

# --- Windows (spec §2 calendar, A1, A4; post-onset dates from A5 and A8) -----------------------
WINDOWS = {
    "baseline": ("2026-09-07", "2026-11-01"),
    "current": ("2026-11-02", "2026-11-29"),
    "baseline_h1": ("2026-09-07", "2026-10-04"),
    "baseline_h2": ("2026-10-05", "2026-11-01"),
    "current_pre_f5": ("2026-11-02", "2026-11-10"),
    "post_f5": ("2026-11-11", "2026-11-29"),
    "current_pre_f2": ("2026-11-02", "2026-11-11"),
    "post_f2": ("2026-11-12", "2026-11-29"),
    "post_f4": ("2026-11-17", "2026-11-29"),
}
COMPARISONS = {
    "baseline_vs_current": ("baseline", "current"),
    "h1_vs_h2": ("baseline_h1", "baseline_h2"),
    "baseline_vs_post_f2": ("baseline", "post_f2"),
    "baseline_vs_post_f5": ("baseline", "post_f5"),
}
SHIFTS = ("S1", "S2", "S3")
SHIFT_START_HOUR = {"S1": 6, "S2": 14, "S3": 22}
SHIFT_MIN = 450  # 8 h less 30-min paid break

# Spec-named identifiers (spec §1, §2). Identities of lots and the tender are derived from data.
L1 = "L1"
M101, M102, M201, M202, M301, M302 = "M101", "M102", "M201", "M202", "M301", "M302"
DT_COOL, MAT_WAIT, HYDRO_LEAK = "DT-COOL", "MAT-WAIT", "HYDRO_LEAK"
OP_207 = "OP-207"
BREAKDOWN_MIN = 30  # A12: a breakdown is an unplanned stop longer than 30 min
CHANGEOVER_GROUP = "changeover"


# --- Number formatting -----------------------------------------------------------------------
def dec(x, places: int = 10) -> str | None:
    """Exact decimal string of a Fraction (round half away from zero), or a float string."""
    if x is None:
        return None
    if isinstance(x, float):
        if math.isnan(x) or math.isinf(x):
            return None
        return f"{x:.{places}f}"
    x = Fraction(x)
    sign = "-" if x < 0 else ""
    x = abs(x)
    scaled = x * 10**places
    q, r = divmod(scaled.numerator, scaled.denominator)
    if 2 * r >= scaled.denominator:
        q += 1
    s = str(q).rjust(places + 1, "0")
    out = s[:-places] + "." + s[-places:] if places else s
    if sign and q == 0:
        sign = ""
    return sign + out


def num(x, exact: bool = True) -> dict | None:
    """Serialise a value as {'value': decimal string, 'exact': 'p/q'} (exact only for Fractions)."""
    if x is None:
        return None
    if isinstance(x, float):
        return {"value": dec(x)}
    x = Fraction(x)
    d = {"value": dec(x)}
    if exact:
        d["exact"] = f"{x.numerator}/{x.denominator}"
    return d


def frac(s: str) -> Fraction:
    return Fraction(s.strip())


def ratio(n, d):
    if d == 0:
        return None
    return Fraction(n) / Fraction(d)


# --- Loading ---------------------------------------------------------------------------------
FILES = [
    "machines", "products", "routings", "operators", "calendar", "production_runs",
    "downtime_events", "planned_stops", "quality_rejects", "maintenance_work_orders",
    "production_orders", "material_receipts", "shift_logbook",
]


def read_csv(path: str) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as f:
        return [dict(r) for r in csv.DictReader(f)]


def load(folder: str) -> dict:
    data = {}
    for name in FILES:
        p = os.path.join(folder, name + ".csv")
        data[name] = read_csv(p) if os.path.exists(p) else []
    return data


class DS:
    """Typed, indexed view of a dataset."""

    def __init__(self, raw: dict):
        self.raw = raw
        self.machines = {r["machine_id"]: r for r in raw["machines"]}
        self.products = {r["sku_id"]: r for r in raw["products"]}
        self.ideal = {(r["machine_id"], r["sku_id"]): frac(r["ideal_cycle_min"]) for r in raw["routings"]}
        self.calendar = {r["date"]: r for r in raw["calendar"]}
        self.receipts = {r["material_lot_id"]: r for r in raw["material_receipts"]}
        self.orders = {r["order_id"]: r for r in raw["production_orders"]}
        self.wos = {r["work_order_id"]: r for r in raw["maintenance_work_orders"]}
        self.runs = []
        for r in raw["production_runs"]:
            run = dict(r)
            for k in ("planned_busy_min", "run_min"):
                run[k] = frac(r[k])
            for k in ("produced_units", "good_units", "scrap_units", "short_stop_count"):
                run[k] = int(r[k])
            run["ideal"] = self.ideal.get((r["machine_id"], r["sku_id"]))
            self.runs.append(run)
        self.run_by_id = {r["run_id"]: r for r in self.runs}
        self.events = []
        for e in raw["downtime_events"]:
            ev = dict(e)
            ev["duration_min"] = frac(e["duration_min"])
            run = self.run_by_id.get(e["run_id"])
            ev["date"] = run["date"] if run else None
            ev["shift"] = run["shift"] if run else None
            self.events.append(ev)
        self.rejects = []
        for q in raw["quality_rejects"]:
            rq = dict(q)
            rq["reject_units"] = int(q["reject_units"])
            self.rejects.append(rq)
        self.stops = []
        for s in raw["planned_stops"]:
            st = dict(s)
            st["duration_min"] = frac(s["duration_min"])
            self.stops.append(st)

    def in_window(self, d: str | None, window: str) -> bool:
        if d is None:
            return False
        a, b = WINDOWS[window]
        return a <= d <= b

    def workdays(self, window: str) -> list[str]:
        return sorted(d for d, r in self.calendar.items() if r["day_type"] == "workday" and self.in_window(d, window))


# --- Aggregation and KPIs (spec §4) ------------------------------------------------------------
SUM_KEYS = ("planned_busy_min", "run_min", "produced_units", "good_units", "scrap_units", "short_stop_count")


def aggregate(runs) -> dict:
    s = {k: 0 for k in SUM_KEYS}
    s["ideal_x_produced"] = Fraction(0)
    s["ideal_x_good"] = Fraction(0)
    s["n_runs"] = 0
    for r in runs:
        for k in SUM_KEYS:
            s[k] += r[k]
        if r["ideal"] is not None:
            s["ideal_x_produced"] += r["ideal"] * r["produced_units"]
            s["ideal_x_good"] += r["ideal"] * r["good_units"]
        s["n_runs"] += 1
    return s


def kpis(s: dict) -> dict:
    """KPI fractions from sums. OEE = A x P x Q_std = sum(ideal x good) / sum(planned)."""
    return {
        "availability": ratio(s["run_min"], s["planned_busy_min"]),
        "performance": ratio(s["ideal_x_produced"], s["run_min"]),
        "quality_std": ratio(s["ideal_x_good"], s["ideal_x_produced"]),
        "oee": ratio(s["ideal_x_good"], s["planned_busy_min"]),
        "scrap_rate": ratio(s["scrap_units"], s["produced_units"]),
        "units_per_run_hour": ratio(s["produced_units"] * 60, s["run_min"]),
        "good_per_planned_hour": ratio(s["good_units"] * 60, s["planned_busy_min"]),
        "short_stops_per_run_hour": ratio(s["short_stop_count"] * 60, s["run_min"]),
    }


def serial_group(s: dict) -> dict:
    out = {"sums": {k: (int(v) if isinstance(v, int) else num(v)) for k, v in s.items()}}
    for k in ("planned_busy_min", "run_min"):
        v = Fraction(s[k])
        out["sums"][k] = int(v) if v.denominator == 1 else num(v)
    out["kpis"] = {k: num(v) for k, v in kpis(s).items()}
    return out


LEVELS = {
    "plant": lambda r: "PLANT",
    "line": lambda r: r["line_id"],
    "machine": lambda r: r["machine_id"],
    "sku": lambda r: r["sku_id"],
    "machine_sku": lambda r: f"{r['machine_id']}|{r['sku_id']}",
    "machine_shift": lambda r: f"{r['machine_id']}|{r['shift']}",
    "line_shift": lambda r: f"{r['line_id']}|{r['shift']}",
    "machine_sku_shift": lambda r: f"{r['machine_id']}|{r['sku_id']}|{r['shift']}",
}


def group_runs(runs, keyf) -> dict:
    g: dict = {}
    for r in runs:
        g.setdefault(keyf(r), []).append(r)
    return g


def window_runs(ds: DS, window: str, pred=None) -> list:
    return [r for r in ds.runs if ds.in_window(r["date"], window) and (pred is None or pred(r))]


def kpi_tables(ds: DS) -> dict:
    out = {}
    for w in WINDOWS:
        wr = window_runs(ds, w)
        out[w] = {}
        for lvl, kf in LEVELS.items():
            out[w][lvl] = {k: serial_group(aggregate(v)) for k, v in sorted(group_runs(wr, kf).items())}
    return out


# --- Statistics -----------------------------------------------------------------------------
def two_prop_z(x1: int, n1: int, x2: int, n2: int):
    """Pooled two-proportion z for p1 - p2 (group 1 minus group 2)."""
    if n1 == 0 or n2 == 0:
        return None
    p = (x1 + x2) / (n1 + n2)
    if p in (0, 1):
        return 0.0
    se = math.sqrt(p * (1 - p) * (1 / n1 + 1 / n2))
    return (x1 / n1 - x2 / n2) / se


def two_prop(x1, n1, x2, n2) -> dict:
    z = two_prop_z(x1, n1, x2, n2)
    p1, p2 = ratio(x1, n1), ratio(x2, n2)
    return {
        "group1": {"x": x1, "n": n1, "rate": num(p1)},
        "group2": {"x": x2, "n": n2, "rate": num(p2)},
        "diff": num(p1 - p2) if p1 is not None and p2 is not None else None,
        "z": dec(z, 6) if z is not None else None,
        "p_two_sided": dec(math.erfc(abs(z) / math.sqrt(2)), 8) if z is not None else None,
    }


# --- Kitagawa decomposition (playbook M3; A11 centred mix terms) --------------------------------
def kitagawa(seg0: dict, seg1: dict) -> dict:
    """Symmetric two-factor Kitagawa decomposition of R = sum(num) / sum(amount).

    seg0, seg1: {segment: (amount, numerator)}. Weight w_i = amount_i / sum(amount); rate
    r_i = numerator_i / amount_i, so R = sum(w_i r_i). With bars denoting the mean of the two
    periods: rate effect = sum(w̄_i Δr_i); mix effect = sum(r̄_i Δw_i) = sum(Δw_i (r̄_i − R̄)),
    because sum(Δw_i) = 0. The decomposition is exact, so the residual is zero.
    A segment absent from one period takes the other period's rate (its change is pure mix).
    """
    keys = sorted(set(seg0) | set(seg1))
    A0 = sum(Fraction(seg0.get(k, (0, 0))[0]) for k in keys)
    A1 = sum(Fraction(seg1.get(k, (0, 0))[0]) for k in keys)
    N0 = sum(Fraction(seg0.get(k, (0, 0))[1]) for k in keys)
    N1 = sum(Fraction(seg1.get(k, (0, 0))[1]) for k in keys)
    if A0 == 0 or A1 == 0:
        return {"error": "empty period"}
    R0, R1 = N0 / A0, N1 / A1
    Rbar = (R0 + R1) / 2
    segs, rate_eff, mix_eff = {}, Fraction(0), Fraction(0)
    for k in keys:
        a0, n0 = (Fraction(v) for v in seg0.get(k, (0, 0)))
        a1, n1 = (Fraction(v) for v in seg1.get(k, (0, 0)))
        r0 = n0 / a0 if a0 else None
        r1 = n1 / a1 if a1 else None
        if r0 is None:
            r0 = r1
        if r1 is None:
            r1 = r0
        w0, w1 = a0 / A0, a1 / A1
        dw, dr = w1 - w0, r1 - r0
        rate_t = (w0 + w1) / 2 * dr
        mix_t = (r0 + r1) / 2 * dw
        centred = dw * ((r0 + r1) / 2 - Rbar)
        rate_eff += rate_t
        mix_eff += mix_t
        segs[k] = {
            "w0": num(w0), "w1": num(w1), "r0": num(r0), "r1": num(r1),
            "delta_w": num(dw), "delta_r": num(dr),
            "rate_term": num(rate_t), "mix_term_uncentred": num(mix_t), "mix_term_centred": num(centred),
        }
    dR = R1 - R0
    return {
        "R0": num(R0), "R1": num(R1), "R_bar": num(Rbar), "delta": num(dR),
        "rate_effect": num(rate_eff), "mix_effect": num(mix_eff),
        "residual": num(dR - rate_eff - mix_eff), "segments": segs,
    }


def kitagawa_runs(runs0, runs1, segf, kpi: str) -> dict:
    def segs(runs):
        out = {}
        for k, rs in group_runs(runs, segf).items():
            s = aggregate(rs)
            if kpi == "units_per_run_hour":
                out[k] = (s["run_min"], s["produced_units"] * 60)
            elif kpi == "scrap_rate":
                out[k] = (s["produced_units"], s["scrap_units"])
            else:
                raise ValueError(kpi)
        return out
    return kitagawa(segs(runs0), segs(runs1))


# --- LMDI-I (playbook M4) --------------------------------------------------------------------
def log_mean(x: float, y: float) -> float:
    if x == y:
        return x
    return (x - y) / (math.log(x) - math.log(y))


def lmdi(f0: dict, f1: dict, factors=("availability", "performance", "quality_std"), total="oee") -> dict:
    """Additive LMDI-I for V = prod(factors): effect_k = L(V1, V0) ln(x1_k / x0_k)."""
    V0, V1 = float(f0[total]), float(f1[total])
    L = log_mean(V1, V0)
    eff = {k: L * math.log(float(f1[k]) / float(f0[k])) for k in factors}
    resid = (V1 - V0) - sum(eff.values())
    return {
        "V0": num(f0[total]) if isinstance(f0[total], Fraction) else num(V0),
        "V1": num(f1[total]) if isinstance(f1[total], Fraction) else num(V1),
        "delta": num(Fraction(f1[total]) - Fraction(f0[total])) if isinstance(f0[total], Fraction) else num(V1 - V0),
        "effects": {k: num(v) for k, v in eff.items()},
        "effects_float": eff,
        "residual": num(resid),
    }


def lmdi_runs(runs0, runs1) -> dict:
    k0, k1 = kpis(aggregate(runs0)), kpis(aggregate(runs1))
    if any(not v for d in (k0, k1) for k, v in d.items() if k in ("availability", "performance", "quality_std", "oee")):
        return {"error": "empty or zero factor"}
    out = lmdi(k0, k1)
    out.pop("effects_float")
    return out


# --- Downtime --------------------------------------------------------------------------------
def incidents(ds: DS) -> dict:
    inc: dict = {}
    for e in ds.events:
        inc.setdefault(e["incident_id"] or e["event_id"], []).append(e)
    out = {}
    for iid, evs in inc.items():
        evs = sorted(evs, key=lambda e: e["start_ts"])
        out[iid] = {
            "incident_id": iid, "machine_id": evs[0]["machine_id"], "date": evs[0]["date"],
            "shift": evs[0]["shift"], "start_ts": evs[0]["start_ts"], "end_ts": evs[-1]["end_ts"],
            "reason_code": evs[0]["reason_code"], "reason_group": evs[0]["reason_group"],
            "duration_min": sum((e["duration_min"] for e in evs), Fraction(0)), "n_pieces": len(evs),
            "work_order_id": evs[0]["work_order_id"],
        }
    return out


def downtime_tables(ds: DS, incs: dict) -> dict:
    planned = {}
    for w in WINDOWS:
        for m, rs in group_runs(window_runs(ds, w), lambda r: r["machine_id"]).items():
            planned[(w, m)] = aggregate(rs)["planned_busy_min"]
    out = {}
    for w in WINDOWS:
        tab: dict = {}
        for e in ds.events:
            if not ds.in_window(e["date"], w):
                continue
            k = f"{e['machine_id']}|{e['reason_group']}|{e['reason_code']}"
            t = tab.setdefault(k, {"events": 0, "incidents": set(), "minutes": Fraction(0)})
            t["events"] += 1
            t["incidents"].add(e["incident_id"] or e["event_id"])
            t["minutes"] += e["duration_min"]
        wout = {}
        for k, t in sorted(tab.items()):
            m = k.split("|")[0]
            pl = planned.get((w, m), 0)
            wout[k] = {
                "events": t["events"], "incidents": len(t["incidents"]), "minutes": num(t["minutes"]),
                "minutes_per_planned_hour": num(ratio(t["minutes"] * 60, pl)) if pl else None,
            }
        out[w] = wout
    return out


def mtbf_table(ds: DS, incs: dict) -> dict:
    out = {}
    for w in ("baseline", "current", "baseline_h1", "baseline_h2", "post_f2"):
        wo = {}
        for m in sorted(ds.machines):
            s = aggregate(window_runs(ds, w, lambda r: r["machine_id"] == m))
            unpl = [i for i in incs.values() if i["machine_id"] == m and ds.in_window(i["date"], w)
                    and i["reason_group"] != CHANGEOVER_GROUP]
            bd = [i for i in unpl if i["duration_min"] > BREAKDOWN_MIN]
            short = [i for i in unpl if i["duration_min"] <= BREAKDOWN_MIN]
            run_h = Fraction(s["run_min"]) / 60
            wo[m] = {
                "run_hours": num(run_h), "breakdowns": len(bd), "stops_3_to_30": len(short),
                "breakdown_minutes": num(sum((i["duration_min"] for i in bd), Fraction(0))),
                "mtbf_run_hours": num(ratio(run_h, len(bd))) if bd else None,
                "mean_breakdown_min": num(ratio(sum((i["duration_min"] for i in bd), Fraction(0)), len(bd))) if bd else None,
            }
        out[w] = wo
    out["definition"] = "breakdown = incident (pieces summed) with reason_group != changeover and total duration > 30 min; MTBF = run hours / breakdowns"
    return out


# --- Fact-specific evidence ------------------------------------------------------------------
def dtcool_daily(ds: DS, machine=M102) -> dict:
    by_date: dict = {}
    for e in ds.events:
        if e["machine_id"] == machine and e["reason_code"] == DT_COOL:
            d = by_date.setdefault(e["date"], {"minutes": Fraction(0), "events": 0, "incidents": set()})
            d["minutes"] += e["duration_min"]
            d["events"] += 1
            d["incidents"].add(e["incident_id"] or e["event_id"])
    days = sorted(d for d, r in ds.calendar.items() if r["day_type"] == "workday")
    series = []
    for d in days:
        v = by_date.get(d)
        series.append({"date": d, "minutes": num(v["minutes"]) if v else num(0),
                       "events": v["events"] if v else 0, "incidents": len(v["incidents"]) if v else 0})
    all_cool = sorted({e["date"] for e in ds.events if e["reason_code"] == DT_COOL and e["date"]})
    first = min(by_date) if by_date else None
    return {
        "machine_id": machine, "first_date": first,
        "total_minutes": num(sum((v["minutes"] for v in by_date.values()), Fraction(0))),
        "total_incidents": sum(len(v["incidents"]) for v in by_date.values()),
        "dates_any_machine": all_cool, "daily": series,
    }


def matwait_episode_days(minutes_by_date: dict, baseline_days, current_days) -> tuple[list, Fraction]:
    """V10: the F3 episode = current-window workdays whose MAT-WAIT minutes exceed the maximum baseline daily value.
    minutes_by_date: {date: minutes}; days missing from it count as 0. Returns (sorted episode days, baseline max)."""
    base_max = max((Fraction(minutes_by_date.get(d, 0)) for d in baseline_days), default=Fraction(0))
    days = sorted(d for d in current_days if Fraction(minutes_by_date.get(d, 0)) > base_max)
    return days, base_max


def matwait(ds: DS, incs: dict) -> dict:
    out = {}
    for m in (M201, M202):
        lst = sorted((i for i in incs.values() if i["machine_id"] == m and i["reason_code"] == MAT_WAIT),
                     key=lambda i: i["start_ts"])
        by_date: dict = {}
        for i in lst:
            by_date[i["date"]] = by_date.get(i["date"], Fraction(0)) + i["duration_min"]
        out[m] = {
            "incidents": [{k: (num(v) if isinstance(v, Fraction) else v) for k, v in i.items()} for i in lst],
            "minutes_by_date": {d: num(v) for d, v in sorted(by_date.items())},
            "minutes_by_window": {w: num(sum((i["duration_min"] for i in lst if ds.in_window(i["date"], w)), Fraction(0)))
                                  for w in ("baseline", "current")},
        }
        days, base_max = matwait_episode_days(by_date, ds.workdays("baseline"), ds.workdays("current"))
        out[m]["episode"] = {
            "rule": "current-window workdays with MAT-WAIT minutes above the maximum baseline daily value (V10)",
            "baseline_daily_max": num(base_max), "days": days,
            "minutes": num(sum((by_date[d] for d in days), Fraction(0))),
            "first_incident_ts": min((i["start_ts"] for i in lst if i["date"] in days), default=None),
        }
    return out


def lot_tables(ds: DS) -> dict:
    """L2 lot usage table and the derived seal-kit material code(s)."""
    seal_codes = sorted({ds.receipts[r["material_lot_id"]]["material_code"] for r in ds.runs
                         if r["machine_id"] == M201 and r["material_lot_id"] in ds.receipts})
    lots: dict = {}
    for r in ds.runs:
        if r["line_id"] != "L2":
            continue
        lt = lots.setdefault(r["material_lot_id"], {M201: [], M202: []})
        if r["machine_id"] in lt:
            lt[r["machine_id"]].append(r)
    table = {}
    for lot, d in sorted(lots.items()):
        rec = ds.receipts.get(lot, {})
        a1, a2 = aggregate(d[M201]), aggregate(d[M202])
        dates1 = sorted(r["date"] for r in d[M201])
        dates2 = sorted(r["date"] for r in d[M202])
        table[lot] = {
            "receipt": {k: rec.get(k) for k in ("material_code", "supplier_id", "po_date", "promised_date",
                                                  "received_date", "qty_received", "uom", "incoming_qc")},
            "m201_runs": a1["n_runs"], "m201_produced": a1["produced_units"], "m201_good": a1["good_units"],
            "m201_first_date": dates1[0] if dates1 else None, "m201_last_date": dates1[-1] if dates1 else None,
            "m202_runs": a2["n_runs"], "m202_produced": a2["produced_units"], "m202_scrap": a2["scrap_units"],
            "m202_scrap_rate": num(ratio(a2["scrap_units"], a2["produced_units"])),
            "m202_first_date": dates2[0] if dates2 else None, "m202_last_date": dates2[-1] if dates2 else None,
        }
    return {"seal_kit_material_codes": seal_codes, "lots": table}


def find_hot_lot(ds: DS, window="current", min_units=100):
    cand = {}
    for lot, rs in group_runs(window_runs(ds, window, lambda r: r["machine_id"] == M202),
                              lambda r: r["material_lot_id"]).items():
        s = aggregate(rs)
        if s["produced_units"] >= min_units:
            cand[lot] = ratio(s["scrap_units"], s["produced_units"])
    if not cand:
        return None
    return max(cand, key=lambda k: cand[k])


def rate_cell(rs) -> dict:
    s = aggregate(rs)
    return {"runs": s["n_runs"], "produced": s["produced_units"], "scrap": s["scrap_units"],
            "rate": num(ratio(s["scrap_units"], s["produced_units"]))}


def m202_confounder(ds: DS) -> dict:
    hot = find_hot_lot(ds)
    out = {"hot_lot": hot, "hot_lot_rule": "M202 current-window lot with the highest scrap rate among lots with >= 100 produced units"}
    for w in ("baseline", "current"):
        rs = window_runs(ds, w, lambda r: r["machine_id"] == M202)
        out[w] = {
            "by_shift": {k: rate_cell(v) for k, v in sorted(group_runs(rs, lambda r: r["shift"]).items())},
            "by_operator": {k: rate_cell(v) for k, v in sorted(group_runs(rs, lambda r: r["operator_id"]).items())},
            "by_lot": {k: rate_cell(v) for k, v in sorted(group_runs(rs, lambda r: r["material_lot_id"]).items())},
            "lot_x_shift": {k: rate_cell(v) for k, v in sorted(group_runs(rs, lambda r: f"{r['material_lot_id']}|{r['shift']}").items())},
            "lot_x_operator": {k: rate_cell(v) for k, v in sorted(group_runs(rs, lambda r: f"{r['material_lot_id']}|{r['operator_id']}").items())},
            "shift_x_operator": {k: rate_cell(v) for k, v in sorted(group_runs(rs, lambda r: f"{r['shift']}|{r['operator_id']}").items())},
        }
        if hot:
            cls = lambda r: "hot_lot" if r["material_lot_id"] == hot else "other_lots"
            out[w]["lot_class_x_shift"] = {k: rate_cell(v) for k, v in sorted(group_runs(rs, lambda r: f"{cls(r)}|{r['shift']}").items())}
            out[w]["lot_class_x_operator"] = {k: rate_cell(v) for k, v in sorted(group_runs(rs, lambda r: f"{cls(r)}|{r['operator_id']}").items())}
            out[w]["by_lot_class"] = {k: rate_cell(v) for k, v in sorted(group_runs(rs, cls).items())}
    cur = window_runs(ds, "current", lambda r: r["machine_id"] == M202)

    def xz(rs_a, rs_b):
        a, b = aggregate(rs_a), aggregate(rs_b)
        return two_prop(a["scrap_units"], a["produced_units"], b["scrap_units"], b["produced_units"])

    z = {
        "S3_vs_other_shifts": xz([r for r in cur if r["shift"] == "S3"], [r for r in cur if r["shift"] != "S3"]),
        "OP207_vs_other_operators": xz([r for r in cur if r["operator_id"] == OP_207], [r for r in cur if r["operator_id"] != OP_207]),
    }
    if hot:
        oth = [r for r in cur if r["material_lot_id"] != hot]
        hl = [r for r in cur if r["material_lot_id"] == hot]
        z.update({
            "hot_lot_vs_other_lots": xz(hl, oth),
            "other_lots_S3_vs_other_shifts": xz([r for r in oth if r["shift"] == "S3"], [r for r in oth if r["shift"] != "S3"]),
            "other_lots_OP207_vs_other_operators": xz([r for r in oth if r["operator_id"] == OP_207], [r for r in oth if r["operator_id"] != OP_207]),
            "hot_lot_S3_vs_other_shifts": xz([r for r in hl if r["shift"] == "S3"], [r for r in hl if r["shift"] != "S3"]),
            "hot_lot_OP207_vs_other_operators": xz([r for r in hl if r["operator_id"] == OP_207], [r for r in hl if r["operator_id"] != OP_207]),
        })
        hl_all = [r for r in ds.runs if r["machine_id"] == M202 and r["material_lot_id"] == hot]
        s3 = sum(r["produced_units"] for r in hl_all if r["shift"] == "S3")
        tot = sum(r["produced_units"] for r in hl_all)
        out["hot_lot_usage"] = {
            "m202_runs": len(hl_all), "m202_units": tot, "s3_units": s3, "s3_share": num(ratio(s3, tot)),
            "non_s3_runs": sum(1 for r in hl_all if r["shift"] != "S3"),
            "non_s3_units": tot - s3,
            "first_date": min((r["date"] for r in hl_all), default=None),
            "last_date": max((r["date"] for r in hl_all), default=None),
            "receipt": ds.receipts.get(hot),
        }
    out["z_tests"] = z
    # Defect-code mix by lot class (current window)
    run_ids = {r["run_id"]: r for r in cur}
    mix: dict = {}
    for q in ds.rejects:
        r = run_ids.get(q["run_id"])
        if r is None:
            continue
        cls = "hot_lot" if hot and r["material_lot_id"] == hot else "other_lots"
        mix.setdefault(cls, {}).setdefault(q["defect_code"], 0)
        mix[cls][q["defect_code"]] += q["reject_units"]
    out["defect_mix_current"] = {
        c: {"units": d, "hydro_leak_share": num(ratio(d.get(HYDRO_LEAK, 0), sum(d.values())))} for c, d in sorted(mix.items())
    }
    # Regular M202 S3 operator in baseline
    b3 = [r for r in window_runs(ds, "baseline", lambda r: r["machine_id"] == M202 and r["shift"] == "S3")]
    cnt: dict = {}
    for r in b3:
        cnt[r["operator_id"]] = cnt.get(r["operator_id"], 0) + 1
    first_week = [r["operator_id"] for r in b3 if r["date"] <= "2026-09-11"]
    out["m202_s3_operator_baseline"] = {"run_counts": cnt, "first_week_operators": sorted(set(first_week))}
    return out


def machine_profile(ds: DS, machine: str, incs: dict) -> dict:
    """KPI + logged-correlate profile of one machine by window (used for F5 and N1)."""
    out = {}
    for w in WINDOWS:
        rs = window_runs(ds, w, lambda r: r["machine_id"] == machine)
        s = aggregate(rs)
        evs = [e for e in ds.events if e["machine_id"] == machine and ds.in_window(e["date"], w)]
        non_co = [e for e in evs if e["reason_group"] != CHANGEOVER_GROUP]
        rid = {r["run_id"] for r in rs}
        rej: dict = {}
        for q in ds.rejects:
            if q["run_id"] in rid:
                rej[q["defect_code"]] = rej.get(q["defect_code"], 0) + q["reject_units"]
        reason_min: dict = {}
        for e in evs:
            reason_min[e["reason_code"]] = reason_min.get(e["reason_code"], Fraction(0)) + e["duration_min"]
        wos = [wo for wo in ds.raw["maintenance_work_orders"] if wo["machine_id"] == machine
               and ds.in_window(wo["created_ts"][:10], w)]
        notes = [n for n in ds.raw["shift_logbook"] if n.get("machine_id") == machine and ds.in_window(n["date"], w)]
        nwd = len(ds.workdays(w))
        out[w] = {
            "kpis": {k: num(v) for k, v in kpis(s).items()},
            "n_runs": s["n_runs"], "planned_busy_min": num(s["planned_busy_min"]), "run_min": num(s["run_min"]),
            "produced": s["produced_units"], "scrap": s["scrap_units"], "short_stops": s["short_stop_count"],
            "downtime_events": len(evs), "non_changeover_events": len(non_co),
            "non_changeover_minutes": num(sum((e["duration_min"] for e in non_co), Fraction(0))),
            "non_changeover_min_per_planned_hour": num(ratio(sum((e["duration_min"] for e in non_co), Fraction(0)) * 60, s["planned_busy_min"])) if s["planned_busy_min"] else None,
            "non_changeover_events_per_100_planned_hours": num(ratio(len(non_co) * 6000, s["planned_busy_min"])) if s["planned_busy_min"] else None,
            "minutes_by_reason_code": {k: num(v) for k, v in sorted(reason_min.items())},
            "rejects_by_defect": dict(sorted(rej.items())),
            "work_orders_created": [wo["work_order_id"] + ":" + wo["wo_type"] for wo in wos],
            "notes": len(notes), "workdays": nwd, "notes_per_workday": num(ratio(len(notes), nwd)) if nwd else None,
        }
    return out


def daily_series(ds: DS) -> dict:
    out = {}
    for m in sorted(ds.machines):
        g = group_runs([r for r in ds.runs if r["machine_id"] == m], lambda r: r["date"])
        out[m] = [{"date": d, "availability": dec(kpis(aggregate(rs))["availability"], 6),
                   "performance": dec(kpis(aggregate(rs))["performance"], 6),
                   "scrap_rate": dec(kpis(aggregate(rs))["scrap_rate"], 6),
                   "short_stops": aggregate(rs)["short_stop_count"]}
                  for d, rs in sorted(g.items())]
    return out


def change_point(series: list[tuple[str, float]], min_seg=3, start="2026-09-21"):
    """Single mean-shift change point (min SSE). Returns the first date of the second segment."""
    xs = [v for _, v in series]
    best, best_d = None, None
    for i in range(min_seg, len(xs) - min_seg + 1):
        if series[i][0] < start:
            continue
        a, b = xs[:i], xs[i:]
        ma, mb = sum(a) / len(a), sum(b) / len(b)
        sse = sum((x - ma) ** 2 for x in a) + sum((x - mb) ** 2 for x in b)
        if best is None or sse < best:
            best, best_d = sse, series[i][0]
    return best_d


def onsets(ds: DS, incs: dict, hot_lot) -> dict:
    out = {}
    # V1: episode onsets. Background DT-COOL and MAT-WAIT exist by design (A10), so the earliest stop overall is
    # not the onset. F2 = first M102 DT-COOL stop on or after the current-window start; F3 = first M201 MAT-WAIT
    # stop of the episode (V10 rule). The earliest-overall dates are kept as context under non-"F" keys.
    cool = sorted(e["date"] for e in ds.events if e["machine_id"] == M102 and e["reason_code"] == DT_COOL)
    cool_cur = [d for d in cool if ds.in_window(d, "current")]
    out["F2_first_dt_cool_m102_current"] = cool_cur[0] if cool_cur else None
    out["context_first_dt_cool_m102_any_date"] = cool[0] if cool else None
    lst = [i for i in incs.values() if i["machine_id"] == M201 and i["reason_code"] == MAT_WAIT]
    by_date: dict = {}
    for i in lst:
        by_date[i["date"]] = by_date.get(i["date"], Fraction(0)) + i["duration_min"]
    days, _ = matwait_episode_days(by_date, ds.workdays("baseline"), ds.workdays("current"))
    out["F3_mat_wait_m201_episode_onset"] = days[0] if days else None
    mw = sorted(i["date"] for i in lst if ds.in_window(i["date"], "current"))
    out["context_first_mat_wait_m201_current_any"] = mw[0] if mw else None
    hl = sorted(r["date"] for r in ds.runs if hot_lot and r["material_lot_id"] == hot_lot)
    out["F4_first_hot_lot_use"] = hl[0] if hl else None
    # F5: change point in M302 daily performance
    g = group_runs([r for r in ds.runs if r["machine_id"] == M302], lambda r: r["date"])
    ser = [(d, float(kpis(aggregate(rs))["performance"])) for d, rs in sorted(g.items())]
    out["F5_m302_performance_change_point"] = change_point(ser)
    # F1: change point in L1 daily VB-HPX share of run time (HPX = L1 SKU with the longest ideal cycle)
    l1_skus = sorted({s for (m, s) in ds.ideal if m == M101}, key=lambda s: ds.ideal[(M101, s)])
    hpx = l1_skus[-1] if l1_skus else None
    g = group_runs([r for r in ds.runs if r["line_id"] == L1], lambda r: r["date"])
    ser = []
    for d, rs in sorted(g.items()):
        tot = sum(r["run_min"] for r in rs)
        ser.append((d, float(sum(r["run_min"] for r in rs if r["sku_id"] == hpx) / tot) if tot else 0.0))
    out["F1_l1_slowest_sku_share_change_point"] = change_point(ser)
    out["F1_slowest_sku"] = hpx
    return out


def comparisons(tables: dict) -> dict:
    """Deltas between windows for machine, line and plant (inputs to materiality checks)."""
    out = {}
    for cname, (w0, w1) in COMPARISONS.items():
        co = {}
        for lvl in ("plant", "line", "machine", "sku", "machine_sku"):
            for key, g1 in tables[w1][lvl].items():
                g0 = tables[w0][lvl].get(key)
                if g0 is None:
                    continue
                k0, k1 = g0["kpis"], g1["kpis"]
                f = lambda d, k: Fraction(d[k]["exact"]) if d.get(k) and d[k].get("exact") else None
                e = {}
                for k in ("availability", "performance", "quality_std", "oee", "scrap_rate"):
                    a, b = f(k0, k), f(k1, k)
                    e[k + "_delta_pp"] = num((b - a) * 100) if a is not None and b is not None else None
                for k in ("units_per_run_hour", "good_per_planned_hour", "short_stops_per_run_hour"):
                    a, b = f(k0, k), f(k1, k)
                    e[k + "_rel_change"] = num((b - a) / a) if a and b is not None else None
                s0, s1 = g0["sums"], g1["sums"]
                z = two_prop_z(s1["scrap_units"], s1["produced_units"], s0["scrap_units"], s0["produced_units"])
                e["scrap_rate_z"] = dec(z, 6) if z is not None else None
                co[f"{lvl}:{key}"] = e
        out[cname] = co
    return out


def l1_extras(ds: DS) -> dict:
    """F1 specifics: run-time shares, per-SKU z for scrap, changeover share (A6), background downtime (A2)."""
    out = {}
    for w in ("baseline", "current", "baseline_h1", "baseline_h2"):
        rs = window_runs(ds, w, lambda r: r["line_id"] == L1)
        tot = sum(r["run_min"] for r in rs)
        out.setdefault("run_time_share", {})[w] = {
            k: num(ratio(sum(r["run_min"] for r in v), tot)) for k, v in sorted(group_runs(rs, lambda r: r["sku_id"]).items())}
    zs = {}
    b = window_runs(ds, "baseline", lambda r: r["line_id"] == L1)
    c = window_runs(ds, "current", lambda r: r["line_id"] == L1)
    for key, kf in (("sku", lambda r: r["sku_id"]), ("machine_sku", lambda r: f"{r['machine_id']}|{r['sku_id']}"), ("line", lambda r: L1)):
        gb, gc = group_runs(b, kf), group_runs(c, kf)
        for k in sorted(set(gb) & set(gc)):
            sb, sc = aggregate(gb[k]), aggregate(gc[k])
            zs[f"{key}:{k}"] = two_prop(sc["scrap_units"], sc["produced_units"], sb["scrap_units"], sb["produced_units"])
    out["scrap_two_prop_current_vs_baseline"] = zs
    # Changeover and background downtime per machine-shift (A2, A6)
    co = {}
    for w in ("baseline", "current"):
        for m in (M101, M102, "L1"):
            pred = (lambda e, m=m: (e["machine_id"] in (M101, M102)) if m == "L1" else e["machine_id"] == m)
            rs = window_runs(ds, w, (lambda r, m=m: r["line_id"] == L1) if m == "L1" else (lambda r, m=m: r["machine_id"] == m))
            planned = aggregate(rs)["planned_busy_min"]
            shifts = len({(r["machine_id"], r["date"], r["shift"]) for r in rs})
            evs = [e for e in ds.events if pred(e) and ds.in_window(e["date"], w)]
            co_min = sum((e["duration_min"] for e in evs if e["reason_group"] == CHANGEOVER_GROUP), Fraction(0))
            bg_min = sum((e["duration_min"] for e in evs if e["reason_group"] != CHANGEOVER_GROUP and e["reason_code"] != DT_COOL), Fraction(0))
            co[f"{w}|{m}"] = {
                "planned_busy_min": num(planned), "machine_shifts": shifts,
                "changeover_min": num(co_min), "changeover_share_of_planned": num(ratio(co_min, planned)),
                "changeover_events": sum(1 for e in evs if e["reason_group"] == CHANGEOVER_GROUP),
                "background_min": num(bg_min), "background_min_per_shift": num(ratio(bg_min, shifts)),
                "dt_cool_min": num(sum((e["duration_min"] for e in evs if e["reason_code"] == DT_COOL), Fraction(0))),
            }
    out["downtime_budget"] = co
    return out


def orders_summary(ds: DS) -> dict:
    out: dict = {}
    for o in ds.raw["production_orders"]:
        wk = ds.calendar.get(o["order_date"], {}).get("iso_week", o["order_date"][:7])
        k = f"{o['sku_id']}|{wk}"
        out[k] = out.get(k, 0) + int(o["ordered_units"])
    return dict(sorted(out.items()))


def work_orders(ds: DS) -> list:
    return sorted(ds.raw["maintenance_work_orders"], key=lambda w: w["created_ts"])


def compute(folder: str) -> dict:
    ds = DS(load(folder))
    incs = incidents(ds)
    tables = kpi_tables(ds)
    l1b = window_runs(ds, "baseline", lambda r: r["line_id"] == L1)
    l1c = window_runs(ds, "current", lambda r: r["line_id"] == L1)
    sku = lambda r: r["sku_id"]
    kit = {
        "L1_units_per_run_hour_by_sku": kitagawa_runs(l1b, l1c, sku, "units_per_run_hour"),
        "L1_scrap_rate_by_sku": kitagawa_runs(l1b, l1c, sku, "scrap_rate"),
        "L1_units_per_run_hour_by_sku_h1_vs_h2": kitagawa_runs(
            window_runs(ds, "baseline_h1", lambda r: r["line_id"] == L1),
            window_runs(ds, "baseline_h2", lambda r: r["line_id"] == L1), sku, "units_per_run_hour"),
        "L1_scrap_rate_by_sku_h1_vs_h2": kitagawa_runs(
            window_runs(ds, "baseline_h1", lambda r: r["line_id"] == L1),
            window_runs(ds, "baseline_h2", lambda r: r["line_id"] == L1), sku, "scrap_rate"),
    }
    m102 = lambda w: window_runs(ds, w, lambda r: r["machine_id"] == M102)
    lm = {
        "L1_oee": lmdi_runs(l1b, l1c),
        "M102_oee": lmdi_runs(m102("baseline"), m102("current")),
        "M101_oee": lmdi_runs(window_runs(ds, "baseline", lambda r: r["machine_id"] == M101),
                              window_runs(ds, "current", lambda r: r["machine_id"] == M101)),
        "M102_oee_post_f2": lmdi_runs(m102("baseline"), m102("post_f2")),
    }
    conf = m202_confounder(ds)
    return {
        "meta": {
            "dataset": os.path.relpath(os.path.abspath(folder), ROOT),
            "generated_by": "evaluation/oracle.py (independent; CSVs only)",
            "windows": WINDOWS,
            "workdays": {w: len(ds.workdays(w)) for w in WINDOWS},
            "row_counts": {k: len(v) for k, v in ds.raw.items()},
            "kpi_definitions": {
                "availability": "sum(run_min) / sum(planned_busy_min)",
                "performance": "sum(ideal_cycle_min x produced) / sum(run_min)",
                "quality_std": "sum(ideal_cycle_min x good) / sum(ideal_cycle_min x produced)",
                "oee": "sum(ideal_cycle_min x good) / sum(planned_busy_min)",
                "scrap_rate": "sum(scrap) / sum(produced)",
                "units_per_run_hour": "60 x sum(produced) / sum(run_min)",
                "good_per_planned_hour": "60 x sum(good) / sum(planned_busy_min)",
            },
            "value_format": "fractions as 'value' (10-decimal string) and 'exact' (p/q); floats as 'value' only",
            "line_level_note": "line and plant KPIs sum all machines on the line (ratio of sums)",
        },
        "kpis": tables,
        "comparisons": comparisons(tables),
        "kitagawa": kit,
        "lmdi": lm,
        "l1": l1_extras(ds),
        "downtime": downtime_tables(ds, incs),
        "mtbf": mtbf_table(ds, incs),
        "f2_dt_cool_m102": dtcool_daily(ds),
        "f3_mat_wait": matwait(ds, incs),
        "l2_lots": lot_tables(ds),
        "f4_m202_scrap": conf,
        "machine_profiles": {m: machine_profile(ds, m, incs) for m in sorted(ds.machines)},
        "daily": daily_series(ds),
        "onsets": onsets(ds, incs, conf.get("hot_lot")),
        "orders_units_by_sku_week": orders_summary(ds),
        "work_orders": work_orders(ds),
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data", default=DEFAULT_DATA)
    ap.add_argument("--out", default=DEFAULT_OUT)
    a = ap.parse_args(argv)
    res = compute(a.data)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1, sort_keys=False)
    print(f"oracle: wrote {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
