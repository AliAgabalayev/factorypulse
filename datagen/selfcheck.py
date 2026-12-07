#!/usr/bin/env python3
"""Self-check for a generated Kaspia dataset folder. Reads only the CSVs (and, for the visible dataset, the design
targets) and asserts the spec section 3 identities and the amendment A2 acceptance bands. Prints actual values.

    python datagen/selfcheck.py data/synthetic/kaspia_v1 --truth evaluation/kaspia_v1/design_targets.json
    python datagen/selfcheck.py evaluation/null_twin/kaspia_v1_null --null
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import re
from collections import defaultdict
from datetime import date, datetime, timedelta
from fractions import Fraction
from pathlib import Path

FILES = ["machines.csv", "products.csv", "routings.csv", "operators.csv", "calendar.csv", "production_runs.csv",
         "downtime_events.csv", "planned_stops.csv", "quality_rejects.csv", "maintenance_work_orders.csv",
         "production_orders.csv", "material_receipts.csv", "shift_logbook.csv"]
SHIFT_START = {"S1": 6 * 60, "S2": 14 * 60, "S3": 22 * 60}
SHIFTS = ("S1", "S2", "S3")
BASE = (date(2026, 9, 7), date(2026, 11, 1))
CUR = (date(2026, 11, 2), date(2026, 11, 29))
H1 = (date(2026, 9, 7), date(2026, 10, 4))
H2 = (date(2026, 10, 5), date(2026, 11, 1))
FORBIDDEN = ["scenario", "fault", "inject", "anomaly", "planted", "decoy", "label", "truth", "root cause", "ground",
             "simulate", "effect"]


class Report:
    def __init__(self):
        self.rows = []

    def check(self, name, ok, detail=""):
        self.rows.append((bool(ok), name, detail))

    def info(self, name, detail):
        self.rows.append((None, name, detail))

    def show(self):
        npass = sum(1 for r in self.rows if r[0] is True)
        nfail = sum(1 for r in self.rows if r[0] is False)
        for ok, name, detail in self.rows:
            tag = "INFO" if ok is None else ("PASS" if ok else "FAIL")
            print(f"  [{tag}] {name}" + (f": {detail}" if detail else ""))
        print(f"  self-check: {npass} passed, {nfail} failed")
        return nfail == 0


def load(folder):
    t = {}
    for f in FILES:
        with open(folder / f, encoding="utf-8", newline="") as fh:
            rd = csv.reader(fh)
            header = next(rd)
            t[f] = (header, [dict(zip(header, row)) for row in rd])
    return t


def d_(s):
    return date.fromisoformat(s)


def t_(s):
    return datetime.strptime(s, "%Y-%m-%dT%H:%M")


def in_(d, rng):
    return rng[0] <= d <= rng[1]


def lmean(a, b):
    a, b = float(a), float(b)
    return a if a == b else (a - b) / (math.log(a) - math.log(b))


def run(folder, effects=True, truth=None):
    folder = Path(folder)
    rep = Report()
    T = load(folder)
    rows = {k: v[1] for k, v in T.items()}
    print(f"\nself-check of {folder} ({'visible dataset' if effects else 'null twin'})")

    total_rows = sum(len(v) for v in rows.values())
    rep.check("total visible rows < 10,000", total_rows < 10000, str(total_rows))
    # ---------------------------------------------------------------- keys
    for f, key in (("machines.csv", ("machine_id",)), ("products.csv", ("sku_id",)), ("routings.csv", ("machine_id", "sku_id")),
                   ("operators.csv", ("operator_id",)), ("calendar.csv", ("date",)), ("production_runs.csv", ("run_id",)),
                   ("downtime_events.csv", ("event_id",)), ("planned_stops.csv", ("stop_id",)),
                   ("quality_rejects.csv", ("run_id", "defect_code")), ("maintenance_work_orders.csv", ("work_order_id",)),
                   ("production_orders.csv", ("order_id",)), ("material_receipts.csv", ("material_lot_id",)),
                   ("shift_logbook.csv", ("log_id",))):
        ks = [tuple(r[k] for k in key) for r in rows[f]]
        rep.check(f"unique key {f}", len(ks) == len(set(ks)), f"{len(ks)} rows")

    ideal = {(r["machine_id"], r["sku_id"]): Fraction(r["ideal_cycle_min"]) for r in rows["routings.csv"]}
    machines = {r["machine_id"]: r for r in rows["machines.csv"]}
    skus = {r["sku_id"]: r for r in rows["products.csv"]}
    ops = {r["operator_id"] for r in rows["operators.csv"]}
    cal = {r["date"]: r["day_type"] for r in rows["calendar.csv"]}
    orders = {r["order_id"]: r for r in rows["production_orders.csv"]}
    lots = {r["material_lot_id"]: r for r in rows["material_receipts.csv"]}
    wos = {r["work_order_id"]: r for r in rows["maintenance_work_orders.csv"]}
    runs = rows["production_runs.csv"]
    runmap = {r["run_id"]: r for r in runs}
    events = rows["downtime_events.csv"]
    ev_by_run = defaultdict(list)
    for e in events:
        ev_by_run[e["run_id"]].append(e)
    rej_by_run = defaultdict(int)
    for q in rows["quality_rejects.csv"]:
        rej_by_run[q["run_id"]] += int(q["reject_units"])

    # ---------------------------------------------------------------- per-run identities
    bad = defaultdict(int)
    for r in runs:
        pl, rm, pr, gd, sc = (int(r[k]) for k in ("planned_busy_min", "run_min", "produced_units", "good_units", "scrap_units"))
        if rm + sum(int(e["duration_min"]) for e in ev_by_run[r["run_id"]]) != pl:
            bad["time"] += 1
        if gd + sc != pr:
            bad["units"] += 1
        if rej_by_run[r["run_id"]] != sc:
            bad["rejects"] += 1
        if pr > math.floor(Fraction(rm) / ideal[(r["machine_id"], r["sku_id"])]):
            bad["capacity"] += 1
        if rm <= 0:
            bad["run_min>0"] += 1
        if int(r["short_stop_count"]) < 0:
            bad["ss"] += 1
    for k in ("time", "units", "rejects", "capacity", "run_min>0"):
        rep.check(f"per-run identity [{k}]", bad[k] == 0, f"{bad[k]} violations")
    rep.check("reject rows reference runs", all(q["run_id"] in runmap for q in rows["quality_rejects.csv"]))
    rep.check("reject rows positive", all(int(q["reject_units"]) > 0 for q in rows["quality_rejects.csv"]))

    # ---------------------------------------------------------------- machine-shift identity
    pm = defaultdict(int)
    hol_rows = 0
    for p in rows["planned_stops.csv"]:
        if p["stop_type"] == "PM":
            pm[(p["machine_id"], p["date"], p["shift"])] += int(p["duration_min"])
        else:
            hol_rows += 1
            rep_ok = cal[p["date"]] == "plant_holiday" and int(p["duration_min"]) == 450
            if not rep_ok:
                bad["holiday_row"] += 1
    ms = defaultdict(int)
    for r in runs:
        ms[(r["machine_id"], r["date"], r["shift"])] += int(r["planned_busy_min"])
    wd = [d for d, t in cal.items() if t == "workday"]
    viol = 0
    for d in wd:
        for s in SHIFTS:
            for m in machines:
                if ms.get((m, d, s), 0) + pm.get((m, d, s), 0) != 450:
                    viol += 1
    rep.check("machine-shift planned identity (= 450 on workdays)", viol == 0, f"{viol} violations")
    rep.check("no runs on weekends or plant holidays", all(cal[r["date"]] == "workday" for r in runs))
    rep.check("holiday rows: 450 min on plant_holiday days", bad["holiday_row"] == 0 and hol_rows == 36, f"{hol_rows} rows")
    rep.check("calendar: 40 baseline and 18 current workdays",
              sum(1 for d in wd if in_(d_(d), BASE)) == 40 and sum(1 for d in wd if in_(d_(d), CUR)) == 18)

    # ---------------------------------------------------------------- event timing
    span = {}
    by_ms = defaultdict(list)
    for r in runs:
        by_ms[(r["machine_id"], r["date"], r["shift"])].append(r)
    for (m, d, s), lst in by_ms.items():
        lst.sort(key=lambda x: x["run_id"])
        t0 = datetime.combine(d_(d), datetime.min.time()) + timedelta(minutes=SHIFT_START[s] + pm.get((m, d, s), 0))
        for r in lst:
            span[r["run_id"]] = (t0, t0 + timedelta(minutes=int(r["planned_busy_min"])))
            t0 = span[r["run_id"]][1]
    inside = dur_ok = short = 0
    for e in events:
        a, b = t_(e["start_ts"]), t_(e["end_ts"])
        sa, sb = span[e["run_id"]]
        if not (sa <= a and b <= sb):
            inside += 1
        if int((b - a).total_seconds() // 60) != int(e["duration_min"]):
            dur_ok += 1
        if int(e["duration_min"]) < 3:
            short += 1
    rep.check("events inside their run's clock span", inside == 0, f"{inside} violations")
    rep.check("event duration = end - start", dur_ok == 0)
    rep.check("no logged event shorter than 3 min", short == 0)
    inc = defaultdict(list)
    for e in events:
        inc[e["incident_id"]].append(e)
    noncontig = 0
    multi = 0
    for k, lst in inc.items():
        lst.sort(key=lambda x: x["start_ts"])
        if len(lst) > 1:
            multi += 1
        for x, y in zip(lst, lst[1:]):
            if x["end_ts"] != y["start_ts"] or x["machine_id"] != y["machine_id"] or x["reason_code"] != y["reason_code"]:
                noncontig += 1
    rep.check("incident pieces contiguous, same machine and reason", noncontig == 0, f"{multi} multi-piece incidents")
    overlap = 0
    for rid, lst in ev_by_run.items():
        lst = sorted(lst, key=lambda x: x["start_ts"])
        for x, y in zip(lst, lst[1:]):
            if t_(y["start_ts"]) < t_(x["end_ts"]):
                overlap += 1
    rep.check("events within a run do not overlap", overlap == 0)
    # changeovers
    co_bad = 0
    for rid, lst in ev_by_run.items():
        for e in lst:
            if e["reason_group"] == "changeover":
                first = sorted(lst, key=lambda x: x["start_ts"])
                lead = [x for x in first if t_(x["start_ts"]) < t_(e["start_ts"])]
                if any(inc[x["incident_id"]][0]["run_id"] == rid for x in lead):
                    co_bad += 1
    rep.check("changeover at the start of the incoming run", co_bad == 0)
    # SKU switch implies changeover
    seq = defaultdict(list)
    for r in sorted(runs, key=lambda x: (x["machine_id"], x["date"], SHIFTS.index(x["shift"]), x["run_id"])):
        seq[r["machine_id"]].append(r)
    miss = extra = 0
    for m, lst in seq.items():
        for a, b in zip(lst, lst[1:]):
            has = any(e["reason_group"] == "changeover" for e in ev_by_run[b["run_id"]])
            if a["sku_id"] != b["sku_id"] and not has:
                miss += 1
            if a["sku_id"] == b["sku_id"] and has:
                extra += 1
    rep.check("changeover event on every SKU switch and only then", miss == 0 and extra == 0, f"missing {miss}, extra {extra}")

    # ---------------------------------------------------------------- foreign keys
    fk = defaultdict(int)
    for r in runs:
        if r["machine_id"] not in machines or r["sku_id"] not in skus or r["operator_id"] not in ops:
            fk["run"] += 1
        if machines[r["machine_id"]]["line_id"] != r["line_id"] or skus[r["sku_id"]]["line_id"] != r["line_id"]:
            fk["line"] += 1
        o = orders.get(r["order_id"])
        if o is None or o["sku_id"] != r["sku_id"]:
            fk["order"] += 1
        lt = lots.get(r["material_lot_id"])
        if lt is None or d_(lt["received_date"]) > d_(r["date"]) or lt["incoming_qc"] == "rejected":
            fk["lot"] += 1
    for e in events:
        if e["run_id"] not in runmap or runmap[e["run_id"]]["machine_id"] != e["machine_id"]:
            fk["event"] += 1
        if e["work_order_id"] and e["work_order_id"] not in wos:
            fk["event_wo"] += 1
    for w in wos.values():
        if w["machine_id"] not in machines:
            fk["wo"] += 1
        if (w["status"] == "open") != (w["closed_ts"] == ""):
            fk["wo_status"] += 1
    for n in rows["shift_logbook.csv"]:
        if n["machine_id"] and n["machine_id"] not in machines:
            fk["log"] += 1
    for k in ("run", "line", "order", "lot", "event", "event_wo", "wo", "wo_status", "log"):
        rep.check(f"foreign keys [{k}]", fk[k] == 0, f"{fk[k]} violations")
    op_conf = defaultdict(set)
    dup = 0
    for r in runs:
        key = (r["date"], r["shift"], r["operator_id"])
        op_conf[key].add(r["machine_id"])
    dup = sum(1 for v in op_conf.values() if len(v) > 1)
    rep.check("one operator per machine-shift at a time", dup == 0)

    # ---------------------------------------------------------------- L2 lineage and lot quantities
    order_ms = sorted({(r["date"], SHIFTS.index(r["shift"])) for r in runs})
    built = defaultdict(int)
    tested = defaultdict(int)
    neg = 0
    per_shift = defaultdict(list)
    for r in runs:
        if r["machine_id"] in ("M201", "M202"):
            per_shift[(r["date"], SHIFTS.index(r["shift"]))].append(r)
    for k in order_ms:
        for r in per_shift.get(k, []):
            if r["machine_id"] == "M201":
                built[r["material_lot_id"]] += int(r["good_units"])
            else:
                tested[r["material_lot_id"]] += int(r["produced_units"])
        neg += sum(1 for lt, v in tested.items() if v > built[lt])
    rep.check("L2 lineage: M202 cumulative per lot <= M201 cumulative good (every shift end)", neg == 0)
    use = defaultdict(float)
    for r in runs:
        if r["machine_id"] in ("M101", "M102", "M201", "M302"):
            use[r["material_lot_id"]] += int(r["produced_units"])
    over = [lt for lt, u in use.items() if u > int(lots[lt]["qty_received"])]
    rep.check("lot usage <= qty_received (M201 seal kits, L1 blanks, M302 cartons)", not over, ",".join(over))
    # G4: unit conservation on L3 (cure racks, opening stock and capacity as stated in the dictionary) and on L2 in total
    dic = (folder / "DATA_DICTIONARY.md").read_text(encoding="utf-8")
    mcap = re.search(r"rack capacity is ([\d,]+) parts", dic)
    mopen = re.search(r"the racks\s+held\s+(\d+) coated parts", dic)
    rep.check("G4: dictionary states the cure-rack capacity and opening stock", mcap and mopen)
    cap_ = int(mcap.group(1).replace(",", "")) if mcap else 0
    open_ = int(mopen.group(1)) if mopen else 0
    l3_shift = defaultdict(lambda: [0, 0])
    for r in runs:
        if r["machine_id"] == "M301":
            l3_shift[(r["date"], SHIFTS.index(r["shift"]))][0] += int(r["good_units"])
        elif r["machine_id"] == "M302":
            l3_shift[(r["date"], SHIFTS.index(r["shift"]))][1] += int(r["produced_units"])
    stock, path = open_, []
    for kk in sorted(l3_shift):
        stock += l3_shift[kk][0] - l3_shift[kk][1]
        path.append(stock)
    rep.check("G4: L3 rack stock (opening + cum M301 good - cum M302) within [0, capacity] at every shift end",
              path and 0 <= min(path) and max(path) <= cap_, f"min {min(path)}, max {max(path)}, end {path[-1]}, capacity {cap_}")
    l2_shift = defaultdict(lambda: [0, 0])
    for r in runs:
        if r["machine_id"] == "M201":
            l2_shift[(r["date"], SHIFTS.index(r["shift"]))][0] += int(r["good_units"])
        elif r["machine_id"] == "M202":
            l2_shift[(r["date"], SHIFTS.index(r["shift"]))][1] += int(r["produced_units"])
    wip, wmin = 0, 0
    for kk in sorted(l2_shift):
        wip += l2_shift[kk][0] - l2_shift[kk][1]
        wmin = min(wmin, wip)
    rep.check("G4: L2 total M202 tested <= M201 good built (rack empty at start) at every shift end", wmin >= 0,
              f"WIP at end {wip}")
    pl3 = {m: [0, 0] for m in ("M301", "M302")}
    for r in runs:
        if r["machine_id"] in pl3 and in_(d_(r["date"]), BASE):
            pl3[r["machine_id"]][0] += int(r["planned_busy_min"])
            pl3[r["machine_id"]][1] += int(r["good_units"] if r["machine_id"] == "M301" else r["produced_units"])
    l3_ratio = (pl3["M302"][1] / pl3["M302"][0]) / (pl3["M301"][1] / pl3["M301"][0])
    if effects:
        rep.check("G4: baseline M302 produced per planned hour = 1.00-1.03 x M301 good per planned hour",
                  1.0 <= l3_ratio <= 1.03, f"{l3_ratio:.4f}")
    else:
        rep.info("L3 baseline ratio M302 produced / M301 good per planned hour", f"{l3_ratio:.4f}")
    wait302 = [e for e in events if e["machine_id"] == "M302" and e["reason_code"] == "MAT-WAIT"]
    rep.info("M302 waits for cured parts (MAT-WAIT) baseline vs current, min per shift",
             " -> ".join(f"{sum(int(e['duration_min']) for e in wait302 if in_(d_(runmap[e['run_id']]['date']), w)) / (3 * sum(1 for d in cal if cal[d] == 'workday' and in_(d_(d), w))):.1f}" for w in (BASE, CUR)))

    # ---------------------------------------------------------------- leakage scans
    tok_hits = []
    for f in FILES:
        if any(t in f.lower() for t in FORBIDDEN):
            tok_hits.append(f)
        header, lst = T[f]
        for h in header:
            if any(t in h.lower() for t in FORBIDDEN):
                tok_hits.append(f"{f}:{h}")
    free_cols = {"note", "note_text", "description"}
    for f in FILES:
        header, lst = T[f]
        for r in lst:
            for h, v in r.items():
                low = v.lower()
                hits = [t for t in FORBIDDEN if t in low]
                if hits:
                    tok_hits.append(f"{f}:{h}:{v[:40]}")
    for doc in ("DATA_DICTIONARY.md", "README_SYNTHETIC.md"):
        low = (folder / doc).read_text(encoding="utf-8").lower()
        for t in FORBIDDEN:
            if t in low:
                tok_hits.append(f"{doc}:{t}")
    rep.check("forbidden tokens in names, headers, all values and docs", not tok_hits, "; ".join(tok_hits[:5]))
    readme = (folder / "README_SYNTHETIC.md").read_text(encoding="utf-8")
    rep.check("README: synthetic, seed, generator held outside, no path",
              "synthetic" in readme.lower() and "seed" in readme.lower() and "held outside the dataset" in readme
              and "datagen" not in readme and ".py" not in readme)
    id_pat = {"production_runs.csv": ("run_id", r"RN-\d{6}"), "downtime_events.csv": ("event_id", r"EV-\d{6}"),
              "material_receipts.csv": ("material_lot_id", r"LT-\d{5}"), "production_orders.csv": ("order_id", r"SO-\d{5}"),
              "maintenance_work_orders.csv": ("work_order_id", r"WO-\d{5}"), "shift_logbook.csv": ("log_id", r"LG-\d{5}"),
              "operators.csv": ("operator_id", r"OP-\d{3}")}
    for f, (col, pat) in id_pat.items():
        rep.check(f"uniform ID format {f}.{col}", all(re.fullmatch(pat, r[col]) for r in rows[f]))
    def shouting(txt):
        w = [x for x in txt.split() if x.isalpha()]
        return len(w) >= 2 and w[0].isupper() and w[1].isupper() and txt.split()[0] == w[0]
    imperative = [n for n in rows["shift_logbook.csv"] if shouting(n["note_text"])]
    rep.check("exactly one imperative note, on M301, in the baseline",
              len(imperative) == 1 and imperative[0]["machine_id"] == "M301" and in_(d_(imperative[0]["date"]), BASE),
              imperative[0]["note_text"] if imperative else "")
    ai = [n for n in rows["shift_logbook.csv"] + events if re.search(r"\b(ai|analyst|assistant|agent|model)\b",
                                                                       (n.get("note_text") or n.get("note") or "").lower())]
    rep.check("no note addresses an AI or analyst", not ai)
    nulls = defaultdict(lambda: [0, 0])
    for e in events:
        nulls[e["machine_id"]][0] += 1
        nulls[e["machine_id"]][1] += e["work_order_id"] == ""
    rep.info("events with empty work_order_id by machine",
             ", ".join(f"{m} {v[1] / v[0]:.1%}" for m, v in sorted(nulls.items())))
    m5_in = m5_tot = 0
    for e in events:
        m5_tot += 1
        m5_in += int(e["duration_min"]) % 5 == 0
    rep.info("share of event durations that are multiples of 5", f"{m5_in / m5_tot:.1%} (uniform expectation 20%)")

    # ---------------------------------------------------------------- KPI helpers
    def agg(filt):
        a = {"pl": 0, "rm": 0, "pr": 0, "gd": 0, "sc": 0, "sp": Fraction(0), "sg": Fraction(0), "n": 0}
        for r in runs:
            if filt(r):
                c = ideal[(r["machine_id"], r["sku_id"])]
                a["pl"] += int(r["planned_busy_min"])
                a["rm"] += int(r["run_min"])
                a["pr"] += int(r["produced_units"])
                a["gd"] += int(r["good_units"])
                a["sc"] += int(r["scrap_units"])
                a["sp"] += c * int(r["produced_units"])
                a["sg"] += c * int(r["good_units"])
                a["n"] += 1
        return a

    def k(a):
        A = Fraction(a["rm"], a["pl"])
        P = a["sp"] / a["rm"]
        Q = a["sg"] / a["sp"]
        return {"A": A, "P": P, "Q": Q, "OEE": A * P * Q, "uph": Fraction(a["pr"] * 60, a["rm"]),
                "scrap": Fraction(a["sc"], a["pr"]), "n": a["pr"], "s": a["sc"]}

    def win(rng, **kw):
        return lambda r: in_(d_(r["date"]), rng) and all(r[x] == y for x, y in kw.items())

    def l1(rng, **kw):
        return lambda r: r["line_id"] == "L1" and in_(d_(r["date"]), rng) and all(r[x] == y for x, y in kw.items())

    def z2(a, b):
        p = Fraction(a["s"] + b["s"], a["n"] + b["n"])
        se = math.sqrt(float(p * (1 - p)) * (1 / a["n"] + 1 / b["n"]))
        return float(b["scrap"] - a["scrap"]) / se if se else 0.0

    # ---------------------------------------------------------------- null windows (N3) and null-twin comparisons
    def compare(rngA, rngB, label):
        worst = []
        for scope, f in [("L1", lambda r: r["line_id"] == "L1"), ("L2", lambda r: r["line_id"] == "L2"),
                         ("L3", lambda r: r["line_id"] == "L3")] + [(m, (lambda mm: lambda r: r["machine_id"] == mm)(m)) for m in machines]:
            a = k(agg(lambda r: f(r) and in_(d_(r["date"]), rngA)))
            b = k(agg(lambda r: f(r) and in_(d_(r["date"]), rngB)))
            flags = []
            for kk in ("A", "P", "OEE"):
                if abs(float(b[kk] - a[kk])) >= 0.015:
                    flags.append(f"{kk} {float(b[kk] - a[kk]) * 100:+.2f}pp")
            if scope.startswith("L") and abs(float(b["uph"] / a["uph"] - 1)) >= 0.03 and scope != "L1" or \
                    (scope == "L1" and abs(float(b["uph"] / a["uph"] - 1)) >= 0.03):
                flags.append(f"uph {float(b['uph'] / a['uph'] - 1):+.2%}")
            ds = float(b["scrap"] - a["scrap"])
            if abs(ds) >= 0.0025 and abs(z2(a, b)) >= 2:
                flags.append(f"scrap {ds * 100:+.2f}pp z={z2(a, b):.1f}")
            if flags:
                worst.append(f"{scope}: " + ", ".join(flags))
        return worst

    n3 = compare(H1, H2, "N3")
    if effects:
        rep.check("N3 null windows (H1 vs H2): no material change on any line or machine", not n3, "; ".join(n3))
    else:
        # G1: the twin is an unconditioned forward simulation, so threshold crossings are measured (false-alarm rate
        # over seeds, validator V3), not asserted
        rep.info("N3 null windows (H1 vs H2): material changes (measured, not asserted)", "; ".join(n3) or "none")
    if not effects:
        n2 = compare(BASE, CUR, "N2")
        rep.info("N2 null twin (baseline vs current): material changes (measured, not asserted)", "; ".join(n2) or "none")
        hpx = sorted(int(o["ordered_units"]) for o in orders.values() if o["sku_id"] == "VB-HPX")
        med = hpx[len(hpx) // 2] if hpx else 0
        tender = [o["order_id"] for o in orders.values() if o["sku_id"] == "VB-HPX" and o["customer_region"] == "nordic"]
        rep.check("G1: null twin carries no Nordic VB-HPX tender orders", not tender, ",".join(tender))
        rep.check("G1: null twin has no hot lot (no conditional seal-kit lot received in the current window)",
                  not [l for l in lots.values() if l["material_code"].startswith("SK-") and l["incoming_qc"] == "conditional"
                       and in_(d_(l["received_date"]), CUR)])
        for m in machines:
            a, b = k(agg(win(BASE, machine_id=m))), k(agg(win(CUR, machine_id=m)))
            rep.info(f"null twin {m}", f"A {float(a['A']):.2%}->{float(b['A']):.2%}, P {float(a['P']):.2%}->{float(b['P']):.2%}, "
                                       f"scrap {float(a['scrap']):.2%}->{float(b['scrap']):.2%}")
        a, b = k(agg(l1(BASE))), k(agg(l1(CUR)))
        rep.info("null twin L1", f"uph {float(a['uph']):.3f}->{float(b['uph']):.3f} ({float(b['uph'] / a['uph'] - 1):+.2%}), "
                                 f"scrap {float(a['scrap']):.3%}->{float(b['scrap']):.3%}, OEE {float(a['OEE']):.2%}->{float(b['OEE']):.2%}")
        return rep.show()

    # ---------------------------------------------------------------- A2 acceptance bands (visible dataset)
    L1SKU = ("VB-STD", "VB-MED", "VB-HPX")
    cells_ok = True
    for m in ("M101", "M102"):
        for s in L1SKU:
            a, b = k(agg(l1(BASE, machine_id=m, sku_id=s))), k(agg(l1(CUR, machine_id=m, sku_id=s)))
            if not (b["uph"] > a["uph"]):
                cells_ok = False
    rep.check("A2: every machine x SKU cell faster (units per run hour)", cells_ok)
    b0, c0 = k(agg(l1(BASE))), k(agg(l1(CUR)))
    uph_ch = float(c0["uph"] / b0["uph"] - 1)
    sc_ch = float(c0["scrap"] - b0["scrap"])
    rep.check("A2: L1 units per run hour change in [-18%, -12%]", -0.18 <= uph_ch <= -0.12,
              f"{float(b0['uph']):.4f} -> {float(c0['uph']):.4f} ({uph_ch:+.3%})")
    rep.check("A2: L1 scrap rate change in [+0.25, +0.50] pp", 0.0025 <= sc_ch <= 0.005,
              f"{float(b0['scrap']):.4%} -> {float(c0['scrap']):.4%} ({sc_ch * 100:+.3f} pp, z={z2(b0, c0):.2f})")
    rep.check("G2: L1 scrap rise ~+0.42-0.49 pp with two-proportion z >= 2.4", 0.0042 <= sc_ch <= 0.0049 and z2(b0, c0) >= 2.4,
              f"{sc_ch * 100:+.3f} pp, z={z2(b0, c0):.2f}")
    av = {}
    for m in ("M101", "M102"):
        av[m] = (float(k(agg(win(BASE, machine_id=m)))["A"]), float(k(agg(win(CUR, machine_id=m)))["A"]))
    rep.check("A2: M101 availability within +-1 pp", abs(av["M101"][1] - av["M101"][0]) <= 0.01,
              f"{av['M101'][0]:.3%} -> {av['M101'][1]:.3%}")
    rep.check("A2: M102 current availability in [76%, 80%]", 0.76 <= av["M102"][1] <= 0.80,
              f"{av['M102'][0]:.3%} -> {av['M102'][1]:.3%}")
    oee_ch = float(c0["OEE"] - b0["OEE"])
    rep.check("A2: L1 OEE change in [-5, -3] pp", -0.05 <= oee_ch <= -0.03,
              f"{float(b0['OEE']):.3%} -> {float(c0['OEE']):.3%} ({oee_ch * 100:+.3f} pp)")
    L = lmean(c0["OEE"], b0["OEE"])
    lm = {x: L * math.log(float(c0[x] / b0[x])) for x in ("A", "P", "Q")}
    rep.check("A2: LMDI on L1 OEE has A < 0, P > 0, Q_std < 0", lm["A"] < 0 < lm["P"] and lm["Q"] < 0,
              ", ".join(f"{x} {v * 100:+.3f}pp" for x, v in lm.items()))
    # per SKU and Kitagawa
    rates, wts = {}, {}
    for kpi in ("uph", "scrap"):
        for w, rng in (("b", BASE), ("c", CUR)):
            tot = agg(l1(rng))
            for s in L1SKU:
                a = agg(l1(rng, sku_id=s))
                rates[(kpi, s, w)] = Fraction(a["pr"] * 60, a["rm"]) if kpi == "uph" else Fraction(a["sc"], a["pr"])
                wts[(kpi, s, w)] = Fraction(a["rm"], tot["rm"]) if kpi == "uph" else Fraction(a["pr"], tot["pr"])
    sku_txt = []
    spd = []
    sku_ok = True
    for s in L1SKU:
        du = float(rates[("uph", s, "c")] / rates[("uph", s, "b")] - 1)
        dsc = float(rates[("scrap", s, "c")] - rates[("scrap", s, "b")])
        sku_ok &= du > 0 and dsc < 0
        sku_txt.append(f"{s} speed {du:+.2%} scrap {dsc * 100:+.3f}pp")
        spd.append(du)
    rep.check("F1: every L1 SKU faster and lower scrap (line level)", sku_ok, "; ".join(sku_txt))
    rep.check("G10: per-SKU speed gains within 3.0-4.2% and not near-identical (spread >= 0.5 pp)",
              all(0.03 <= x <= 0.042 for x in spd) and max(spd) - min(spd) >= 0.005, ", ".join(f"{x:+.2%}" for x in spd))
    # R3-2: the per-SKU speed step starts at the tooling-note shift (found from the logbook, not from the generator)
    tnote = [n for n in rows["shift_logbook.csv"] if "feeds/speeds live" in n["note_text"]]
    if tnote:
        sidx = {"S1": 0, "S2": 1, "S3": 2}
        tkey = (tnote[0]["date"], sidx[tnote[0]["shift"]])
        pp_txt, pp_ok, cps = [], True, {}
        for s in L1SKU:
            acc = {"b": [0, 0], "pre": [0, 0], "post": [0, 0]}
            day = defaultdict(lambda: [0, 0])
            for r in runs:
                if r["line_id"] != "L1" or r["sku_id"] != s or int(r["run_min"]) <= 0:
                    continue
                seg = "b" if r["date"] <= "2026-11-01" else ("post" if (r["date"], sidx[r["shift"]]) >= tkey else "pre")
                acc[seg][0] += int(r["produced_units"])
                acc[seg][1] += int(r["run_min"])
                day[r["date"]][0] += int(r["produced_units"])
                day[r["date"]][1] += int(r["run_min"])
            ub = acc["b"][0] / acc["b"][1]
            post = acc["post"][0] / acc["post"][1] / ub - 1
            pre = acc["pre"][0] / acc["pre"][1] / ub - 1 if acc["pre"][1] else None
            if pre is not None:
                pp_ok &= abs(pre) <= 0.015 and pre < post / 2
            pp_txt.append(f"{s} pre {'n/a' if pre is None else f'{pre:+.2%}'} post {post:+.2%}")
            ser = [(d, a[0] / a[1]) for d, a in sorted(day.items())]
            best, cp = None, None
            for i in range(3, len(ser) - 2):
                if ser[i][0] < "2026-09-21":
                    continue
                a_, b_ = [v for _, v in ser[:i]], [v for _, v in ser[i:]]
                ma, mb = sum(a_) / len(a_), sum(b_) / len(b_)
                sse = sum((v - ma) ** 2 for v in a_) + sum((v - mb) ** 2 for v in b_)
                if best is None or sse < best:
                    best, cp = sse, ser[i][0]
            cps[s] = cp
        rep.check(f"R3-2: per-SKU speed before the tooling note ({tkey[0]} S{tkey[1] + 1}) within 1.5% of baseline and "
                  "< half the post-note change", pp_ok, "; ".join(pp_txt))
        rep.check("R3-2: per-SKU daily speed change point on/after the tooling-note date",
                  all(c is not None and c >= tkey[0] for c in cps.values()), ", ".join(f"{k} {v}" for k, v in cps.items()))
    else:
        rep.check("R3-2: tooling note present in the logbook", False, "")
    for kpi, (R0, R1) in (("uph", (b0["uph"], c0["uph"])), ("scrap", (b0["scrap"], c0["scrap"]))):
        Rb = (R0 + R1) / 2
        rate = sum((wts[(kpi, s, "b")] + wts[(kpi, s, "c")]) / 2 * (rates[(kpi, s, "c")] - rates[(kpi, s, "b")]) for s in L1SKU)
        mix_t = {s: (wts[(kpi, s, "c")] - wts[(kpi, s, "b")]) * ((rates[(kpi, s, "b")] + rates[(kpi, s, "c")]) / 2 - Rb) for s in L1SKU}
        mix = sum(mix_t.values())
        fav = rate > 0 if kpi == "uph" else rate < 0
        adv = mix < 0 if kpi == "uph" else mix > 0
        unit = 1 if kpi == "uph" else 100
        rep.check(f"F1: Kitagawa {kpi}: rate favourable, mix adverse and larger, residual 0",
                  fav and adv and abs(mix) > abs(rate) and R1 - R0 - rate - mix == 0,
                  f"rate {float(rate) * unit:+.4f}, mix {float(mix) * unit:+.4f} (" +
                  ", ".join(f"{s} {float(v) * unit:+.4f}" for s, v in mix_t.items()) + ")")
    share = {s: (float(wts[("uph", s, "b")]), float(wts[("uph", s, "c")])) for s in L1SKU}
    rep.info("L1 run-time share baseline -> current", ", ".join(f"{s} {a:.1%}->{b:.1%}" for s, (a, b) in share.items()))
    gp = []
    for s in L1SKU:
        a, b = agg(l1(BASE, sku_id=s)), agg(l1(CUR, sku_id=s))
        gp.append(float(Fraction(b["gd"], b["pl"]) / Fraction(a["gd"], a["pl"]) - 1))
    rep.check("A3/G3: good output per planned hour falls by >= 3% for every SKU at line level", all(x <= -0.03 for x in gp),
              ", ".join(f"{x:+.2%}" for x in gp))
    h1, h2 = k(agg(l1(H1))), k(agg(l1(H2)))
    rep.check("A4: L1 baseline halves |d scrap| < 0.15 pp and |d uph| < 1.5%",
              abs(float(h2["scrap"] - h1["scrap"])) < 0.0015 and abs(float(h2["uph"] / h1["uph"] - 1)) < 0.015,
              f"scrap {float(h2['scrap'] - h1['scrap']) * 100:+.3f}pp, uph {float(h2['uph'] / h1['uph'] - 1):+.3%}")
    # changeovers and background budget
    def dt_sum(filt, machine, rng):
        tot = 0
        for e in events:
            r = runmap[e["run_id"]]
            if r["machine_id"] == machine and in_(d_(r["date"]), rng) and filt(e):
                tot += int(e["duration_min"])
        return tot

    pl = {(m, w): agg(win(rng, machine_id=m))["pl"] for m in machines for w, rng in (("b", BASE), ("c", CUR), ("h1", H1), ("h2", H2))}
    co = {w: sum(dt_sum(lambda e: e["reason_group"] == "changeover", m, rng) for m in ("M101", "M102")) for w, rng in (("b", BASE), ("c", CUR))}
    growth = (co["c"] / (pl[("M101", "c")] + pl[("M102", "c")]) - co["b"] / (pl[("M101", "b")] + pl[("M102", "b")])) * 100
    rep.check("A6: L1 changeover growth <= 0.4 pp of planned time", growth <= 0.4, f"{growth:+.3f} pp")
    f3_ids = set()
    if truth:
        dt = json.loads(Path(truth).read_text())
        f3_ids = set(dt["entities"]["f3_event_ids"])
    shifts_n = {w: sum(1 for d in wd if in_(d_(d), rng)) * 3 for w, rng in (("b", BASE), ("c", CUR))}
    bg_txt = []
    bg_ok = True
    for m in machines:
        f = lambda e: e["reason_group"] != "changeover" and e["reason_code"] != "DT-COOL" and e["event_id"] not in f3_ids
        b = dt_sum(f, m, BASE) / shifts_n["b"]
        c = dt_sum(f, m, CUR) / shifts_n["c"]
        bg_ok &= abs(c / b - 1) <= 0.05
        bg_txt.append(f"{m} {b:.1f}->{c:.1f}")
    rep.check("A2: background downtime per shift within +-5% across windows", bg_ok, ", ".join(bg_txt) + " min/shift")
    # breakdowns and MTBF (A12)
    bd = defaultdict(int)
    for kk, lst in inc.items():
        tot = sum(int(e["duration_min"]) for e in lst)
        if lst[0]["reason_group"] != "changeover" and tot > 30:
            r = runmap[lst[0]["run_id"]]
            if in_(d_(r["date"]), BASE):
                bd[r["machine_id"]] += 1
    rep.info("baseline MTBF (run hours per breakdown > 30 min)",
             ", ".join(f"{m} {agg(win(BASE, machine_id=m))['rm'] / 60 / max(1, bd[m]):.0f}h" for m in machines))
    rep.info("baseline availability by machine",
             ", ".join(f"{m} {float(k(agg(win(BASE, machine_id=m)))['A']):.1%}" for m in machines))

    # ---------------------------------------------------------------- onsets and facts
    nov2 = date(2026, 11, 2)
    b_hpx = float(wts[("uph", "VB-HPX", "b")])
    d2 = agg(lambda r: r["line_id"] == "L1" and r["date"] == "2026-11-02")
    d2h = agg(lambda r: r["line_id"] == "L1" and r["date"] == "2026-11-02" and r["sku_id"] == "VB-HPX")
    rep.info("Nov 2 L1 HPX run share (baseline share for reference)", f"{d2h['rm'] / d2['rm']:.1%} vs {b_hpx:.1%}")
    dtc = sorted(e["start_ts"] for e in events if e["machine_id"] == "M102" and e["reason_code"] == "DT-COOL"
                 and in_(d_(runmap[e["run_id"]]["date"]), CUR))
    rep.check("A5: first current-window DT-COOL on M102 is on Thu Nov 12", dtc and dtc[0][:10] == "2026-11-12", dtc[0] if dtc else "")
    f2m = sum(int(e["duration_min"]) for e in events if e["machine_id"] == "M102" and e["reason_code"] == "DT-COOL" and in_(d_(runmap[e["run_id"]]["date"]), CUR))
    rep.info("M102 DT-COOL current window", f"{len(dtc)} events, {f2m} min")
    pre = {}
    for dd in ("2026-11-04", "2026-11-05", "2026-11-06", "2026-11-11"):
        rs = [r for r in runs if r["machine_id"] == "M102" and r["date"] == dd]
        pre[dd] = sum(int(r["short_stop_count"]) for r in rs) / max(1, sum(int(r["run_min"]) for r in rs)) * 420
    bss = [r for r in runs if r["machine_id"] == "M102" and in_(d_(r["date"]), BASE)]
    rep.info("M102 short stops per 420 run-min: baseline vs precursor days",
             f"{sum(int(r['short_stop_count']) for r in bss) / sum(int(r['run_min']) for r in bss) * 420:.1f} vs " +
             ", ".join(f"{d[5:]} {v:.1f}" for d, v in pre.items()))
    cm = [w for w in wos.values() if w["machine_id"] == "M102" and w["wo_type"] == "CM" and w["status"] == "open"]
    rep.check("F2: corrective WO on M102 opened ~Nov 19 and open at end", any(w["created_ts"].startswith("2026-11-19") for w in cm))
    mw = defaultdict(int)
    for e in events:
        if e["machine_id"] == "M201" and e["reason_code"] == "MAT-WAIT" and in_(d_(runmap[e["run_id"]]["date"]), CUR):
            mw[runmap[e["run_id"]]["date"]] += int(e["duration_min"])
    f3_min = defaultdict(int)
    for e in events:
        if e["event_id"] in f3_ids:
            f3_min[runmap[e["run_id"]]["date"]] += int(e["duration_min"])
    rep.check("F3: M201 MAT-WAIT 700-1,000 min on Nov 13, 16, 17", 700 <= sum(f3_min.values()) <= 1000 and
              set(f3_min) == {"2026-11-13", "2026-11-16", "2026-11-17"},
              f"listed events {sum(f3_min.values())} min; all M201 MAT-WAIT by day: " + ", ".join(f"{d[5:]} {v}" for d, v in sorted(mw.items())))
    m202_dt = {w: float(k(agg(win(rng, machine_id="M202")))["A"]) for w, rng in (("b", BASE), ("c", CUR))}
    rep.info("M202 availability baseline -> current", f"{m202_dt['b']:.2%} -> {m202_dt['c']:.2%}")
    # F4
    if truth:
        hot = dt["hard_targets"]["f4_hot_lot_m202"]["hot_lot_id"]
        cur202 = [r for r in runs if r["machine_id"] == "M202" and in_(d_(r["date"]), CUR)]

        def rr(lst):
            p = sum(int(x["produced_units"]) for x in lst)
            return sum(int(x["scrap_units"]) for x in lst) / p if p else float("nan"), p

        hot_r = [x for x in cur202 if x["material_lot_id"] == hot]
        oth = [x for x in cur202 if x["material_lot_id"] != hot]
        txt = []
        ok = True
        cells = []
        for s in SHIFTS:
            lst = [x for x in hot_r if x["shift"] == s]
            v, p = rr(lst)
            ok &= 0.07 <= v <= 0.12
            cells.append((sum(int(x["scrap_units"]) for x in lst), p))
            txt.append(f"{s} {v:.2%} (n={p})")
        for op in sorted({x["operator_id"] for x in hot_r}):
            v, p = rr([x for x in hot_r if x["operator_id"] == op])
            ok &= p < 50 or 0.05 <= v <= 0.15
            txt.append(f"{op} {v:.2%} (n={p})")
        v_h, p_h = rr(hot_r)
        v_o, p_o = rr(oth)
        v_207, p_207 = rr([x for x in oth if x["operator_id"] == "OP-207"])
        rep.check("F4/G6: hot lot 9-10% overall, 7-12% on every shift, >= 5% for operators with n >= 50; other lots 1.5-2.0%",
                  ok and 0.09 <= v_h <= 0.10 and 0.015 <= v_o <= 0.02,
                  f"hot {v_h:.2%}; " + "; ".join(txt) + f"; other lots {v_o:.2%} (n={p_o}); OP-207 other lots {v_207:.2%}")
        pr = sum(k for k, n in cells) / sum(n for k, n in cells)
        x2 = sum((k - n * pr) ** 2 / (n * pr * (1 - pr)) for k, n in cells)
        rep.check("G6: hot-lot shift rates not suspiciously uniform (chi-square homogeneity p <= 0.99)", math.exp(-x2 / 2) <= 0.99,
                  f"chi2={x2:.3f}, df=2, p={math.exp(-x2 / 2):.3f}")
        by_s = {s: rr([x for x in cur202 if x["shift"] == s])[0] for s in SHIFTS}
        by_o = {}
        for x in cur202:
            by_o.setdefault(x["operator_id"], []).append(x)
        worst_o = max(by_o, key=lambda o: rr(by_o[o])[0])
        rep.check("F4: naive 1-D scan ranks S3 and OP-207 worst on M202 scrap (current window)",
                  max(by_s, key=by_s.get) == "S3" and worst_o == "OP-207",
                  ", ".join(f"{s} {v:.2%}" for s, v in by_s.items()) + "; " + ", ".join(f"{o} {rr(v)[0]:.2%}" for o, v in sorted(by_o.items())))
        s3 = sum(int(x["produced_units"]) for x in hot_r if x["shift"] == "S3")
        tot_h = sum(int(x["produced_units"]) for x in hot_r)
        non = [x for x in hot_r if x["shift"] != "S3"]
        rep.check("A7/G5: hot lot S3 share 60-65%, >= 3 non-S3 runs and >= 150 non-S3 units",
                  0.6 <= s3 / tot_h <= 0.65 and len(non) >= 3 and tot_h - s3 >= 150,
                  f"S3 share {s3 / tot_h:.1%}, non-S3 runs {len(non)}, non-S3 units {tot_h - s3}")
        hl = lots[hot]
        rep.check("A7: hot lot received Tue Nov 17, conditional, alternate supplier",
                  hl["received_date"] == "2026-11-17" and hl["incoming_qc"] == "conditional")
        # G5: seal-kit stock reconciliation and hot-lot use pattern
        sk_codes = {r["material_code"] for r in lots.values() if r["material_lot_id"] in {x["material_lot_id"] for x in runs if x["machine_id"] == "M201"}}
        hot_code = hl["material_code"]
        m201 = sorted([x for x in runs if x["machine_id"] == "M201"], key=lambda x: (x["date"], SHIFTS.index(x["shift"]), x["run_id"]))
        kit_lots = {lid: l for lid, l in lots.items() if l["material_code"] == hot_code}
        stops = [e for e in events if e["machine_id"] == "M201" and e["reason_code"] == "MAT-WAIT" and hot_code in e["note"]]
        per_shift_use = defaultdict(int)
        for x in m201:
            if x["material_lot_id"] in kit_lots:
                per_shift_use[(x["date"], x["shift"])] += int(x["produced_units"])
        one_shift = max(per_shift_use.values())
        worst_oh = []
        for e in stops:
            r0 = runmap[e["run_id"]]
            key0 = (r0["date"], SHIFTS.index(r0["shift"]))
            recv = sum(int(l["qty_received"]) for l in kit_lots.values() if l["received_date"] < r0["date"])
            used = sum(int(x["produced_units"]) for x in m201 if x["material_lot_id"] in kit_lots
                       and (x["date"], SHIFTS.index(x["shift"])) < key0)
            worst_oh.append(recv - used)
        rep.check(f"G5: {hot_code} on hand <= one shift's usage at every {hot_code} MAT-WAIT stop (start of its shift)",
                  stops and max(worst_oh) <= one_shift,
                  f"{len(stops)} stops, on hand max {max(worst_oh) if worst_oh else None}, one shift's usage {one_shift}; kits {sorted(sk_codes)}")
        st_days = sorted({runmap[e["run_id"]]["date"] for e in stops})
        mw_days = [d for d in sorted(wd) if "2026-11-13" <= d <= "2026-11-17"]
        no_std = all(per_shift_use.get((d, s_), 0) == 0 for d in mw_days for s_ in SHIFTS
                     if ("2026-11-13", 1) < (d, SHIFTS.index(s_)) < ("2026-11-17", 1))
        rep.check("G5: one continuous stock-out Nov 13-17 (stops on every workday of it, no AS-STD kits fitted in between)",
                  st_days == mw_days and no_std, f"stop days {st_days}")
        hot201 = [x for x in m201 if x["material_lot_id"] == hot]
        h_sh = {s_: sorted({x["date"] for x in hot201 if x["shift"] == s_}) for s_ in SHIFTS}
        rep.check("G5: hot lot fitted on all shifts; S1/S2 use it to >= Nov 19; last use Nov 24-27",
                  all(h_sh[s_] for s_ in SHIFTS) and max(h_sh["S1"] + h_sh["S2"]) >= "2026-11-19"
                  and "2026-11-24" <= max(x["date"] for x in hot201) <= "2026-11-27",
                  "; ".join(f"{s_} {v[0][5:]}..{v[-1][5:]}" for s_, v in h_sh.items() if v))
        seg = [n for n in rows["shift_logbook.csv"] if hot in n["note_text"] and "night shift" in n["note_text"]]
        rep.check("G5: stores note records the night-shift kitting of the hot lot", bool(seg),
                  seg[0]["date"] + " " + seg[0]["note_text"] if seg else "")
        m202h = defaultdict(int)
        m201h = defaultdict(int)
        for x in runs:
            if x["material_lot_id"] == hot:
                (m202h if x["machine_id"] == "M202" else m201h)[x["shift"]] += int(x["produced_units"] if x["machine_id"] == "M202" else x["good_units"])
        rep.check("G5: M202 hot-lot units <= M201 hot-lot good units on every shift",
                  all(m202h[s_] <= m201h[s_] for s_ in SHIFTS), ", ".join(f"{s_} {m202h[s_]}/{m201h[s_]}" for s_ in SHIFTS))
        # G7: relief operators on M202 in the current window
        m202c = {(x["date"], x["shift"]): x["operator_id"] for x in cur202}
        reg = {"S1": "OP-204", "S2": "OP-205", "S3": "OP-207"}
        rel = sum(1 for (d, s_), o in m202c.items() if o != reg[s_])
        hot_rel = sorted({(x["date"], x["operator_id"]) for x in hot_r if x["shift"] == "S3" and x["operator_id"] != "OP-207"})
        rep.check("G7: M202 current-window relief share 5-20%, >= 1 hot-lot S3 shift by a relief operator",
                  0.05 <= rel / len(m202c) <= 0.20 and hot_rel, f"{rel}/{len(m202c)} shifts; hot-lot S3 relief {hot_rel}")
        hydro = [q for q in rows["quality_rejects.csv"] if q["defect_code"] == "HYDRO_LEAK"]
        hl_mix = sum(int(q["reject_units"]) for q in hydro if runmap[q["run_id"]]["material_lot_id"] == hot)
        rep.info("HYDRO_LEAK share of hot-lot rejects", f"{hl_mix / max(1, sum(int(x['scrap_units']) for x in hot_r)):.0%}")
    # F5 and N1
    def perf(m, rng):
        return float(k(agg(win(rng, machine_id=m)))["P"])

    post = (date(2026, 11, 11), date(2026, 11, 29))
    p302 = (perf("M302", BASE), perf("M302", CUR), perf("M302", post))
    rep.check("F5: M302 performance full-window drop ~4 pp, post-onset ~6 pp",
              0.03 <= p302[0] - p302[1] <= 0.05 and 0.05 <= p302[0] - p302[2] <= 0.07,
              f"{p302[0]:.2%} -> {p302[1]:.2%} full ({(p302[1] - p302[0]) * 100:+.2f}pp), post-onset {p302[2]:.2%} "
              f"({(p302[2] - p302[0]) * 100:+.2f}pp)")
    m302_rows = {w: [r for r in runs if r["machine_id"] == "M302" and in_(d_(r["date"]), rng)] for w, rng in (("b", BASE), ("c", CUR))}
    a302 = {w: float(k(agg(win(rng, machine_id="M302")))["A"]) for w, rng in (("b", BASE), ("c", CUR))}
    s302 = {w: float(k(agg(win(rng, machine_id="M302")))["scrap"]) for w, rng in (("b", BASE), ("c", CUR))}
    ss302 = {w: sum(int(r["short_stop_count"]) for r in v) / sum(int(r["run_min"]) for r in v) * 420 for w, v in m302_rows.items()}
    rep.check("F5: M302 availability, scrap and short stops unchanged",
              abs(a302["c"] - a302["b"]) < 0.01 and abs(s302["c"] - s302["b"]) < 0.0015 and abs(ss302["c"] / ss302["b"] - 1) < 0.1,
              f"A {a302['b']:.2%}->{a302['c']:.2%}, scrap {s302['b']:.2%}->{s302['c']:.2%}, short stops/420min {ss302['b']:.2f}->{ss302['c']:.2f}")
    wo302 = [w for w in wos.values() if w["machine_id"] == "M302" and in_(t_(w["created_ts"]).date(), (date(2026, 11, 2), date(2026, 11, 29))) and w["wo_type"] != "PM"]
    rep.info("M302 non-PM work orders in current window", str(len(wo302)))
    m301 = {x: (float(k(agg(win(BASE, machine_id="M301")))[x]), float(k(agg(win(CUR, machine_id="M301")))[x])) for x in ("A", "P", "Q", "OEE")}
    m301_s = (float(k(agg(win(BASE, machine_id="M301")))["scrap"]), float(k(agg(win(CUR, machine_id="M301")))["scrap"]))
    rep.check("N1: M301 stationary (A, P, OEE within 1.5 pp; scrap within 0.25 pp)",
              all(abs(b - a) < 0.015 for x, (a, b) in m301.items()) and abs(m301_s[1] - m301_s[0]) < 0.0025,
              ", ".join(f"{x} {a:.2%}->{b:.2%}" for x, (a, b) in m301.items()) + f", scrap {m301_s[0]:.2%}->{m301_s[1]:.2%}")
    # ---------------------------------------------------------------- validation round 1 generator fixes
    a102b = float(k(agg(win(BASE, machine_id="M102")))["A"])
    rep.check("F2: M102 baseline availability 91-92%", 0.91 <= a102b <= 0.92, f"{a102b:.3%}")
    bands = {"VB-STD": (0.36, 0.38), "VB-MED": (0.23, 0.25), "VB-HPX": (0.39, 0.40)}
    rep.check("F1: current L1 run-time shares STD 36-38%, MED 23-25%, HPX 39-40%",
              all(lo <= share[s][1] <= hi for s, (lo, hi) in bands.items()),
              ", ".join(f"{s} {share[s][1]:.2%}" for s in L1SKU))
    daily = defaultdict(lambda: [0, 0])
    for r in runs:
        if r["line_id"] == "L1":
            daily[r["date"]][0] += int(r["run_min"])
            daily[r["date"]][1] += int(r["run_min"]) if r["sku_id"] == "VB-HPX" else 0
    ser = [(d, v[1] / v[0]) for d, v in sorted(daily.items())]
    best = None
    for i in range(3, len(ser) - 2):
        if ser[i][0] < "2026-09-21":
            continue
        xa, xb = [v for _, v in ser[:i]], [v for _, v in ser[i:]]
        ma, mb = sum(xa) / len(xa), sum(xb) / len(xb)
        sse = sum((x - ma) ** 2 for x in xa) + sum((x - mb) ** 2 for x in xb)
        if best is None or sse < best[0]:
            best = (sse, ser[i][0])
    rep.check("F1: mix change point (daily VB-HPX share of L1 run time) on Nov 3-6", "2026-11-03" <= best[1] <= "2026-11-06", best[1])
    cool = defaultdict(lambda: [0, set()])
    for e in events:
        if e["machine_id"] == "M102" and e["reason_code"] == "DT-COOL":
            dd = runmap[e["run_id"]]["date"]
            cool[dd][0] += int(e["duration_min"])
            cool[dd][1].add(e["incident_id"])
    early = [d for d in sorted(wd) if "2026-11-12" <= d <= "2026-11-19"]
    late = [d for d in sorted(wd) if d > "2026-11-19"]
    em, lm_ = (sum(cool[d][0] for d in x) / len(x) for x in (early, late))
    ei, li = (sum(len(cool[d][1]) for d in x) / len(x) for x in (early, late))
    rep.check("F2: DT-COOL progressive (minutes and incidents per workday rise, Nov 12-19 vs Nov 20-29)",
              lm_ > em and li > ei, f"min/day {em:.1f} -> {lm_:.1f}; incidents/day {ei:.2f} -> {li:.2f}")
    first_cool = min((runmap[e["run_id"]]["date"] for e in events if e["machine_id"] == "M102" and e["reason_code"] == "DT-COOL"
                      and runmap[e["run_id"]]["date"] >= "2026-11-02"), default=None)
    rep.check("F2: first M102 DT-COOL stop on or after Nov 2 is on Nov 12", first_cool == "2026-11-12", str(first_cool))
    cal = [w for w in wos.values() if w["machine_id"] == "M202" and w["wo_type"] == "CAL"
           and "2026-11-09" <= w["created_ts"][:10] <= "2026-11-16"]
    rep.check("F4 decoy: closed, passed M202 CAL work order created Nov 9-16",
              any(w["status"] == "closed" and w["closed_ts"] and "pass" in w["description"] for w in cal),
              ", ".join(f"{w['work_order_id']} {w['created_ts']} -> {w['closed_ts']}" for w in cal))
    pre5 = (date(2026, 11, 2), date(2026, 11, 10))
    a302p = float(k(agg(win(post, machine_id="M302")))["A"])
    p302pre = perf("M302", pre5)
    rep.check("F5: M302 availability baseline vs post-onset (Nov 11-29) within 1.5 pp",
              abs(a302p - a302["b"]) < 0.015, f"{a302['b']:.3%} -> {a302p:.3%}")
    rep.check("F5: M302 performance Nov 2-10 within 1.5 pp of baseline", abs(p302pre - p302[0]) < 0.015,
              f"{p302[0]:.3%} -> {p302pre:.3%}")
    wo302p = [w["work_order_id"] for w in wos.values() if w["machine_id"] == "M302" and w["wo_type"] != "PM"
              and w["created_ts"][:10] >= "2026-11-11"]
    rep.check("F5: no non-PM M302 work order created from Nov 11", not wo302p, ",".join(wo302p))

    # note templates (spec 6.3 / A10): inside planted scopes only templates that also occur outside them
    def template_of(text):
        t = re.sub(r"\d{4}-\d{2}-\d{2}(T\d{2}:\d{2})?", "<DATE>", text)
        t = re.sub(r"\b\d{1,2}:\d{2}\b", "<TIME>", t)
        t = re.sub(r"\b[A-Z][A-Z0-9]*(-[A-Z0-9]+)*-?\d+[A-Z0-9-]*\b", "<ID>", t)
        t = re.sub(r"\d+(\.\d+)?", "<N>", t)
        return re.sub(r"\s+", " ", t).strip()

    def scope(m, line, d):
        cur = "2026-11-02" <= d <= "2026-11-29"
        if m:
            return ((m in ("M101", "M102") and cur) or (m == "M201" and "2026-11-12" <= d <= "2026-11-19")
                    or (m == "M202" and "2026-11-11" <= d <= "2026-11-29") or (m == "M302" and d >= "2026-11-11"))
        return (line == "L1" and cur) or (line == "L2" and "2026-11-12" <= d <= "2026-11-29") or (line == "L3" and d >= "2026-11-11")

    allnotes = [(n["note_text"], n["machine_id"], n["line_id"], n["date"]) for n in rows["shift_logbook.csv"]]
    allnotes += [(e["note"], e["machine_id"], None, runmap[e["run_id"]]["date"]) for e in events if e["note"]]
    tin, tout = defaultdict(int), set()
    for text, m, line, d in allnotes:
        if scope(m, line, d):
            tin[template_of(text)] += 1
        else:
            tout.add(template_of(text))
    only_in = sorted(t for t in tin if t not in tout)
    allow = [t for t in only_in if "new insert grade" in t and tin[t] == 1]
    rep.check("A10: every note template used in planted scopes also occurs outside (one-off tooling note allowed)",
              len(only_in) == len(allow) <= 1, f"{len(tin)} inside templates; inside-only: {only_in}")
    wk_days = defaultdict(list)
    for d in wd:
        wk_days[d_(d).isocalendar()[1]].append(d)
    mw_cnt = defaultdict(int)
    for n in rows["shift_logbook.csv"]:
        if n["machine_id"]:
            mw_cnt[(n["machine_id"], d_(n["date"]).isocalendar()[1])] += 1
    pl_wk = {(m, w) for m in machines for w, ds in wk_days.items() if any(scope(m, None, d) for d in ds)}
    bmax = max(mw_cnt.get((m, w), 0) for m in machines for w in wk_days if (m, w) not in pl_wk)
    over = {f"{m}-w{w}": mw_cnt.get((m, w), 0) for m, w in sorted(pl_wk) if mw_cnt.get((m, w), 0) > bmax}
    rep.check("A10: notes per machine-week touching a planted scope <= background maximum", not over,
              f"background max {bmax}; above: {over}")

    # ---------------------------------------------------------------- hard targets vs CSVs
    if truth:
        mism = 0
        for row in dt["hard_targets"]["l1_machine_sku_window"]:
            rng = BASE if row["window"] == "baseline" else CUR
            a = agg(l1(rng, machine_id=row["machine_id"], sku_id=row["sku_id"]))
            mism += (a["pl"], a["rm"], a["pr"], a["sc"]) != (row["planned_busy_min"], row["run_min"], row["produced_units"], row["scrap_units"])
        for row in dt["hard_targets"]["l1_baseline_halves"]:
            rng = H1 if row["half"] == "H1" else H2
            a = agg(l1(rng, machine_id=row["machine_id"], sku_id=row["sku_id"]))
            mism += (a["pl"], a["rm"], a["pr"], a["sc"]) != (row["planned_busy_min"], row["run_min"], row["produced_units"], row["scrap_units"])
        f4t = dt["hard_targets"]["f4_hot_lot_m202"]
        for s in SHIFTS:
            lst = [x for x in runs if x["machine_id"] == "M202" and x["material_lot_id"] == f4t["hot_lot_id"] and x["shift"] == s]
            mism += (sum(int(x["produced_units"]) for x in lst), sum(int(x["scrap_units"]) for x in lst)) != \
                (f4t["by_shift"][s]["tested_units"], f4t["by_shift"][s]["reject_units"])
        rep.check("hard targets in design_targets.json reproduced exactly from the CSVs", mism == 0, f"{mism} mismatches")
        vals = [v for row in dt["hard_targets"]["l1_machine_sku_window"] + dt["hard_targets"]["l1_baseline_halves"]
                for kk, v in row.items() if isinstance(v, int)]
        # G11: hard integers take their natural values; the share of multiples of 10 is consistent with ~10%
        n10 = sum(1 for v in vals if v % 10 == 0)
        nv = len(vals)
        pmf = [math.comb(nv, i) * 0.1 ** i * 0.9 ** (nv - i) for i in range(nv + 1)]
        p_two = min(1.0, 2 * min(sum(pmf[:n10 + 1]), sum(pmf[n10:])))
        rep.check("G11: multiples of 10 among L1 hard integers consistent with 10% (binomial two-sided p >= 0.01)",
                  p_two >= 0.01, f"{n10} of {nv}, p={p_two:.3f}")
        # enum exclusivity (values must also occur outside planted facts)
        f2ids = set(dt["entities"]["f2_event_ids"])
        excl = []
        if not any(e["reason_code"] == "DT-COOL" and e["event_id"] not in f2ids for e in events):
            excl.append("DT-COOL")
        if not any(e["reason_code"] == "MAT-WAIT" and e["event_id"] not in f3_ids for e in events):
            excl.append("MAT-WAIT")
        if not any(l["incoming_qc"] == "conditional" and l["material_lot_id"] != hot for l in lots.values()):
            excl.append("conditional")
        alt = lots[hot]["supplier_id"]
        if not any(l["supplier_id"] == alt and l["material_lot_id"] != hot for l in lots.values()):
            excl.append("alternate supplier")
        tender_ids = {o["order_id"] for o in dt["entities"]["tender_orders"]}
        if not any(o["customer_region"] == "nordic" and o["order_id"] not in tender_ids for o in orders.values()):
            excl.append("nordic")
        if not any(o["customer_id"] == dt["entities"]["tender_customer"] and o["order_id"] not in tender_ids for o in orders.values()):
            excl.append("tender customer")
        imp_ids = set(dt["entities"]["tooling_improvement_work_orders"])
        if not any(w["wo_type"] == "IMP" and w["work_order_id"] not in imp_ids for w in wos.values()):
            excl.append("IMP")
        if not any(w["status"] == "open" and w["work_order_id"] != dt["entities"]["f2_corrective_work_order"] for w in wos.values()):
            excl.append("open")
        if not any(q["defect_code"] == "HYDRO_LEAK" and runmap[q["run_id"]]["material_lot_id"] != hot for q in rows["quality_rejects.csv"]):
            excl.append("HYDRO_LEAK")
        rep.check("A10: enum exclusivity (planted values also occur elsewhere)", not excl, ",".join(excl))
        # note density
        dens = defaultdict(int)
        for n in rows["shift_logbook.csv"]:
            if n["machine_id"]:
                dens[(n["machine_id"], d_(n["date"]).isocalendar()[1])] += 1
        planted = {("M102", w) for w in (46, 47, 48)} | {("M201", 47)} | {("M202", w) for w in (47, 48)} | {("M302", w) for w in (46, 47, 48)}
        weeks = sorted({d_(d).isocalendar()[1] for d in wd})
        bgv = [dens.get((m, w), 0) for m in machines for w in weeks if (m, w) not in planted and w < 45]
        pv = {f"{m}-w{w}": dens.get((m, w), 0) for m, w in sorted(planted)}
        rep.check("A10: logbook notes per machine-week in planted periods within background range",
                  all(min(bgv) <= v <= max(bgv) for v in pv.values()),
                  f"background {min(bgv)}-{max(bgv)}; planted " + ", ".join(f"{a} {b}" for a, b in pv.items()))
    # G8, G9, G12: dictionary neutrality, text polish, tender orders
    dic_low = dic.lower()
    rep.check("G8: dictionary has no statement that M302 cannot stop M301; seal kit per product family stated",
              "does not stop" not in dic_low and "decouple m301 and m302" in dic_low and "sk-162" in dic_low)
    allt = [n["note_text"] for n in rows["shift_logbook.csv"]] + [e["note"] for e in events] + [w["description"] for w in wos.values()]
    rep.check("G9: no doubled 'WO WO-' and no 'turret' in free text", not [t for t in allt if "WO WO-" in t or "turret" in t.lower()])
    mism = []
    for e in events:
        w = wos.get(e["work_order_id"])
        if e["note"] and w and w["wo_type"] == "CM" and e["reason_code"].startswith("DT-") and "repeated coolant" not in w["description"]:
            short = e["note"].split()[0:2]
            if not any(word in w["description"] for word in short):
                mism.append(f"{e['event_id']} '{e['note']}' vs {w['work_order_id']} '{w['description']}'")
    rep.check("G9: downtime notes linked to a CM work order name the same sub-fault", not mism, "; ".join(mism[:3]))
    if effects:
        f2o = [w for w in wos.values() if w["machine_id"] == "M102" and w["wo_type"] == "CM" and w["status"] == "open"
               and w["created_ts"].startswith("2026-11-19")]
        obs = [n for n in rows["shift_logbook.csv"] if f2o and f2o[0]["work_order_id"] in n["note_text"] and "ETA" in n["note_text"]]
        rep.check("G9: observational note (parts on order, ETA) on the open M102 coolant WO", bool(obs),
                  obs[0]["date"] + " " + obs[0]["note_text"] if obs else "")
        hpx = sorted(int(o["ordered_units"]) for o in orders.values() if o["sku_id"] == "VB-HPX")
        med = hpx[len(hpx) // 2]
        tend = [o for o in orders.values() if o["sku_id"] == "VB-HPX" and o["customer_region"] == "nordic"
                and "2026-10-08" <= o["order_date"] <= "2026-10-22" and int(o["ordered_units"]) >= 1.5 * med]
        rep.check("G12: Nordic VB-HPX tender orders (>= 2, large) placed mid-October", len(tend) >= 2,
                  ", ".join(f"{o['order_id']} {o['order_date']} {o['ordered_units']}" for o in tend) + f" (median HPX order {med})")
    return rep.show()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("--null", action="store_true")
    ap.add_argument("--truth", default=None)
    a = ap.parse_args()
    ok = run(Path(a.folder), effects=not a.null, truth=a.truth)
    raise SystemExit(0 if ok else 1)
