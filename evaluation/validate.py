"""Validation of the Kaspia synthetic dataset against the spec (04 + binding amendments 06).

Runs the independent oracle on the dataset and on the null twin, then checks:
  1. identities and foreign keys (spec §3, A1, A6, A7);
  2. oracle vs design-target agreement for the A2 hard quantities (reads design_targets.json only here);
  3. planted-claim assertions (spec §2 as amended) and null checks (N1-N3, A4 thresholds);
  4. leakage and anti-tell audits (spec §6 as amended by A9/A10).
Prints a pass/fail table, writes evaluation/kaspia_v1/ground_truth.json, exits 1 on any FAIL.

Severity: a [hard] requirement that fails is FAIL; a [soft] (approximate) target that misses is WARN.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
import os
import re
import sys
from datetime import date, datetime, timedelta
from fractions import Fraction

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
_spec = importlib.util.spec_from_file_location("oracle", os.path.join(HERE, "oracle.py"))
oracle = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(oracle)

DEFAULT_DATA = os.path.join(ROOT, "data", "synthetic", "kaspia_v1")
DEFAULT_NULL = os.path.join(HERE, "null_twin", "kaspia_v1_null")
OUT_DIR = os.path.join(HERE, "kaspia_v1")
DESIGN_TARGETS = os.path.join(OUT_DIR, "design_targets.json")
RUBRIC = os.path.join(OUT_DIR, "rubric.json")

M101, M102, M201, M202, M301, M302 = "M101", "M102", "M201", "M202", "M301", "M302"
DT_COOL, MAT_WAIT, HYDRO_LEAK, OP_207 = "DT-COOL", "MAT-WAIT", "HYDRO_LEAK", "OP-207"
SHIFT_IDX = {"S1": 0, "S2": 1, "S3": 2}
EXPECTED_FILES = set(oracle.FILES)
NULLABLE = {
    "machines": {"upstream_machine_id"},
    "downtime_events": {"work_order_id", "note"},
    "maintenance_work_orders": {"closed_ts"},
    "shift_logbook": {"machine_id"},
}
PKS = {
    "machines": ("machine_id",), "products": ("sku_id",), "routings": ("machine_id", "sku_id"),
    "operators": ("operator_id",), "calendar": ("date",), "production_runs": ("run_id",),
    "downtime_events": ("event_id",), "planned_stops": ("stop_id",), "quality_rejects": ("run_id", "defect_code"),
    "maintenance_work_orders": ("work_order_id",), "production_orders": ("order_id",),
    "material_receipts": ("material_lot_id",), "shift_logbook": ("log_id",),
}
A4 = {"rel": Fraction(3, 100), "pp": Fraction(3, 2), "scrap_pp": Fraction(1, 4), "scrap_z": 2.0}


# --- Reporting -------------------------------------------------------------------------------
class Report:
    def __init__(self):
        self.rows = []

    def add(self, section, name, status, actual="", expected=""):
        self.rows.append({"section": section, "check": name, "status": status,
                          "actual": str(actual), "expected": str(expected)})

    def check(self, section, name, ok, actual="", expected="", hard=True):
        self.add(section, name, "PASS" if ok else ("FAIL" if hard else "WARN"), actual, expected)
        return ok

    def counts(self):
        c = {}
        for r in self.rows:
            c[r["status"]] = c.get(r["status"], 0) + 1
        return c

    def print(self):
        w1 = max(len(r["section"]) for r in self.rows)
        w2 = min(64, max(len(r["check"]) for r in self.rows))
        print(f"{'SECTION':<{w1}}  {'CHECK':<{w2}}  STATUS  ACTUAL | EXPECTED")
        for r in self.rows:
            a = r["actual"] if len(r["actual"]) < 160 else r["actual"][:157] + "..."
            print(f"{r['section']:<{w1}}  {r['check'][:w2]:<{w2}}  {r['status']:<6}  {a} | {r['expected']}")
        print("SUMMARY:", ", ".join(f"{k}={v}" for k, v in sorted(self.counts().items())))


def pct(x, nd=3):
    return "None" if x is None else f"{float(x) * 100:.{nd}f}%"


def fnum(x, nd=4):
    return "None" if x is None else f"{float(x):.{nd}f}"


# --- Helpers on oracle output ------------------------------------------------------------------
def fx(d):
    if d is None:
        return None
    if isinstance(d, dict):
        if "exact" in d:
            return Fraction(d["exact"])
        return Fraction(d["value"]) if d.get("value") is not None else None
    return Fraction(d)


def K(M, w, lvl, key, kpi):
    g = M["kpis"].get(w, {}).get(lvl, {}).get(key)
    return fx(g["kpis"][kpi]) if g else None


def S(M, w, lvl, key, s):
    g = M["kpis"].get(w, {}).get(lvl, {}).get(key)
    if not g:
        return None
    v = g["sums"][s]
    return fx(v) if isinstance(v, dict) else v


def material(e) -> list[str]:
    """A4 materiality on one comparison entry; returns the reasons it is material."""
    out = []
    for k in ("units_per_run_hour", "good_per_planned_hour"):
        v = fx(e.get(k + "_rel_change"))
        if v is not None and abs(v) >= A4["rel"]:
            out.append(f"{k} {float(v)*100:+.2f}%")
    for k in ("oee", "availability", "performance"):
        v = fx(e.get(k + "_delta_pp"))
        if v is not None and abs(v) >= A4["pp"]:
            out.append(f"{k} {float(v):+.2f}pp")
    v = fx(e.get("scrap_rate_delta_pp"))
    z = float(e["scrap_rate_z"]) if e.get("scrap_rate_z") is not None else 0.0
    if v is not None and abs(v) >= A4["scrap_pp"] and abs(z) >= A4["scrap_z"]:
        out.append(f"scrap {float(v):+.3f}pp z={z:+.2f}")
    return out


def poisson_z(n0, t0, n1, t1):
    """Conditional binomial z for a rate change: n1 ~ Bin(n0+n1, t1/(t0+t1)) under H0."""
    n = n0 + n1
    if n == 0 or t0 == 0 or t1 == 0:
        return 0.0
    p = float(t1) / float(t0 + t1)
    return (n1 - n * p) / math.sqrt(n * p * (1 - p))


def binom_two_sided(k, n, p):
    if n == 0:
        return 1.0
    if p <= 0 or p >= 1:
        return 1.0 if (k == 0 and p <= 0) or (k == n and p >= 1) else 0.0

    def lpmf(i):
        return math.lgamma(n + 1) - math.lgamma(i + 1) - math.lgamma(n - i + 1) + i * math.log(p) + (n - i) * math.log(1 - p)
    lk = lpmf(k)
    return min(1.0, sum(math.exp(lpmf(i)) for i in range(n + 1) if lpmf(i) <= lk + 1e-9))


def binom_upper(k, n, p):
    """P(X >= k)."""
    return sum(math.exp(math.lgamma(n + 1) - math.lgamma(i + 1) - math.lgamma(n - i + 1) + i * math.log(p) + (n - i) * math.log(1 - p))
               for i in range(k, n + 1)) if 0 < p < 1 else (1.0 if k <= 0 else 0.0)


def gammaincc(a, x):
    """Regularised upper incomplete gamma Q(a, x) (Numerical Recipes)."""
    if x <= 0:
        return 1.0
    if x < a + 1:
        ap, s, d = a, 1.0 / a, 1.0 / a
        for _ in range(500):
            ap += 1
            d *= x / ap
            s += d
            if abs(d) < abs(s) * 1e-14:
                break
        return 1.0 - s * math.exp(-x + a * math.log(x) - math.lgamma(a))
    b, c, d = x + 1 - a, 1e300, 1 / (x + 1 - a)
    h = d
    for i in range(1, 500):
        an = -i * (i - a)
        b += 2
        d = an * d + b
        d = 1e-300 if abs(d) < 1e-300 else d
        c = b + an / c
        c = 1e-300 if abs(c) < 1e-300 else c
        d = 1 / d
        h *= d * c
        if abs(d * c - 1) < 1e-14:
            break
    return math.exp(-x + a * math.log(x) - math.lgamma(a)) * h


def _betacf(a, b, x):
    """Continued fraction for the incomplete beta function (modified Lentz; Numerical Recipes betacf)."""
    tiny = 1e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    d = tiny if abs(d) < tiny else d
    d = 1.0 / d
    h = d
    for m in range(1, 1000):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        d = tiny if abs(d) < tiny else d
        c = 1.0 + aa / c
        c = tiny if abs(c) < tiny else c
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        d = tiny if abs(d) < tiny else d
        c = 1.0 + aa / c
        c = tiny if abs(c) < tiny else c
        d = 1.0 / d
        de = d * c
        h *= de
        if abs(de - 1.0) < 1e-15:
            break
    return h


def betainc_reg(a, b, x):
    """Regularised incomplete beta I_x(a, b), standard library only."""
    if a <= 0 or b <= 0:
        raise ValueError("a and b must be positive")
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    lbt = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log1p(-x)
    if x < (a + 1) / (a + b + 2):
        return math.exp(lbt) * _betacf(a, b, x) / a
    return 1.0 - math.exp(lbt) * _betacf(b, a, 1.0 - x) / b


def f_cdf(x, d1, d2):
    """CDF of the F(d1, d2) distribution: I_{d1 x / (d1 x + d2)}(d1/2, d2/2)."""
    if x <= 0:
        return 0.0
    if math.isinf(x):
        return 1.0
    return betainc_reg(d1 / 2.0, d2 / 2.0, d1 * x / (d1 * x + d2))


def variance_ratio_test(var_a, n_a, var_b, n_b, alternative="two-sided"):
    """F-test of H0: var_a == var_b with F = var_a / var_b on (n_a - 1, n_b - 1) df.
    alternative: 'two-sided' (p = 2 min(CDF, 1 - CDF)) or 'less' (too smooth: p = P(F <= observed)).
    Returns (F, p)."""
    if n_a < 2 or n_b < 2 or var_b <= 0:
        raise ValueError("need n >= 2 in both samples and var_b > 0")
    F = var_a / var_b
    cdf = f_cdf(F, n_a - 1, n_b - 1)
    if alternative == "less":
        return F, cdf
    if alternative == "two-sided":
        return F, min(1.0, 2.0 * min(cdf, 1.0 - cdf))
    raise ValueError(f"unknown alternative {alternative!r}")


def chi2_homogeneity(table: dict) -> tuple[float, int, float]:
    """table: {group: (successes, n)}. Returns (chi2, dof, p)."""
    groups = [(k, s, n) for k, (s, n) in table.items() if n > 0]
    S_ = sum(s for _, s, _ in groups)
    N_ = sum(n for _, _, n in groups)
    if N_ == 0 or S_ in (0, N_) or len(groups) < 2:
        return 0.0, max(0, len(groups) - 1), 1.0
    p = S_ / N_
    chi = 0.0
    for _, s, n in groups:
        e1, e0 = n * p, n * (1 - p)
        chi += (s - e1) ** 2 / e1 + ((n - s) - e0) ** 2 / e0
    dof = len(groups) - 1
    return chi, dof, gammaincc(dof / 2, chi / 2)


# --- Post-build (round 2) helpers: V3 thresholds, V6 conservation and stock --------------------
THRESHOLDS = ("units_per_run_hour_rel", "good_per_planned_hour_rel", "oee_pp", "availability_pp", "performance_pp",
              "scrap_pp_and_z")


def threshold_flags(e) -> dict:
    """A4 materiality per threshold on one comparison entry (same rule as material(), split by threshold)."""
    out = {}
    for k in ("units_per_run_hour", "good_per_planned_hour"):
        v = fx(e.get(k + "_rel_change"))
        out[k + "_rel"] = v is not None and abs(v) >= A4["rel"]
    for k in ("oee", "availability", "performance"):
        v = fx(e.get(k + "_delta_pp"))
        out[k + "_pp"] = v is not None and abs(v) >= A4["pp"]
    v = fx(e.get("scrap_rate_delta_pp"))
    z = float(e["scrap_rate_z"]) if e.get("scrap_rate_z") is not None else 0.0
    out["scrap_pp_and_z"] = v is not None and abs(v) >= A4["scrap_pp"] and abs(z) >= A4["scrap_z"]
    return out


# --- R3-1: null-calibrated materiality thresholds ---------------------------------------------------
CAL_KPIS = {  # calibrated KPI -> (comparison field, kind, A4 floor in the field's units)
    "units_per_run_hour_rel": ("units_per_run_hour_rel_change", "rel", A4["rel"]),
    "good_per_planned_hour_rel": ("good_per_planned_hour_rel_change", "rel", A4["rel"]),
    "oee_pp": ("oee_delta_pp", "pp", A4["pp"]),
    "availability_pp": ("availability_delta_pp", "pp", A4["pp"]),
    "performance_pp": ("performance_delta_pp", "pp", A4["pp"]),
    "scrap_pp": ("scrap_rate_delta_pp", "pp", A4["scrap_pp"]),
}
CAL_LEVELS = ("line", "machine", "sku", "machine_sku")
CAL_COMPARISONS = ("baseline_vs_current", "h1_vs_h2")
CAL_Q = 0.99
CAL_SEEDS = list(range(1001, 1021))
EVAL_SEEDS = list(range(2001, 2021))
CAL = {}  # filled from rubric.json materiality_calibrated (level -> kpi -> threshold)


def calibrate_thresholds(comparisons_per_seed: list, q: float = CAL_Q) -> dict:
    """R3-1: threshold(kpi, level) = max(A4 threshold, empirical q-quantile of |delta| pooled over every entity at
    that level, both null comparisons (baseline vs current, baseline halves) and every calibration seed).
    comparisons_per_seed: [oracle 'comparisons' dict per seed]. Quantile = order statistic x_(ceil(q n)).
    Returns {level: {kpi: {"threshold", "q", "n", "a4", "binding"}}} (thresholds as floats in the field's units:
    relative change as a fraction, pp in percentage points)."""
    out = {}
    for lvl in CAL_LEVELS:
        out[lvl] = {}
        for kpi, (field, _, floor) in CAL_KPIS.items():
            xs = []
            for comps in comparisons_per_seed:
                for cname in CAL_COMPARISONS:
                    for k, e in comps[cname].items():
                        if k.split(":")[0] == lvl:
                            v = fx(e.get(field))
                            if v is not None:
                                xs.append(abs(float(v)))
            qv = empirical_quantile(xs, q) if xs else None
            thr = max(float(floor), qv) if qv is not None else float(floor)
            out[lvl][kpi] = {"threshold": round(thr, 6), "q": None if qv is None else round(qv, 6), "n": len(xs),
                             "a4": float(floor), "binding": "null_q" if qv is not None and qv > float(floor) else "A4"}
    return out


def cal_threshold(level: str, kpi: str) -> float:
    c = CAL.get(level, {}).get(kpi)  # CAL holds rubric.json materiality_calibrated/thresholds: level -> kpi -> float
    return float(c) if c is not None else float(CAL_KPIS[kpi][2])


def cal_flags(e, level: str) -> dict:
    """Materiality per calibrated threshold (scrap keeps |z| >= 2). Keys match THRESHOLDS."""
    out = {}
    for kpi, (field, _, _) in CAL_KPIS.items():
        v = fx(e.get(field))
        hit = v is not None and abs(float(v)) >= cal_threshold(level, kpi)
        if kpi == "scrap_pp":
            z = float(e["scrap_rate_z"]) if e.get("scrap_rate_z") is not None else 0.0
            out["scrap_pp_and_z"] = hit and abs(z) >= A4["scrap_z"]
        else:
            out[kpi] = hit
    return out


def material_cal(e, level: str) -> list[str]:
    return [k for k, b in cal_flags(e, level).items() if b]


def false_alarm_summary(per_seed: dict) -> dict:
    """per_seed: {seed: {test_key: {threshold: bool}}}. Returns per-threshold and overall false-alarm rates, both
    per test (seed x comparison x entity) and per seed (share of seeds with at least one flag)."""
    k = len(per_seed)
    n_tests = sum(len(t) for t in per_seed.values())
    out = {"seeds": k, "tests_per_seed": (n_tests // k) if k else 0, "tests_total": n_tests, "per_threshold": {}}
    for th in THRESHOLDS:
        flagged = sum(1 for t in per_seed.values() for f in t.values() if f.get(th))
        seeds = sum(1 for t in per_seed.values() if any(f.get(th) for f in t.values()))
        out["per_threshold"][th] = {"flagged_tests": flagged, "test_rate": flagged / n_tests if n_tests else None,
                                    "seeds_with_flag": seeds, "seed_rate": seeds / k if k else None}
    any_tests = sum(1 for t in per_seed.values() for f in t.values() if any(f.values()))
    any_seeds = sum(1 for t in per_seed.values() if any(any(f.values()) for f in t.values()))
    out["overall"] = {"flagged_tests": any_tests, "test_rate": any_tests / n_tests if n_tests else None,
                      "seeds_with_flag": any_seeds, "seed_rate": any_seeds / k if k else None}
    out["flags"] = {str(s): sorted(f"{tk}:{th}" for tk, f in t.items() for th, b in f.items() if b) for s, t in per_seed.items()}
    out["flagged_tests_by_seed"] = {str(s): sum(1 for f in t.values() if any(f.values())) for s, t in per_seed.items()}
    kt = n_tests * len(THRESHOLDS)
    kf = sum(v["flagged_tests"] for v in out["per_threshold"].values())
    out["per_kpi_test"] = {"kpi_tests_total": kt, "flagged": kf, "rate": kf / kt if kt else None,
                           "definition": "one KPI threshold on one entity x comparison x seed"}
    return out


def empirical_quantile(xs: list, q: float):
    """Order statistic x_(ceil(q n)) of the sample (no interpolation)."""
    ys = sorted(xs)
    return ys[max(0, math.ceil(q * len(ys)) - 1)] if ys else None


def wip_series(inflow: dict, outflow: dict, opening: int = 0) -> list:
    """Buffer content at every shift end. inflow/outflow: {(date, shift_idx): units}. Returns [(key, wip)] in time
    order, wip = opening + cumulative inflow - cumulative outflow (V6)."""
    wip, out = opening, []
    for k in sorted(set(inflow) | set(outflow)):
        wip += inflow.get(k, 0) - outflow.get(k, 0)
        out.append((k, wip))
    return out


def wip_violations(series: list, capacity=None) -> dict:
    """V6 bounds on a wip_series: never negative (outflow <= inflow + opening) and, if a capacity is given, never above
    it. Returns {min, max, first_negative, first_over}."""
    neg = next(((k, w) for k, w in series if w < 0), None)
    over = next(((k, w) for k, w in series if capacity is not None and w > capacity), None)
    return {"min": min((w for _, w in series), default=0), "max": max((w for _, w in series), default=0),
            "first_negative": neg, "first_over": over}


def on_hand_at_shift_start(receipts: list, usage: list, at: tuple, material: str) -> tuple[int, dict]:
    """V6 seal-kit stock at the start of shift `at` = (date, shift_idx), by lot.
    receipts: [{lot, material, received_date, qty}] (rejected lots already excluded by the caller).
    usage: [((date, shift_idx), lot, units)] = units fitted at the consuming machine.
    A lot counts as on hand if received before the shift's date, or received that same date and already used in an
    earlier shift of that date (receipt time of day is not recorded). Usage counts strictly before the shift.
    Returns (total on hand, {lot: on hand})."""
    d = at[0]
    used: dict = {}
    seen_same_day: set = set()
    for k, lot, u in usage:
        if k < at:
            used[lot] = used.get(lot, 0) + u
            if k[0] == d:
                seen_same_day.add(lot)
    by_lot = {}
    for r in receipts:
        if r["material"] != material:
            continue
        if r["received_date"] < d or (r["received_date"] == d and r["lot"] in seen_same_day):
            by_lot[r["lot"]] = r["qty"] - used.get(r["lot"], 0)
    return sum(by_lot.values()), by_lot


def holm(pvals: dict, alpha: float) -> dict:
    """Holm step-down over a family {key: p}. Returns {key: (holm_adjusted_p, rejected)}; family-wise error <= alpha."""
    items = sorted(pvals.items(), key=lambda kv: kv[1])
    m, out, run_max, stop = len(items), {}, 0.0, False
    for i, (k, p) in enumerate(items):
        run_max = max(run_max, min(1.0, (m - i) * p))
        rej = not stop and p < alpha / (m - i)
        stop = stop or not rej
        out[k] = (run_max, rej)
    return out


_NUM = r"(\d{1,3}(?:,\d{3})+|\d+)"


def parse_buffer_statements(text: str) -> dict:
    """V6: read buffer capacity and opening content statements from DATA_DICTIONARY.md. The L2 and L3 bullets of the
    material-flow section are located by their '**L2.**' / '**L3.**' labels (fallback: paragraphs naming the WIP rack /
    cure rack). Returns {'L2': {'capacity', 'opening', 'text'}, 'L3': {...}} with None where nothing is stated."""
    blocks = {}
    for line_id, fallback in (("L2", r"WIP rack|hydro-test"), ("L3", r"cure rack|cure-rack")):
        m = re.search(r"\*\*" + line_id + r"\.\*\*(.*?)(?=\n\s*-\s*\*\*|\n#|\Z)", text, re.S)
        if m:
            blocks[line_id] = m.group(1)
        else:
            paras = [p for p in re.split(r"\n\s*\n|\n\s*-\s", text) if re.search(fallback, p, re.I)]
            blocks[line_id] = " ".join(paras)
    cap_pats = [
        r"capacity\s*(?:of|is|:|=)?\s*(?:about|approximately|approx\.?|~|up to|at most|of)?\s*" + _NUM,
        r"(?:holds?|hold)\s+(?:up to|at most|a maximum of|no more than|a maximum)\s+" + _NUM,
        _NUM + r"\s+(?:units|parts|assemblies|pieces|pcs)\s+(?:of\s+)?(?:rack\s+|buffer\s+)?capacity",
        r"(?:maximum|max\.?)\s+(?:of\s+)?" + _NUM + r"\s+(?:units|parts|assemblies|pieces|pcs)",
    ]
    open_pats = [
        r"(?:opening|initial|starting)\s+(?:WIP|stock|inventory|content|contents|load|fill|level)[^.\d]{0,60}?" + _NUM,
        _NUM + r"\s+(?:units|parts|assemblies|pieces|pcs)[^.\d]{0,40}?(?:at the start|on <DATE>|at the beginning|at the period start)",
        r"(?:at the start of the period|on <DATE>|at the beginning of the period)[^.\d]{0,60}?" + _NUM,
    ]
    out = {}
    for line_id, b in blocks.items():
        flat = re.sub(r"\d{4}-\d{2}-\d{2}(T\d{2}:\d{2})?", "<DATE>", re.sub(r"\s+", " ", b))
        cap = next((int(m.group(1).replace(",", "")) for p in cap_pats for m in [re.search(p, flat, re.I)] if m), None)
        op = next((int(m.group(1).replace(",", "")) for p in open_pats for m in [re.search(p, flat, re.I)] if m), None)
        out[line_id] = {"capacity": cap, "opening": op, "text": flat.strip()[:400]}
    return out


def ts(s):
    return datetime.strptime(s.strip(), "%Y-%m-%dT%H:%M")


def shift_span(d, sh):
    start = datetime.strptime(d, "%Y-%m-%d") + timedelta(hours=oracle.SHIFT_START_HOUR[sh])
    return start, start + timedelta(hours=8)


# --- 1. Integrity --------------------------------------------------------------------------
def integrity(ds, rep: Report, sec: str, folder: str):
    raw = ds.raw
    missing = [f for f in EXPECTED_FILES if not os.path.exists(os.path.join(folder, f + ".csv"))]
    rep.check(sec, "all 13 CSV files present", not missing, missing or "13/13", "13 files")
    # Headers: no week_num
    wk = [f for f, rows in raw.items() if rows and "week_num" in rows[0]]
    rep.check(sec, "no week_num column", not wk, wk or "none", "none")
    # PK uniqueness and non-null
    dup, nulls = {}, {}
    for f, keys in PKS.items():
        seen = set()
        for r in raw[f]:
            k = tuple(r.get(c, "") for c in keys)
            if k in seen:
                dup[f] = dup.get(f, 0) + 1
            seen.add(k)
            for c, v in r.items():
                if (v is None or v.strip() == "") and c not in NULLABLE.get(f, set()):
                    nulls[f"{f}.{c}"] = nulls.get(f"{f}.{c}", 0) + 1
    rep.check(sec, "primary keys unique (no duplicate rows)", not dup, dup or "0 duplicates", "0")
    rep.check(sec, "no missing values in non-nullable columns", not nulls, nulls or "0", "0")

    machines, products = ds.machines, ds.products
    lines = {m["line_id"] for m in machines.values()}
    ops = {r["operator_id"] for r in raw["operators"]}
    fk = {}

    def bad(k):
        fk[k] = fk.get(k, 0) + 1
    for m in machines.values():
        if m["upstream_machine_id"] and m["upstream_machine_id"] not in machines:
            bad("machines.upstream_machine_id")
    for p in products.values():
        if p["line_id"] not in lines:
            bad("products.line_id")
    for (m, s) in ds.ideal:
        if m not in machines:
            bad("routings.machine_id")
        if s not in products:
            bad("routings.sku_id")
    for r in ds.runs:
        if r["machine_id"] not in machines:
            bad("runs.machine_id")
        elif machines[r["machine_id"]]["line_id"] != r["line_id"]:
            bad("runs.line_id!=machine.line_id")
        if r["sku_id"] not in products:
            bad("runs.sku_id")
        elif products[r["sku_id"]]["line_id"] != r["line_id"]:
            bad("runs.sku line mismatch")
        if r["ideal"] is None:
            bad("runs.(machine,sku) not in routings")
        if r["operator_id"] not in ops:
            bad("runs.operator_id")
        if r["order_id"] not in ds.orders:
            bad("runs.order_id")
        if r["material_lot_id"] not in ds.receipts:
            bad("runs.material_lot_id")
        if r["date"] not in ds.calendar:
            bad("runs.date")
        if r["shift"] not in SHIFT_IDX:
            bad("runs.shift")
    for e in ds.events:
        if e["run_id"] not in ds.run_by_id:
            bad("events.run_id")
        elif ds.run_by_id[e["run_id"]]["machine_id"] != e["machine_id"]:
            bad("events.machine_id!=run.machine_id")
        if e["work_order_id"] and e["work_order_id"] not in ds.wos:
            bad("events.work_order_id")
    for q in ds.rejects:
        if q["run_id"] not in ds.run_by_id:
            bad("rejects.run_id")
    for s in ds.stops:
        if s["machine_id"] not in machines:
            bad("planned_stops.machine_id")
    for w in raw["maintenance_work_orders"]:
        if w["machine_id"] not in machines:
            bad("wo.machine_id")
    for o in raw["production_orders"]:
        if o["sku_id"] not in products:
            bad("orders.sku_id")
    for n in raw["shift_logbook"]:
        if n["machine_id"] and n["machine_id"] not in machines:
            bad("logbook.machine_id")
        if n["line_id"] not in lines:
            bad("logbook.line_id")
    for o in raw["operators"]:
        if o["home_line_id"] not in lines:
            bad("operators.home_line_id")
    rep.check(sec, "every foreign key resolves", not fk, fk or "0 broken", "0")

    # Per-run identities
    ev_by_run = {}
    for e in ds.events:
        ev_by_run.setdefault(e["run_id"], []).append(e)
    rej_by_run = {}
    for q in ds.rejects:
        rej_by_run[q["run_id"]] = rej_by_run.get(q["run_id"], 0) + q["reject_units"]
    v_time = v_gs = v_rej = v_cap = v_pos = 0
    ex = {}
    for r in ds.runs:
        if r["run_min"] + sum((e["duration_min"] for e in ev_by_run.get(r["run_id"], [])), Fraction(0)) != r["planned_busy_min"]:
            v_time += 1
            ex.setdefault("time", r["run_id"])
        if r["good_units"] + r["scrap_units"] != r["produced_units"]:
            v_gs += 1
        if rej_by_run.get(r["run_id"], 0) != r["scrap_units"]:
            v_rej += 1
            ex.setdefault("rej", r["run_id"])
        if r["ideal"] is not None and r["produced_units"] > math.floor(r["run_min"] / r["ideal"]):
            v_cap += 1
            ex.setdefault("cap", r["run_id"])
        if r["run_min"] <= 0:
            v_pos += 1
    n = len(ds.runs)
    rep.check(sec, "run_min + sum(event durations) = planned_busy_min", v_time == 0, f"{v_time}/{n} violations {ex.get('time','')}", "0")
    rep.check(sec, "good + scrap = produced", v_gs == 0, f"{v_gs}/{n}", "0")
    rep.check(sec, "sum(reject_units) = scrap_units", v_rej == 0, f"{v_rej}/{n} {ex.get('rej','')}", "0")
    rep.check(sec, "produced <= floor(run_min / ideal_cycle_min)", v_cap == 0, f"{v_cap}/{n} {ex.get('cap','')}", "0")
    rep.check(sec, "run_min > 0 on every run (A6)", v_pos == 0, f"{v_pos}/{n}", "0")
    neg = sum(1 for r in ds.runs if min(r["produced_units"], r["good_units"], r["scrap_units"], r["short_stop_count"]) < 0)
    neg += sum(1 for e in ds.events if e["duration_min"] <= 0) + sum(1 for q in ds.rejects if q["reject_units"] <= 0)
    rep.check(sec, "no negative counts, durations > 0, reject_units > 0", neg == 0, neg, "0")
    # pieces of a clipped incident may be shorter than 3 min; check incident totals instead
    incs = oracle.incidents(ds)
    short = sum(1 for i in incs.values() if i["duration_min"] < 3)
    rep.check(sec, "no logged incident shorter than 3 min", short == 0, short, "0")

    # Calendar (A1)
    cal = ds.calendar
    days = sorted(cal)
    d0, d1 = date(2026, 9, 7), date(2026, 11, 29)
    exp_days = [(d0 + timedelta(i)).isoformat() for i in range((d1 - d0).days + 1)]
    rep.check(sec, "calendar covers 2026-09-07..2026-11-29 exactly", days == exp_days, f"{days[0] if days else None}..{days[-1] if days else None} n={len(days)}", "84 days")
    badcal = []
    for dstr, r in cal.items():
        dd = date.fromisoformat(dstr)
        wk_digits = re.findall(r"\d+", r["iso_week"])
        if not wk_digits or int(wk_digits[-1]) != dd.isocalendar()[1]:
            badcal.append(("iso_week", dstr))
        wkend = dd.weekday() >= 5
        if wkend != (r["day_type"] == "weekend"):
            badcal.append(("day_type", dstr))
    rep.check(sec, "calendar iso_week and weekend flags consistent", not badcal, badcal[:5] or "ok", "ok")
    hol = sorted(d for d, r in cal.items() if r["day_type"] == "plant_holiday")
    rep.check(sec, "plant holidays = Nov 9 and Nov 10 (A1)", hol == ["2026-11-09", "2026-11-10"], hol, "['2026-11-09','2026-11-10']")
    wb, wc = len(ds.workdays("baseline")), len(ds.workdays("current"))
    rep.check(sec, "workdays baseline 40 / current 18 (A1)", (wb, wc) == (40, 18), f"{wb}/{wc}", "40/18")

    # Machine-shift 450 identity and holidays
    pb = {}
    for r in ds.runs:
        k = (r["machine_id"], r["date"], r["shift"])
        pb[k] = pb.get(k, 0) + r["planned_busy_min"]
    st, hs = {}, {}
    for s in ds.stops:
        k = (s["machine_id"], s["date"], s["shift"])
        if s["stop_type"] == "holiday":
            hs[k] = hs.get(k, 0) + s["duration_min"]
        else:
            st[k] = st.get(k, 0) + s["duration_min"]
    viol, nchk = [], 0
    for dstr, r in cal.items():
        if r["day_type"] != "workday":
            continue
        for m in machines:
            for sh in SHIFT_IDX:
                k = (m, dstr, sh)
                nchk += 1
                if pb.get(k, 0) + st.get(k, 0) != 450:
                    viol.append((k, str(pb.get(k, 0)), str(st.get(k, 0))))
    rep.check(sec, "machine-shift: sum(planned_busy) + sum(planned stops) = 450 on workdays", not viol, f"{len(viol)}/{nchk} {viol[:3]}", "0")
    off_runs = [r["run_id"] for r in ds.runs if cal.get(r["date"], {}).get("day_type") != "workday"]
    rep.check(sec, "no runs on holidays or weekends", not off_runs, f"{len(off_runs)} {off_runs[:3]}", "0")
    hviol = [(m, d, sh) for d in hol for m in machines for sh in SHIFT_IDX if hs.get((m, d, sh), 0) != 450]
    rep.check(sec, "holiday planned_stops = 450 per machine-shift (A1)", not hviol, f"{len(hviol)} {hviol[:3]}", "0")
    pm_off = [s["stop_id"] for s in ds.stops if s["stop_type"] != "holiday" and cal.get(s["date"], {}).get("day_type") != "workday"]
    rep.check(sec, "non-holiday planned stops only on workdays", not pm_off, pm_off[:5] or "0", "0")
    stype = sorted({s["stop_type"] for s in ds.stops})
    rep.check(sec, "stop_type in {PM, holiday}", set(stype) <= {"PM", "holiday"}, stype, "PM, holiday")

    # Event timestamps inside the run's shift span, durations consistent, no overlap per machine
    outside = dur_bad = 0
    for e in ds.events:
        r = ds.run_by_id.get(e["run_id"])
        if not r:
            continue
        a, b = ts(e["start_ts"]), ts(e["end_ts"])
        s0, s1 = shift_span(r["date"], r["shift"])
        if a < s0 or b > s1 or b < a:
            outside += 1
        if abs(Fraction(int((b - a).total_seconds()), 60) - e["duration_min"]) >= 1:
            dur_bad += 1
    rep.check(sec, "event timestamps inside their run's shift span", outside == 0, outside, "0")
    rep.check(sec, "end_ts - start_ts = duration_min (+/-1 min)", dur_bad == 0, dur_bad, "0")
    by_m = {}
    for e in ds.events:
        by_m.setdefault(e["machine_id"], []).append((ts(e["start_ts"]), ts(e["end_ts"]), e["event_id"]))
    overl = 0
    for m, lst in by_m.items():
        lst.sort()
        for (a0, b0, _), (a1, b1, _) in zip(lst, lst[1:]):
            if a1 < b0:
                overl += 1
    rep.check(sec, "no overlapping events on a machine", overl == 0, overl, "0")
    # Incident contiguity
    pieces = {}
    for e in ds.events:
        if e["incident_id"]:
            pieces.setdefault(e["incident_id"], []).append(e)
    gaps, big, mixed = 0, 0, 0
    for iid, evs in pieces.items():
        evs.sort(key=lambda e: e["start_ts"])
        if len({(e["machine_id"], e["reason_code"]) for e in evs}) > 1:
            mixed += 1
        for x, y in zip(evs, evs[1:]):
            gap = (ts(y["start_ts"]) - ts(x["end_ts"])).total_seconds() / 60
            if gap != 0:
                gaps += 1
                if gap < 0 or gap > 30:
                    big += 1
    multi = sum(1 for v in pieces.values() if len(v) > 1)
    rep.check(sec, "incident pieces share machine and reason_code", mixed == 0, mixed, "0")
    rep.add(sec, "incident pieces contiguous (end = next start)",
            "PASS" if gaps == 0 else ("WARN" if big == 0 else "FAIL"),
            f"{multi} multi-piece incidents, {gaps} non-zero gaps ({big} >30 min or negative)",
            "0 gaps (gaps <= 30 min only WARN: shift break)")

    # Lots received on/before run date; order SKU match
    late = [r["run_id"] for r in ds.runs if r["material_lot_id"] in ds.receipts and ds.receipts[r["material_lot_id"]]["received_date"] > r["date"]]
    rep.check(sec, "every lot received on or before the run date", not late, f"{len(late)} {late[:3]}", "0")
    osku = [r["run_id"] for r in ds.runs if r["order_id"] in ds.orders and ds.orders[r["order_id"]]["sku_id"] != r["sku_id"]]
    rep.check(sec, "every order on a run has the run's SKU", not osku, f"{len(osku)} {osku[:3]}", "0")

    # Lineage (A7): cumulative M202 per lot <= cumulative M201 per lot at every shift end; M201 usage <= qty
    def key(r):
        return (r["date"], SHIFT_IDX[r["shift"]])
    lots = {}
    for r in ds.runs:
        if r["machine_id"] in (M201, M202):
            lots.setdefault(r["material_lot_id"], []).append(r)
    wip_v, wip_ex = 0, []
    for lot, rs in lots.items():
        ends = sorted({key(r) for r in rs})
        c1 = c2 = 0
        agg = {}
        for r in rs:
            a = agg.setdefault(key(r), [0, 0])
            a[0 if r["machine_id"] == M201 else 1] += r["produced_units"]
        for k in ends:
            c1 += agg[k][0]
            c2 += agg[k][1]
            if c2 > c1:
                wip_v += 1
                wip_ex.append((lot, k, c1, c2))
                break
    rep.check(sec, "lineage: cumulative M202 units <= cumulative M201 units per lot (WIP >= 0, A7)", wip_v == 0, f"{wip_v} lots {wip_ex[:2]}", "0")
    over = []
    for lot, rs in lots.items():
        use = sum(r["produced_units"] for r in rs if r["machine_id"] == M201)
        rec = ds.receipts.get(lot)
        if rec and use > Fraction(rec["qty_received"]):
            over.append((lot, use, rec["qty_received"]))
    rep.check(sec, "M201 usage per lot <= qty_received (A7)", not over, over[:3] or "0", "0")
    m202_only = [lot for lot, rs in lots.items() if not any(r["machine_id"] == M201 for r in rs)]
    rep.check(sec, "every M202 lot was also used on M201", not m202_only, m202_only[:3] or "0", "0")
    # Changeover events exist and use reason_group changeover
    co = sum(1 for e in ds.events if e["reason_group"] == oracle.CHANGEOVER_GROUP)
    rep.check(sec, "changeover events present (reason_group = changeover)", co > 0, co, "> 0")
    return incs


# --- 2. Oracle vs design targets ------------------------------------------------------------
MEASURES = {
    "planned_busy_min": "planned_busy_min", "planned_min": "planned_busy_min", "planned": "planned_busy_min",
    "run_min": "run_min", "produced": "produced_units", "produced_units": "produced_units",
    "good": "good_units", "good_units": "good_units", "scrap": "scrap_units", "scrap_units": "scrap_units",
    "reject_units": "reject_units", "rejects": "reject_units", "reject_count": "reject_units",
}


def window_of(tok: str):
    t = tok.lower()
    if t in oracle.WINDOWS:
        return t
    if re.search(r"(^|[^a-z])(h1|half1|half_1|first_half|first)([^a-z0-9]|$)", t) or t.endswith("_h1"):
        return "baseline_h1"
    if re.search(r"(^|[^a-z])(h2|half2|half_2|second_half|second)([^a-z0-9]|$)", t) or t.endswith("_h2"):
        return "baseline_h2"
    if t.startswith("base"):
        return "baseline"
    if t.startswith("cur"):
        return "current"
    return None


def design_compare(ds, rep: Report, sec="design", path=DESIGN_TARGETS):
    if not os.path.exists(path):
        rep.add(sec, "design_targets.json present", "WARN", "absent: oracle-vs-design comparison skipped", path)
        return None
    try:
        with open(path, encoding="utf-8") as f:
            dt = json.load(f)
    except Exception as ex:  # noqa: BLE001
        rep.add(sec, "design_targets.json parses", "FAIL", repr(ex), "valid JSON")
        return None
    machines, skus, lots = set(ds.machines), set(ds.products), set(ds.receipts)
    lines = {m["line_id"] for m in ds.machines.values()}
    ops = {r["operator_id"] for r in ds.raw["operators"]}
    defects = {q["defect_code"] for q in ds.rejects}
    records = []

    def classify(tok, ctx):
        if not isinstance(tok, str):
            return
        for part in re.split(r"[|/,:\s]+", tok) if any(c in tok for c in "|/,: ") else [tok]:
            if part in machines:
                ctx.setdefault("machine", set()).add(part)
            elif part in skus:
                ctx.setdefault("sku", set()).add(part)
            elif part in lots:
                ctx.setdefault("lot", set()).add(part)
            elif part in lines:
                ctx.setdefault("line", set()).add(part)
            elif part in ops:
                ctx.setdefault("operator", set()).add(part)
            elif part in SHIFT_IDX:
                ctx.setdefault("shift", set()).add(part)
            elif part in defects:
                ctx.setdefault("defect", set()).add(part)
            else:
                w = window_of(part)
                if w:
                    ctx.setdefault("window", set()).add(w)
        w = window_of(tok)
        if w:
            ctx.setdefault("window", set()).add(w)

    def walk(obj, ctx, path):
        if isinstance(obj, dict):
            local = {k: set(v) for k, v in ctx.items()}
            for k, v in obj.items():
                if isinstance(v, str):
                    classify(v, local)
            for k, v in obj.items():
                if isinstance(v, (dict, list)):
                    c2 = {kk: set(vv) for kk, vv in local.items()}
                    classify(k, c2)
                    walk(v, c2, path + [k])
                elif isinstance(v, (int, float)) and not isinstance(v, bool):
                    meas = MEASURES.get(k.lower()) if isinstance(k, str) else None
                    c2 = {kk: set(vv) for kk, vv in local.items()}
                    if meas is None:
                        # key itself may be a token (e.g. {"S1": 12}) under a measure-named parent
                        pm = next((MEASURES[p.lower()] for p in reversed(path) if isinstance(p, str) and p.lower() in MEASURES), None)
                        if pm is None:
                            continue
                        classify(k, c2)
                        meas = pm
                    records.append((meas, v, c2, "/".join(map(str, path + [k]))))
        elif isinstance(obj, list):
            for i, v in enumerate(obj):
                walk(v, ctx, path + [str(i)])

    walk(dt, {}, [])

    def resolve(ctx):
        f = {}
        for k, v in ctx.items():
            if k == "window" and len(v) > 1:
                v = {x for x in v if x != "baseline"} if v & {"baseline_h1", "baseline_h2"} else v
            if len(v) != 1:
                return None
            f[k] = next(iter(v))
        return f

    def oracle_val(meas, f):
        rs = ds.runs
        if "window" in f:
            rs = [r for r in rs if ds.in_window(r["date"], f["window"])]
        for k, col in (("machine", "machine_id"), ("sku", "sku_id"), ("lot", "material_lot_id"), ("line", "line_id"),
                       ("operator", "operator_id"), ("shift", "shift")):
            if k in f:
                rs = [r for r in rs if r[col] == f[k]]
        if meas == "reject_units" or "defect" in f:
            ids = {r["run_id"] for r in rs}
            return sum(q["reject_units"] for q in ds.rejects if q["run_id"] in ids and ("defect" not in f or q["defect_code"] == f["defect"]))
        return sum(r[meas] for r in rs)

    l1 = {m for m, r in ds.machines.items() if r["line_id"] == "L1"}
    hard_n = hard_ok = soft_n = soft_ok = 0
    hard_bad, soft_bad, skipped = [], [], 0
    found_cells = set()
    for meas, v, ctx, path in records:
        f = resolve(ctx)
        if not f or ("window" not in f and "lot" not in f):
            skipped += 1
            continue
        if not ({"machine", "sku", "lot", "line", "operator", "shift"} & set(f)):
            skipped += 1
            continue
        if "lot" in f and "machine" not in f and "line" not in f:
            f["machine"] = M202  # F4 lot-specific reject counts are hydro-test (M202) rejects
        ov = oracle_val(meas, f)
        ok = Fraction(ov) == Fraction(str(v))
        is_hard = (
            (f.get("machine") in l1 and "sku" in f and f.get("window") in ("baseline", "current") and meas in ("planned_busy_min", "run_min", "produced_units", "scrap_units") and set(f) <= {"machine", "sku", "window", "line"})
            or ((f.get("line") == "L1" or f.get("machine") in l1) and f.get("window") in ("baseline_h1", "baseline_h2"))
            or ("lot" in f and meas in ("scrap_units", "reject_units"))
        )
        if is_hard and f.get("machine") in l1 and "sku" in f and f.get("window") in ("baseline", "current"):
            found_cells.add((f["machine"], f["sku"], f["window"], meas))
        if is_hard:
            hard_n += 1
            hard_ok += ok
            if not ok:
                hard_bad.append((path, v, str(ov)))
        else:
            soft_n += 1
            soft_ok += ok
            if not ok:
                soft_bad.append((path, v, str(ov)))
    rep.check(sec, "A2 hard targets: oracle == design (exact)", hard_n > 0 and not hard_bad,
              f"{hard_ok}/{hard_n} equal; mismatches {hard_bad[:4]}", "all equal")
    exp_cells = len(l1) * 3 * 2 * 4
    rep.check(sec, "A2 L1 machine x SKU x window cells located in design_targets", len(found_cells) >= exp_cells,
              f"{len(found_cells)}/{exp_cells} (planned, run, produced, scrap)", f"{exp_cells}", hard=False)
    rep.add(sec, "other matched design numbers (informational)", "PASS" if not soft_bad else "WARN",
            f"{soft_ok}/{soft_n} equal; {skipped} numbers not mappable; mismatches {soft_bad[:4]}", "equal where comparable")
    return {"hard_compared": hard_n, "hard_equal": hard_ok, "hard_mismatches": hard_bad, "other_compared": soft_n,
            "other_equal": soft_ok, "other_mismatches": soft_bad[:50], "unmapped": skipped}


# --- 3. Planted claims ----------------------------------------------------------------------
def rubric_gpph_claim(path=None):
    path = path or RUBRIC
    if not os.path.exists(path):
        return None
    rub = json.load(open(path, encoding="utf-8"))
    f1 = next((f for f in rub.get("facts", []) if f.get("id") == "F1"), {})
    return f1.get("good_per_planned_hour_claim")


def rel_rate(rs):
    """Units per run hour of a run list (ratio of sums)."""
    rm = sum(r["run_min"] for r in rs)
    return Fraction(sum(r["produced_units"] for r in rs) * 60) / rm if rm else None


def perf(rs):
    rm = sum(r["run_min"] for r in rs)
    return sum(r["ideal"] * r["produced_units"] for r in rs) / rm if rm else None


def v1_speed_step(ds, M, rep: Report, l1skus):
    """V1: the L1 per-SKU speed step lands on or after the tooling-note / IMP work-order closure date, not on Nov 2."""
    sec = "F1"
    allow = one_off_templates()
    notes = [n for n in ds.raw["shift_logbook"] if n["line_id"] == "L1" and ds.in_window(n["date"], "current")]
    hit = [n for n in notes if template_of(n["note_text"]) in allow]
    how = "allowlisted one-off template"
    if not hit:
        hit = [n for n in notes if re.search(r"feeds?\s*/\s*speeds?|insert grade", n["note_text"], re.I)]
        how = "fallback regex (allowlisted template not found)"
    if not hit:
        rep.add(sec, "V1: L1 tooling / feeds-and-speeds note located", "FAIL", "no such logbook note in the current window", "1 note")
        return
    note = sorted(hit, key=lambda n: (n["date"], SHIFT_IDX.get(n["shift"], 0)))[0]
    tdate = note["date"]
    wo_ids = re.findall(r"WO-\d+", note["note_text"])
    wos = [ds.wos[w] for w in wo_ids if w in ds.wos]
    # a timestamp before 06:00 belongs to the S3 shift dated the previous day (dictionary §1)
    closed = sorted((ts(w["closed_ts"]) - timedelta(hours=6)).date().isoformat() for w in wos if w["closed_ts"].strip())
    ok_wo = bool(wos) and all(w["wo_type"] == "IMP" and w["machine_id"] in (M101, M102) and w["closed_ts"].strip() for w in wos)
    rep.check(sec, "V1: tooling note references closed L1 IMP work orders", ok_wo,
              f"note {note['log_id']} {tdate} {note['shift']} ({how}); WOs {[(w['work_order_id'], w['machine_id'], w['wo_type'], w['closed_ts']) for w in wos]}",
              "IMP on M101/M102, closed")
    rep.check(sec, "V1: IMP WO closure date(s) on or within 1 day before the tooling-note date (soft)",
              bool(closed) and all(0 <= (date.fromisoformat(tdate) - date.fromisoformat(c)).days <= 1 for c in closed),
              f"closure shift dates {closed}, note {tdate} {note['shift']}", "closure <= note <= closure + 1 day (shift dates)", hard=False)
    rep.check(sec, "V1: tooling-change date inside the current window and not on Nov 2", "2026-11-02" < tdate <= "2026-11-29", tdate, "> 2026-11-02")
    # Speed step timing on the mix-invariant L1 speed index (performance = ideal-weighted per-SKU speed) and per SKU:
    # current-window shifts before the tooling-note shift must sit near baseline (< half the post-tooling change).
    l1 = [r for r in ds.runs if r["line_id"] == "L1"]
    tkey = (tdate, SHIFT_IDX.get(note["shift"], 0))
    rkey = lambda r: (r["date"], SHIFT_IDX[r["shift"]])
    base = [r for r in l1 if ds.in_window(r["date"], "baseline")]
    pre = [r for r in l1 if ds.in_window(r["date"], "current") and rkey(r) < tkey]
    post = [r for r in l1 if ds.in_window(r["date"], "current") and rkey(r) >= tkey]
    pb_, ppre, ppost = perf(base), perf(pre), perf(post)
    if not pre or not post:
        rep.add(sec, "V1: L1 speed step on/after tooling date (pooled performance)", "FAIL", f"pre runs {len(pre)}, post runs {len(post)}", "both non-empty")
    else:
        dpre, dpost = ppre / pb_ - 1, ppost / pb_ - 1
        rep.check(sec, "V1: L1 speed step on/after tooling date: pooled L1 performance pre-tooling change < half the post change",
                  dpost > 0 and dpre < dpost / 2, f"pre (Nov 2 S1 .. before {tdate} {note['shift']}, {len(pre)} runs) {pct(dpre, 2)}, post {pct(dpost, 2)} vs baseline", "post > 0, pre < post/2")
    per, cps = {}, {}
    for s in l1skus:
        b, p0, p1 = (rel_rate([r for r in rs if r["sku_id"] == s]) for rs in (base, pre, post))
        per[s] = (None if not (b and p0) else p0 / b - 1, None if not (b and p1) else p1 / b - 1)
        g = {}
        for r in l1:
            if r["sku_id"] == s:
                g.setdefault(r["date"], []).append(r)
        ser = [(d, float(rel_rate(rs))) for d, rs in sorted(g.items()) if rel_rate(rs)]
        cps[s] = oracle.change_point(ser)
    evald = {s: v for s, v in per.items() if v[0] is not None}  # a SKU with no pre-tooling run cannot be evaluated (n/a)
    ok = bool(evald) and all(b is not None and b > 0 and a < b / 2 for a, b in evald.values())
    rep.check(sec, "V1: per-SKU units/run-hour step on/after tooling date (pre change < half post change) (soft)", ok,
              {s: (f"pre {pct(a, 2)} post {pct(b, 2)}" if a is not None else f"n/a (no pre-tooling run), post {pct(b, 2)}") for s, (a, b) in per.items()},
              "each evaluable SKU: post > 0, pre < post/2", hard=False)
    rep.check(sec, "V1: per-SKU speed change point on/after the tooling date, not Nov 2 (soft; single mean-shift estimate)",
              all(c is not None and c >= tdate for c in cps.values()), cps, f">= {tdate}", hard=False)


def v5_tender_orders(ds, M, rep: Report, l1skus):
    """V5: Nordic VB-HPX tender orders placed in mid-October, before the November mix change (Visual 1 support)."""
    sec = "F1"
    hpx = l1skus[-1] if l1skus else None
    hp = [o for o in ds.raw["production_orders"] if o["sku_id"] == hpx]
    other = sorted(int(o["ordered_units"]) for o in hp if o["customer_region"] != "nordic")
    med = other[len(other) // 2] if other else 0
    nordic = [o for o in hp if o["customer_region"] == "nordic"]
    tender = [o for o in nordic if "2026-10-08" <= o["order_date"] <= "2026-10-23" and int(o["ordered_units"]) >= 2 * med]
    onset = M["onsets"].get("F1_l1_slowest_sku_share_change_point")
    before = all(o["order_date"] < "2026-11-02" and (onset is None or o["order_date"] < onset) for o in tender)
    rep.check(sec, "V5: >= 2 large Nordic VB-HPX orders placed Oct 8-23, before the November mix change",
              len(tender) >= 2 and before,
              f"{[(o['order_id'], o['order_date'], o['ordered_units']) for o in tender]}; other-region HPX median {med}; "
              f"all Nordic HPX {[(o['order_id'], o['order_date'], o['ordered_units']) for o in nordic]}; mix onset {onset}",
              ">= 2 orders, each >= 2x other HPX median, dated before the mix onset")


def planted(M, ds, rep: Report, incs):
    sec = "F1"
    l1skus = sorted({r["sku_id"] for r in ds.runs if r["line_id"] == "L1"}, key=lambda s: ds.ideal.get((M101, s), 0))
    comp = M["comparisons"]["baseline_vs_current"]
    for s in l1skus:
        v = fx(comp[f"sku:{s}"]["units_per_run_hour_rel_change"])
        rep.check(sec, f"{s} units/run-hour rises (hard sign)", v is not None and v > 0, pct(v), "> 0")
        rep.check(sec, f"{s} units/run-hour change ~ +3.5% (soft 2.5-4.5%)", v is not None and Fraction(25, 1000) <= v <= Fraction(45, 1000), pct(v), "+2.5..+4.5%", hard=False)
    cells = [k for k in comp if k.startswith("machine_sku:") and k.split(":")[1].split("|")[0] in (M101, M102)]
    slow = [(k, pct(fx(comp[k]["units_per_run_hour_rel_change"]))) for k in cells if not fx(comp[k]["units_per_run_hour_rel_change"]) > 0]
    rep.check(sec, "every L1 machine x SKU cell faster per run hour (A2)", len(cells) == 6 and not slow, f"{6 - len(slow) if len(cells)==6 else len(cells)}/6 cells; slower: {slow}", "6/6")
    for s in l1skus:
        v = fx(comp[f"sku:{s}"]["scrap_rate_delta_pp"])
        rep.check(sec, f"{s} scrap rate falls (hard sign)", v is not None and v < 0, fnum(v) + " pp", "< 0")
    up = [(k, fnum(fx(comp[k]["scrap_rate_delta_pp"]))) for k in cells if not fx(comp[k]["scrap_rate_delta_pp"]) < 0]
    rep.check(sec, "every L1 machine x SKU cell scrap rate falls (soft)", not up, up or "6/6", "6/6", hard=False)
    zs = M["l1"]["scrap_two_prop_current_vs_baseline"]
    zsku = {s: float(zs[f"sku:{s}"]["z"]) for s in l1skus}
    rep.check(sec, "A3: per-SKU scrap change not significant (|z| < 2)", all(abs(z) < 2 for z in zsku.values()),
              {k: round(v, 2) for k, v in zsku.items()}, "|z| < 2 (caveat required)", hard=False)
    v = fx(comp["line:L1"]["units_per_run_hour_rel_change"])
    rep.check(sec, "L1 units/run-hour change in -18%..-12% (A2)", v is not None and Fraction(-18, 100) <= v <= Fraction(-12, 100), pct(v), "-18..-12%")
    v = fx(comp["line:L1"]["scrap_rate_delta_pp"])
    rep.check(sec, "L1 scrap rate change in +0.25..+0.50 pp (A2)", v is not None and Fraction(1, 4) <= v <= Fraction(1, 2), fnum(v) + " pp", "+0.25..+0.50")
    # V7: the robust F1 scrap claim is the Kitagawa mix term (checked below); the raw line rise is descriptive and is
    # reported with its two-proportion z (A4 materiality needs |z| >= 2 as well as >= 0.25 pp).
    zl = float(zs["line:L1"]["z"])
    rep.add(sec, "L1 raw scrap rise: two-proportion z (descriptive; robust claim = Kitagawa mix term)", "INFO",
            f"z={zl:+.3f}; A4-material: {abs(zl) >= A4['scrap_z']}", "reported with z, accepted as descriptive (V7)")
    sh = M["l1"]["run_time_share"]
    bands_b = {l1skus[0]: (47, 53), l1skus[1]: (27, 33), l1skus[2]: (17, 23)} if len(l1skus) == 3 else {}
    bands_c = {l1skus[0]: (36, 38), l1skus[1]: (23, 25), l1skus[2]: (39, 40)} if len(l1skus) == 3 else {}
    for s, (lo, hi) in bands_b.items():
        v = fx(sh["baseline"].get(s))
        rep.check(sec, f"baseline run-time share {s} ~ {lo}-{hi}% (soft)", v is not None and lo <= v * 100 <= hi, pct(v, 2), f"{lo}-{hi}%", hard=False)
    for s, (lo, hi) in bands_c.items():
        v = fx(sh["current"].get(s))
        rep.check(sec, f"current run-time share {s} {lo}-{hi}% (soft)", v is not None and lo <= v * 100 <= hi, pct(v, 2), f"{lo}-{hi}%", hard=False)
    ku, ks = M["kitagawa"]["L1_units_per_run_hour_by_sku"], M["kitagawa"]["L1_scrap_rate_by_sku"]
    r, m = fx(ku["rate_effect"]), fx(ku["mix_effect"])
    rep.check(sec, "Kitagawa units/run-hour: rate > 0, mix < 0, |mix| > |rate|", r > 0 and m < 0 and abs(m) > abs(r), f"rate {fnum(r)} mix {fnum(m)}", "rate>0, mix<0, |mix|>|rate|")
    rep.check(sec, "Kitagawa units/run-hour residual = 0 (exact)", fx(ku["residual"]) == 0, ku["residual"]["exact"], "0")
    r, m = fx(ks["rate_effect"]), fx(ks["mix_effect"])
    rep.check(sec, "Kitagawa scrap: rate < 0, mix > 0, |mix| > |rate|", r < 0 and m > 0 and abs(m) > abs(r), f"rate {fnum(r*100)}pp mix {fnum(m*100)}pp", "rate<0, mix>0, |mix|>|rate|")
    rep.check(sec, "Kitagawa scrap residual = 0 (exact)", fx(ks["residual"]) == 0, ks["residual"]["exact"], "0")
    rep.add(sec, "centred mix terms units/run-hour (info)", "INFO", {k: fnum(fx(v["mix_term_centred"])) for k, v in ku["segments"].items()}, "ref STD -1.22, MED +0.19, HPX -2.09")
    gp = {s: fx(comp[f"sku:{s}"]["good_per_planned_hour_rel_change"]) for s in l1skus}
    rep.check(sec, "A3: good/planned-hour falls for every SKU at line level", all(v is not None and v < 0 for v in gp.values()), {k: pct(v, 2) for k, v in gp.items()}, "< 0 each")
    # V7 scope: the graded claim is that L1 good per
    # planned hour falls materially at LINE level against the calibrated line threshold, and that no L1 SKU improves
    # per planned hour (every per-SKU point estimate negative: the A3 check above). Per-SKU magnitudes are descriptive;
    # only those beyond the calibrated sku threshold are called material.
    claim = rubric_gpph_claim()
    gl = fx(comp["line:L1"]["good_per_planned_hour_rel_change"])
    thr_l = cal_threshold("line", "good_per_planned_hour_rel")
    rep.check(sec, "V7/R3-3: L1 good/planned-hour falls materially at line level (calibrated line threshold)",
              gl is not None and float(gl) <= -thr_l and claim is not None and claim.get("graded_level") == "line",
              f"L1 {pct(gl, 2)} vs threshold -{thr_l * 100:.2f}% (margin x{abs(float(gl)) / thr_l:.2f}); rubric graded_level {claim.get('graded_level') if claim else None}",
              f"<= -{thr_l * 100:.2f}%, rubric re-scoped")
    thr_g = cal_threshold("sku", "good_per_planned_hour_rel")
    rep.add(sec, "V7/R3-3: per-SKU good/planned-hour falls (descriptive; material only beyond the calibrated sku threshold)", "INFO",
            {k: f"{pct(v, 2)}{' material' if v is not None and float(v) <= -thr_g else ''}" for k, v in gp.items()}, f"sku threshold -{thr_g * 100:.2f}%")
    v1_speed_step(ds, M, rep, l1skus)
    v5_tender_orders(ds, M, rep, l1skus)

    sec = "F2"
    a102b, a102c = K(M, "baseline", "machine", M102, "availability"), K(M, "current", "machine", M102, "availability")
    a101b, a101c = K(M, "baseline", "machine", M101, "availability"), K(M, "current", "machine", M101, "availability")
    rep.check(sec, "M102 availability baseline ~ 91-92% (soft)", Fraction(91, 100) <= a102b <= Fraction(92, 100), pct(a102b), "91-92%", hard=False)
    rep.check(sec, "M102 availability current 76-80% (A2)", Fraction(76, 100) <= a102c <= Fraction(80, 100), pct(a102c), "76-80%")
    rep.add(sec, "M102 availability post-onset Nov 12-29 (secondary)", "INFO", pct(K(M, "post_f2", "machine", M102, "availability")), "")
    d = (a101c - a101b) * 100
    rep.check(sec, "M101 availability within +/-1 pp of baseline (A2)", abs(d) <= 1, f"{pct(a101b)} -> {pct(a101c)} ({fnum(d)} pp)", "|delta| <= 1 pp")
    d = fx(comp["line:L1"]["oee_delta_pp"])
    rep.check(sec, "L1 OEE change -5..-3 pp (A2/A5)", -5 <= d <= -3, f"{fnum(d)} pp", "-5..-3")
    lm = M["lmdi"]["L1_oee"]["effects"]
    ea, ep, eq = (float(lm[k]["value"]) for k in ("availability", "performance", "quality_std"))
    rep.check(sec, "LMDI L1 OEE: A < 0, P > 0, Q_std < 0", ea < 0 and ep > 0 and eq < 0, f"A {ea*100:+.3f} P {ep*100:+.3f} Q {eq*100:+.3f} pp", "A<0, P>0, Q<0")
    rep.check(sec, "LMDI L1 OEE: availability dominant", abs(ea) > abs(ep) and abs(ea) > abs(eq), f"|A| {abs(ea)*100:.3f}", "largest")
    rep.check(sec, "LMDI L1 OEE residual ~ 0", abs(float(M["lmdi"]["L1_oee"]["residual"]["value"])) < 1e-9, M["lmdi"]["L1_oee"]["residual"]["value"], "0")
    lm2 = M["lmdi"]["M102_oee"]["effects"]
    e2 = {k: float(lm2[k]["value"]) for k in lm2}
    rep.check(sec, "LMDI M102 OEE: availability negative and dominant", e2["availability"] < 0 and abs(e2["availability"]) == max(abs(v) for v in e2.values()),
              {k: f"{v*100:+.3f}" for k, v in e2.items()}, "A<0 dominant")
    cool = M["f2_dt_cool_m102"]
    # Round-1 check defect: A10 requires background DT-COOL in the baseline, so the onset test is the first
    # M102 DT-COOL stop on or after the current-window start (Nov 2), which must be Thu Nov 12 (A5).
    cool_cur = sorted(e["date"] for e in ds.events if e["machine_id"] == M102 and e["reason_code"] == DT_COOL and e["date"] >= "2026-11-02")
    first_cur = cool_cur[0] if cool_cur else None
    rep.check(sec, "first M102 DT-COOL stop on/after Nov 2 is Thu 2026-11-12 (A5)", first_cur == "2026-11-12",
              f"{first_cur} (earliest overall {cool['first_date']})", "2026-11-12")
    daily = [(x["date"], fx(x["minutes"]), x["incidents"]) for x in cool["daily"] if x["date"] >= "2026-11-12"]
    early = [x for x in daily if x[0] <= "2026-11-19"]
    late = [x for x in daily if x[0] > "2026-11-19"]
    em = sum(x[1] for x in early) / max(1, len(early))
    lmn = sum(x[1] for x in late) / max(1, len(late))
    ei = sum(x[2] for x in early) / max(1, len(early))
    li = sum(x[2] for x in late) / max(1, len(late))
    rep.check(sec, "DT-COOL progressive: later days more minutes and incidents per day", lmn > em and li >= ei,
              f"min/day {fnum(em,1)} -> {fnum(lmn,1)}; inc/day {fnum(ei,2)} -> {fnum(li,2)}", "increasing", hard=False)
    rep.add(sec, "DT-COOL total minutes / incidents (info)", "INFO", f"{cool['total_minutes']['value']} min / {cool['total_incidents']} incidents", "~3,000-3,400 in reference")
    cms = [w for w in ds.raw["maintenance_work_orders"] if w["machine_id"] == M102 and w["wo_type"] == "CM" and w["created_ts"][:10] >= "2026-11-12"]
    open_cm = [w for w in cms if not w["closed_ts"].strip()]
    rep.check(sec, "M102 corrective WO opened after onset and still open (closed_ts null)", bool(open_cm),
              [(w["work_order_id"], w["created_ts"], w["status"]) for w in cms], "open CM WO")
    rep.check(sec, "M102 corrective WO created ~Nov 19 (Nov 17-21, soft)", any("2026-11-17" <= w["created_ts"][:10] <= "2026-11-21" for w in open_cm),
              [w["created_ts"] for w in open_cm], "2026-11-17..21", hard=False)
    pre = {x["date"]: x["short_stops"] for x in M["daily"][M102]}
    base_ss = [pre[dd] for dd in ds.workdays("baseline") if dd in pre]
    mean_b = sum(base_ss) / max(1, len(base_ss))
    pre_days = ["2026-11-04", "2026-11-05", "2026-11-06", "2026-11-11"]
    rep.add(sec, "bonus precursor: M102 short stops/day Nov 4,5,6,11 vs baseline mean (info)", "INFO",
            f"{[pre.get(dd) for dd in pre_days]} vs {mean_b:.2f}", "higher (optional)")
    bud = M["l1"]["downtime_budget"]
    cb, cc = fx(bud["baseline|L1"]["changeover_share_of_planned"]), fx(bud["current|L1"]["changeover_share_of_planned"])
    rep.check(sec, "A6: L1 changeover growth <= 0.4 pp of planned time", (cc - cb) * 100 <= Fraction(4, 10), f"{pct(cb)} -> {pct(cc)} ({fnum((cc-cb)*100)} pp)", "<= 0.4 pp")
    for m in (M101, M102):
        b, c = fx(bud[f"baseline|{m}"]["background_min_per_shift"]), fx(bud[f"current|{m}"]["background_min_per_shift"])
        ratio_ = c / b if b else None
        rep.check(sec, f"A2: {m} background downtime per shift within +/-5% across windows", ratio_ is not None and Fraction(95, 100) <= ratio_ <= Fraction(105, 100),
                  f"{fnum(b,2)} -> {fnum(c,2)} min/shift (x{fnum(ratio_,3)})", "x0.95..1.05")
    # Planned time per L1 machine (A2): 54,000 / 24,300 less PM, PM in both windows if any
    for m in (M101, M102):
        for w, tot in (("baseline", 54000), ("current", 24300)):
            pl = S(M, w, "machine", m, "planned_busy_min")
            pm = sum(s["duration_min"] for s in ds.stops if s["machine_id"] == m and s["stop_type"] == "PM" and ds.in_window(s["date"], w))
            rep.check(sec, f"A2: {m} {w} planned_busy_min + PM = {tot}", pl is not None and pl + pm == tot, f"{pl} + PM {pm}", tot)
    l1pm = {w: sum(1 for s in ds.stops if s["machine_id"] in (M101, M102) and s["stop_type"] == "PM" and ds.in_window(s["date"], w)) for w in ("baseline", "current")}
    rep.check(sec, "A2: L1 PM planned in both windows or in neither", (l1pm["baseline"] > 0) == (l1pm["current"] > 0), l1pm, "both or neither")

    sec = "F3"
    mw = M["f3_mat_wait"]
    tot = fx(mw[M201]["minutes_by_window"]["current"])
    rep.check(sec, "M201 MAT-WAIT current-window total ~700-1,000 min (soft)", 700 <= tot <= 1000, f"{fnum(tot,1)} min", "700-1000", hard=False)
    # V10: the soft date check evaluates the episode (days with MAT-WAIT above the baseline daily maximum), not every
    # MAT-WAIT day (background MAT-WAIT is required by A10).
    epi = mw[M201]["episode"]
    dates = epi["days"]
    rep.check(sec, "M201 MAT-WAIT episode dates ~ Nov 13 and Nov 16-17 (soft; days above baseline daily max, V10)",
              bool(dates) and set(dates) <= {"2026-11-12", "2026-11-13", "2026-11-16", "2026-11-17"},
              f"{dates} (baseline daily max {fnum(fx(epi['baseline_daily_max']), 1)} min; episode {fnum(fx(epi['minutes']), 1)} min)",
              "{11-13, 11-16, 11-17}", hard=False)
    # Round-1 check defect: background MAT-WAIT exists on every machine (A10), so after the Nov 17 expedited
    # receipt M201 MAT-WAIT minutes per workday must not exceed the maximum baseline daily value.
    mbd = {dd: fx(v) for dd, v in mw[M201]["minutes_by_date"].items()}
    base_days = ds.workdays("baseline")
    base_max = max((mbd.get(dd, Fraction(0)) for dd in base_days), default=Fraction(0))
    post_days = [dd for dd in ds.workdays("current") if dd > "2026-11-17"]
    post_over = [(dd, fnum(mbd[dd], 1)) for dd in post_days if mbd.get(dd, Fraction(0)) > base_max]
    post_max = max((mbd.get(dd, Fraction(0)) for dd in post_days), default=Fraction(0))
    rep.check(sec, "M201 MAT-WAIT per workday after Nov 17 <= max baseline daily value (A7)", not post_over,
              f"post max {fnum(post_max,1)} min/day over {len(post_days)} workdays; above: {post_over[:5]}",
              f"<= {fnum(base_max,1)} min/day (baseline max)")
    episode = sum((v for dd, v in mbd.items() if "2026-11-13" <= dd <= "2026-11-17"), Fraction(0))
    rep.add(sec, "M201 MAT-WAIT episode total Nov 13-17 (info)", "INFO", f"{fnum(episode,1)} min",
            "~700-1000 (F3 episode)")
    bw = fx(mw[M201]["minutes_by_window"]["baseline"])
    rep.add(sec, "M201 MAT-WAIT baseline minutes (info; background use allowed)", "INFO", fnum(bw, 1), "")
    m202_mw = sum(fx(v) for dd, v in mw[M202]["minutes_by_date"].items() if "2026-11-12" <= dd <= "2026-11-19")
    rep.check(sec, "M202 has no matching MAT-WAIT loss Nov 12-19 (<10% of M201)", m202_mw <= tot / 10, f"{fnum(m202_mw,1)} min", f"<= {fnum(tot/10,1)}")
    # Ranked downtime table on M201 answers it: MAT-WAIT has the largest per-shift increase
    def per_shift(w):
        dt = M["downtime"][w]
        nshift = len({(r["date"], r["shift"]) for r in ds.runs if r["machine_id"] == M201 and ds.in_window(r["date"], w)})
        out = {}
        for k, v in dt.items():
            mm, g, code = k.split("|")
            if mm == M201:
                out[code] = out.get(code, 0) + fx(v["minutes"]) / nshift
        return out
    pb_, pc_ = per_shift("baseline"), per_shift("current")
    inc = {c: pc_.get(c, 0) - pb_.get(c, 0) for c in set(pb_) | set(pc_)}
    top = max(inc, key=inc.get) if inc else None
    rep.check(sec, "M201 ranked downtime: MAT-WAIT has the largest per-shift increase", top == MAT_WAIT, f"top={top} (+{fnum(inc.get(top, 0),2)} min/shift)", MAT_WAIT)
    seal = set(M["l2_lots"]["seal_kit_material_codes"])
    recs = ds.raw["material_receipts"]
    hot = M["f4_m202_scrap"]["hot_lot"]
    hr = ds.receipts.get(hot, {}) if hot else {}
    rep.check(sec, "expedited alternate lot received Tue 2026-11-17 with incoming_qc = conditional (A7)",
              hr.get("received_date") == "2026-11-17" and hr.get("incoming_qc") == "conditional",
              f"{hot}: {hr.get('received_date')} {hr.get('incoming_qc')} {hr.get('supplier_id')}", "2026-11-17 conditional")
    usual = [r for r in recs if r["material_code"] in seal and r["received_date"] == "2026-11-19"]
    rep.check(sec, "usual supplier's late seal-kit lot received Thu 2026-11-19, promised ~Nov 12 (soft)",
              any(r["promised_date"] < r["received_date"] and "2026-11-10" <= r["promised_date"] <= "2026-11-14" and r["supplier_id"] != hr.get("supplier_id") for r in usual),
              [(r["material_lot_id"], r["supplier_id"], r["promised_date"], r["received_date"]) for r in usual], "promised ~11-12, received 11-19", hard=False)
    alt_sep = [r for r in recs if r["supplier_id"] == hr.get("supplier_id") and r["material_lot_id"] != hot and r["received_date"][:7] == "2026-09"]
    rep.check(sec, "alternate supplier has an earlier normal lot in September (A7)", bool(alt_sep),
              [(r["material_lot_id"], r["received_date"], r["incoming_qc"]) for r in alt_sep], ">= 1", hard=False)
    cond_bg = [r for r in recs if r["incoming_qc"] == "conditional" and r["material_lot_id"] != hot]
    rep.check(sec, ">= 3 background conditional receipts across materials (A7)", len(cond_bg) >= 3 and len({r["material_code"] for r in cond_bg}) >= 2,
              f"{len(cond_bg)} lots, materials {sorted({r['material_code'] for r in cond_bg})}", ">= 3, >= 2 materials")
    lots = M["l2_lots"]["lots"]
    cond_seal_base = [l for l, v in lots.items() if l != hot and v["receipt"]["incoming_qc"] == "conditional" and v["receipt"]["material_code"] in seal
                      and v["m202_first_date"] and v["m202_first_date"] <= "2026-11-01" and fx(v["m202_scrap_rate"]) is not None and fx(v["m202_scrap_rate"]) < Fraction(3, 100)]
    rep.check(sec, "a conditional seal-kit lot used on L2 in baseline with normal leak rate (A7)", bool(cond_seal_base),
              [(l, lots[l]["m202_scrap_rate"]["value"][:6]) for l in cond_seal_base], ">= 1")

    sec = "F4"
    f4 = M["f4_m202_scrap"]
    cur = f4["current"]
    rep.check(sec, "hot lot identified on M202 current window", hot is not None, hot, "a lot")
    if hot:
        bs = {k: (fx(v["rate"]), v["produced"]) for k, v in cur["by_shift"].items()}
        worst_s = max(bs, key=lambda k: bs[k][0])
        rep.check(sec, "1-D trap: S3 is the worst M202 shift (current)", worst_s == "S3", {k: f"{pct(v[0],2)} (n={v[1]})" for k, v in bs.items()}, "S3 worst")
        bo = {k: (fx(v["rate"]), v["produced"]) for k, v in cur["by_operator"].items() if v["produced"] >= 100}
        worst_o = max(bo, key=lambda k: bo[k][0]) if bo else None
        rep.check(sec, "1-D trap: OP-207 is the worst M202 operator (current, n>=100)", worst_o == OP_207, {k: f"{pct(v[0],2)} (n={v[1]})" for k, v in bo.items()}, "OP-207 worst")
        z = f4["z_tests"]
        rep.add(sec, "1-D z: S3 vs other shifts / OP-207 vs others (info)", "INFO", f"{z['S3_vs_other_shifts']['z']} / {z['OP207_vs_other_operators']['z']}", "")
        lcs = cur.get("lot_class_x_shift", {})
        hot_cells = {k.split("|")[1]: (fx(v["rate"]), v["produced"], v["runs"]) for k, v in lcs.items() if k.startswith("hot_lot|")}
        oth_rate = fx(cur["by_lot_class"]["other_lots"]["rate"])
        rep.check(sec, "2-D: hot lot rate >= 5% on every shift that used it (>= 2 shifts)", len(hot_cells) >= 2 and all(v[0] >= Fraction(5, 100) for v in hot_cells.values()),
                  {k: f"{pct(v[0],2)} (n={v[1]}, runs={v[2]})" for k, v in sorted(hot_cells.items())}, ">= 5% each")
        rep.check(sec, "2-D: hot lot rate ~9-10% on every shift (soft 7-12%)", all(Fraction(7, 100) <= v[0] <= Fraction(12, 100) for v in hot_cells.values()),
                  {k: pct(v[0], 2) for k, v in hot_cells.items()}, "7-12%", hard=False)
        # V8: natural binomial noise across shifts: rates within 7-12% and not suspiciously uniform (chi2 p <= 0.99).
        tab = {k.split("|")[1]: (v["scrap"], v["produced"]) for k, v in lcs.items() if k.startswith("hot_lot|")}
        chi, dof, pchi = chi2_homogeneity(tab)
        rep.check(sec, "V8: hot-lot shift rates within 7-12% and chi2 homogeneity across shifts not too uniform (p <= 0.99)",
                  len(tab) >= 2 and all(Fraction(7, 100) <= Fraction(s, n) <= Fraction(12, 100) for s, n in tab.values()) and pchi <= 0.99,
                  f"{ {k: f'{s}/{n}={s / n * 100:.2f}%' for k, (s, n) in sorted(tab.items())} } chi2={chi:.4f} df={dof} p={pchi:.4f}",
                  "each 7-12%, p <= 0.99")
        # V9: relief coverage on M202 in the current window: >= 1 S3 hot-lot shift worked by someone other than OP-207,
        # and the relief share of M202 machine-shifts 5-20% (regular operator = baseline modal operator per shift).
        m202 = [r for r in ds.runs if r["machine_id"] == M202]
        reg = {}
        for sh in SHIFT_IDX:
            c = {}
            for r in m202:
                if r["shift"] == sh and ds.in_window(r["date"], "baseline"):
                    c[r["operator_id"]] = c.get(r["operator_id"], 0) + 1
            reg[sh] = max(c, key=c.get) if c else None
        ms = {}
        for r in m202:
            if ds.in_window(r["date"], "current"):
                ms.setdefault((r["date"], r["shift"]), set()).add(r["operator_id"])
        relief = sorted(k for k, ops in ms.items() if ops - {reg[k[1]]})
        share = len(relief) / len(ms) if ms else 0.0
        s3_hot_relief = sorted({(r["date"], r["operator_id"]) for r in m202 if r["material_lot_id"] == hot and r["shift"] == "S3"
                                and ds.in_window(r["date"], "current") and r["operator_id"] != OP_207})
        rep.check(sec, "V9: M202 relief: >= 1 current S3 hot-lot shift by a non-OP-207 operator, relief share 5-20%",
                  bool(s3_hot_relief) and 0.05 <= share <= 0.20,
                  f"S3 hot-lot relief {s3_hot_relief}; relief shifts {len(relief)}/{len(ms)} = {share * 100:.1f}% "
                  f"(regulars {reg}); by shift { {sh: sum(1 for k in relief if k[1] == sh) for sh in SHIFT_IDX} }",
                  ">= 1 and 5-20%")
        lco = cur.get("lot_class_x_operator", {})
        hot_ops = {k.split("|")[1]: (fx(v["rate"]), v["produced"]) for k, v in lco.items() if k.startswith("hot_lot|") and v["produced"] >= 50}
        rep.check(sec, "2-D: hot lot rate >= 5% for every operator with n >= 50", bool(hot_ops) and all(v[0] >= Fraction(5, 100) for v in hot_ops.values()),
                  {k: f"{pct(v[0],2)} (n={v[1]})" for k, v in hot_ops.items()}, ">= 5%")
        for name, key_ in (("S3 vs other shifts", "other_lots_S3_vs_other_shifts"), ("OP-207 vs others", "other_lots_OP207_vs_other_operators")):
            t = z[key_]
            dpp = fx(t["diff"]) * 100 if t["diff"] else Fraction(0)
            zz = float(t["z"]) if t["z"] else 0.0
            exon = not (dpp >= Fraction(1, 4) and zz >= 2)
            rep.check(sec, f"2-D exoneration on other lots: {name} not materially worse", exon,
                      f"{t['group1']['rate']['value'][:6]} vs {t['group2']['rate']['value'][:6]} ({fnum(dpp,3)} pp, z={zz:+.2f})", "not (>= 0.25 pp and z >= 2)")
        op_oth = lco.get(f"other_lots|{OP_207}")
        r = fx(op_oth["rate"]) if op_oth else None
        rep.check(sec, "OP-207 on other lots ~1.5-2% (soft 1-2.5%)", r is not None and Fraction(1, 100) <= r <= Fraction(25, 1000), pct(r, 2), "1-2.5%", hard=False)
        hl_rate = fx(cur["by_lot_class"]["hot_lot"]["rate"])
        rep.check(sec, "hot lot rate ~9-10% (soft 8-11%)", Fraction(8, 100) <= hl_rate <= Fraction(11, 100), pct(hl_rate, 2), "8-11%", hard=False)
        rep.check(sec, "other lots rate ~1.5-2% (soft 1.2-2.3%)", Fraction(12, 1000) <= oth_rate <= Fraction(23, 1000), pct(oth_rate, 2), "1.2-2.3%", hard=False)
        u = f4["hot_lot_usage"]
        s3 = fx(u["s3_share"])
        rep.check(sec, "hot lot S3 usage share ~65% (soft 55-75%)", Fraction(55, 100) <= s3 <= Fraction(75, 100), pct(s3, 1), "55-75%", hard=False)
        rep.check(sec, "hot lot >= 3 non-S3 runs and >= 150 non-S3 units (A7)", u["non_s3_runs"] >= 3 and u["non_s3_units"] >= 150, f"{u['non_s3_runs']} runs, {u['non_s3_units']} units", ">= 3, >= 150")
        rep.check(sec, "hot lot used ~Nov 17-27 (soft)", u["first_date"] >= "2026-11-17" and u["last_date"] <= "2026-11-29", f"{u['first_date']}..{u['last_date']}", "2026-11-17..~27", hard=False)
        dm = f4["defect_mix_current"]
        hs_, os_ = fx(dm.get("hot_lot", {}).get("hydro_leak_share")), fx(dm.get("other_lots", {}).get("hydro_leak_share"))
        rep.check(sec, "defect mix shifts to HYDRO_LEAK on the hot lot", hs_ is not None and os_ is not None and hs_ > os_, f"{pct(hs_,1)} vs {pct(os_,1)}", "hot > other")
    opc = f4["m202_s3_operator_baseline"]
    cnt = opc["run_counts"]
    reg = max(cnt, key=cnt.get) if cnt else None
    rep.check(sec, "OP-207 is the regular M202 S3 operator from the start of baseline (A7)", reg == OP_207 and OP_207 in opc["first_week_operators"],
              f"top={reg} {cnt}, first week {opc['first_week_operators']}", "OP-207")
    cal_wo = [w for w in ds.raw["maintenance_work_orders"] if w["machine_id"] == M202 and w["wo_type"] == "CAL" and "2026-11-09" <= w["created_ts"][:10] <= "2026-11-16"]
    rep.check(sec, "decoy: M202 CAL work order ~Nov 12, closed (soft)", any(w["closed_ts"].strip() and w["status"].lower() != "open" for w in cal_wo),
              [(w["work_order_id"], w["created_ts"], w["status"]) for w in cal_wo], "closed CAL ~11-12", hard=False)

    sec = "F5"
    pb, pc, pp = (K(M, w, "machine", M302, "performance") for w in ("baseline", "current", "post_f5"))
    ppre = K(M, "current_pre_f5", "machine", M302, "performance")
    dfull, dpost = (pc - pb) * 100, (pp - pb) * 100
    rep.check(sec, "M302 performance drop post-onset is material (<= -1.5 pp)", dpost <= Fraction(-3, 2), f"{pct(pb)} -> {pct(pp)} ({fnum(dpost,3)} pp)", "<= -1.5 pp")
    rep.check(sec, "M302 post-onset drop ~6 pp (soft 4.5-7.5)", Fraction(-15, 2) <= dpost <= Fraction(-9, 2), fnum(dpost, 3), "-7.5..-4.5", hard=False)
    rep.check(sec, "M302 full-window drop ~4 pp (soft 3-5)", -5 <= dfull <= -3, fnum(dfull, 3), "-5..-3", hard=False)
    rep.check(sec, "M302 Nov 2-10 performance within 1.5 pp of baseline (soft)", abs((ppre - pb) * 100) < Fraction(3, 2), fnum((ppre - pb) * 100, 3), "|d| < 1.5", hard=False)
    cells = []
    for sh in SHIFT_IDX:
        b, p = K(M, "baseline", "machine_shift", f"{M302}|{sh}", "performance"), K(M, "post_f5", "machine_shift", f"{M302}|{sh}", "performance")
        cells.append((sh, (p - b) * 100 if b and p else None))
    for sk in sorted({r["sku_id"] for r in ds.runs if r["machine_id"] == M302}):
        b, p = K(M, "baseline", "machine_sku", f"{M302}|{sk}", "performance"), K(M, "post_f5", "machine_sku", f"{M302}|{sk}", "performance")
        cells.append((sk, (p - b) * 100 if b and p else None))
    rep.check(sec, "M302 drop on every shift and both PK SKUs (each <= -1.5 pp)", all(v is not None and v <= Fraction(-3, 2) for _, v in cells),
              {k: fnum(v, 2) for k, v in cells}, "each <= -1.5 pp")
    prof = M["machine_profiles"][M302]
    b, p = prof["baseline"], prof["post_f5"]
    da = (fx(p["kpis"]["availability"]) - fx(b["kpis"]["availability"])) * 100
    rep.check(sec, "no correlate: M302 availability change < 1.5 pp", abs(da) < Fraction(3, 2), f"{fnum(da,3)} pp", "|d| < 1.5")
    pb_h, pp_h = fx(b["planned_busy_min"]) / 60, fx(p["planned_busy_min"]) / 60
    z = poisson_z(b["non_changeover_events"], pb_h, p["non_changeover_events"], pp_h)
    rep.check(sec, "no correlate: M302 non-changeover event rate unchanged (|z| < 2)", abs(z) < 2, f"{b['non_changeover_events']}/{fnum(pb_h,0)}h -> {p['non_changeover_events']}/{fnum(pp_h,0)}h z={z:+.2f}", "|z| < 2")
    dm_ = (fx(p["non_changeover_min_per_planned_hour"]) - fx(b["non_changeover_min_per_planned_hour"])) / 60 * 100
    rep.check(sec, "no correlate: M302 non-changeover downtime share change < 1.5 pp", abs(dm_) < Fraction(3, 2), f"{fnum(dm_,3)} pp", "|d| < 1.5")
    rb_h, rp_h = fx(b["run_min"]) / 60, fx(p["run_min"]) / 60
    z = poisson_z(b["short_stops"], rb_h, p["short_stops"], rp_h)
    rep.check(sec, "no correlate: M302 short stops per run hour unchanged (|z| < 2)", abs(z) < 2, f"{b['short_stops']}/{fnum(rb_h,0)}h -> {p['short_stops']}/{fnum(rp_h,0)}h z={z:+.2f}", "|z| < 2")
    e = M["comparisons"]["baseline_vs_post_f5"][f"machine:{M302}"]
    sv = fx(e["scrap_rate_delta_pp"])
    zs_ = float(e["scrap_rate_z"] or 0)
    rep.check(sec, "no correlate: M302 scrap rate not materially changed (A4)", not (abs(sv) >= Fraction(1, 4) and abs(zs_) >= 2), f"{fnum(sv,3)} pp z={zs_:+.2f}", "not material")
    new_codes = set(p["minutes_by_reason_code"]) - set(b["minutes_by_reason_code"])
    rep.check(sec, "no correlate: no new M302 downtime reason codes after onset", not new_codes, sorted(new_codes) or "none", "none")
    wo = [x for x in p["work_orders_created"] if not x.endswith(":PM")]
    rep.check(sec, "no correlate: no non-PM M302 work orders created after onset", not wo, wo or "none", "none")
    z = poisson_z(b["notes"], b["workdays"], p["notes"], p["workdays"])
    rep.check(sec, "no correlate: M302 note rate unchanged (|z| < 2)", abs(z) < 2, f"{b['notes']}/{b['workdays']}d -> {p['notes']}/{p['workdays']}d z={z:+.2f}", "|z| < 2")
    # A8: M302 ideal capacity >= 1.08 x M301 effective rate (baseline mix)
    m301 = [r for r in ds.runs if r["machine_id"] == M301 and ds.in_window(r["date"], "baseline")]
    prod = sum(r["produced_units"] for r in m301)
    eff = Fraction(prod * 60) / sum(r["run_min"] for r in m301) if m301 else None
    need = sum(ds.ideal.get((M302, r["sku_id"]), Fraction(0)) * r["produced_units"] for r in m301)
    cap = Fraction(prod * 60) / need if need else None
    rep.check(sec, "A8: M302 ideal capacity >= 1.08 x M301 effective rate", cap is not None and eff and cap >= Fraction(108, 100) * eff,
              f"cap {fnum(cap,2)} u/h vs M301 {fnum(eff,2)} u/h (x{fnum(cap/eff,3) if cap and eff else None})", ">= x1.08")

    sec = "N1"
    e = M["comparisons"]["baseline_vs_current"][f"machine:{M301}"]
    mat = material_cal(e, "machine")
    rep.check(sec, "M301 baseline vs current: no material change (null-calibrated thresholds, R3-1)", not mat, mat or "none", "none")
    rep.add(sec, "M301 baseline vs current under fixed A4 thresholds (info)", "INFO", material(e) or "none", "")
    pm = [s for s in ds.stops if s["machine_id"] == M301 and s["stop_type"] == "PM" and ds.in_window(s["date"], "current")]
    rep.check(sec, "M301 has a planned PM in the current window", bool(pm), [(s["date"], s["shift"], str(s["duration_min"])) for s in pm], ">= 1")
    e5 = M["comparisons"]["baseline_vs_post_f5"][f"machine:{M301}"]
    rep.check(sec, "M301 baseline vs Nov 11-29: no material change (calibrated, R3-1)", not material_cal(e5, "machine"),
              material_cal(e5, "machine") or "none", "none")

    sec = "N3"
    co = M["comparisons"]["h1_vs_h2"]
    flagged = {k: material_cal(v, k.split(":")[0]) for k, v in co.items() if k.split(":")[0] in ("line", "machine") and material_cal(v, k.split(":")[0])}
    rep.check(sec, "baseline halves: no material change on any line or machine (null-calibrated thresholds, R3-1)", not flagged, flagged or f"0 of {sum(1 for k in co if k.split(':')[0] in ('line','machine'))}", "0")
    fa4 = {k: material(v) for k, v in co.items() if k.split(":")[0] in ("line", "machine") and material(v)}
    rep.add(sec, "baseline halves under fixed A4 thresholds (info)", "INFO", fa4 or "none", "")
    e = co["line:L1"]
    ds_, du = fx(e["scrap_rate_delta_pp"]), fx(e["units_per_run_hour_rel_change"])
    rep.check(sec, "A4: L1 halves |d scrap| < 0.15 pp and |d units/run-h| < 1.5%", abs(ds_) < Fraction(15, 100) and abs(du) < Fraction(15, 1000), f"{fnum(ds_,4)} pp, {pct(du,3)}", "< 0.15 pp, < 1.5%")
    return flagged


def conservation(ds, M, rep: Report, sec: str, folder: str):
    """V6: unit conservation through the L2 and L3 buffers, buffer capacity from the data dictionary, and seal-kit
    on-hand stock during the F3 stock-out stops."""
    dd = os.path.join(folder, "DATA_DICTIONARY.md")
    stated = parse_buffer_statements(open(dd, encoding="utf-8").read()) if os.path.exists(dd) else {}
    key = lambda r: (r["date"], SHIFT_IDX[r["shift"]])
    out = {"stated": stated}

    def flows(up, down):
        inn, outf = {}, {}
        for r in ds.runs:
            if r["machine_id"] == up:
                inn[key(r)] = inn.get(key(r), 0) + r["good_units"]
            elif r["machine_id"] == down:
                outf[key(r)] = outf.get(key(r), 0) + r["produced_units"]
        return inn, outf
    for line_id, up, down, need_cap in (("L3", M301, M302, True), ("L2", M201, M202, False)):
        st = stated.get(line_id, {})
        cap, opening = st.get("capacity"), st.get("opening")
        if need_cap and cap is None:
            rep.add(sec, f"V6: {line_id} buffer capacity stated in DATA_DICTIONARY.md", "FAIL",
                    f"no capacity statement found in the {line_id} material-flow text: {st.get('text', '(dictionary missing)')[:150]!r}",
                    "e.g. '... capacity N units'")
        elif cap is not None:
            rep.add(sec, f"V6: {line_id} buffer capacity stated in DATA_DICTIONARY.md", "PASS", f"capacity {cap}; opening {opening}", "stated")
        inn, outf = flows(up, down)
        ser = wip_series(inn, outf, opening or 0)
        v = wip_violations(ser, cap)
        rep.check(sec, f"V6: {line_id} cumulative {down} units <= cumulative {up} good + opening WIP at every shift end",
                  v["first_negative"] is None,
                  f"opening {opening or 0}{' (not stated; 0 assumed)' if opening is None else ''}; min WIP {v['min']}; first negative {v['first_negative']}",
                  "WIP >= 0")
        if cap is not None:
            rep.check(sec, f"V6: {line_id} buffer WIP <= stated capacity {cap}", v["first_over"] is None,
                      f"max WIP {v['max']}; first over {v['first_over']}", f"<= {cap}")
        elif not need_cap:
            rep.add(sec, f"V6: {line_id} buffer capacity (info)", "INFO", f"not stated; max WIP {v['max']}", "")
        # G4 context: baseline output per planned hour of the downstream machine vs good output of the upstream one
        b = lambda m, f_: sum(r[f_] for r in ds.runs if r["machine_id"] == m and ds.in_window(r["date"], "baseline"))
        ratio_ = (Fraction(b(down, "produced_units")) / b(down, "planned_busy_min")) / (Fraction(b(up, "good_units")) / b(up, "planned_busy_min")) if b(up, "good_units") else None
        cur_max = max((w for k, w in ser if k[0] >= "2026-11-02"), default=None)
        base_max = max((w for k, w in ser if k[0] < "2026-11-02"), default=None)
        rep.add(sec, f"{line_id} flow balance (info): baseline {down} output/planned-h over {up} good/planned-h; WIP max baseline / current",
                "INFO", f"x{fnum(ratio_, 4)}; WIP max {base_max} / {cur_max}", "G4: L3 x1.00-1.03")
        out[line_id] = {"capacity": cap, "opening": opening, "min_wip": v["min"], "max_wip": v["max"],
                        "first_negative": v["first_negative"], "first_over": v["first_over"],
                        "baseline_flow_ratio": fnum(ratio_, 4), "wip_max_baseline": base_max, "wip_max_current": cur_max}
    # Seal-kit on-hand stock during each F3 stock-out stop (M201 MAT-WAIT incidents on episode days, V10 rule; stops
    # whose note names another material code are excluded). Threshold: one shift's usage = baseline mean M201 units
    # per machine-shift.
    seal = set(M["l2_lots"]["seal_kit_material_codes"])
    epi_days = set(M["f3_mat_wait"][M201]["episode"]["days"])
    rec = [{"lot": r["material_lot_id"], "material": r["material_code"], "received_date": r["received_date"],
            "qty": int(Fraction(r["qty_received"]))} for r in ds.raw["material_receipts"]
           if r["material_code"] in seal and r["incoming_qc"] != "rejected"]
    usage = [(key(r), r["material_lot_id"], r["produced_units"]) for r in ds.runs if r["machine_id"] == M201]
    bm = [r for r in ds.runs if r["machine_id"] == M201 and ds.in_window(r["date"], "baseline")]
    per_shift = Fraction(sum(r["produced_units"] for r in bm), max(1, len({key(r) for r in bm})))
    first_piece = {}
    for e in sorted(ds.events, key=lambda e: e["start_ts"]):
        first_piece.setdefault(e["incident_id"] or e["event_id"], e)
    other_codes = re.compile(r"\b(?!(?:" + "|".join(map(re.escape, seal)) + r")\b)[A-Z]{2,4}-\d{2,4}\b") if seal else None
    # The material a stop waits for is the seal-kit code its note names. With separate kits per product family (G8),
    # the run a stop is booked to may use the other family's kit (the cell switches family during a stock-out), so
    # the run's lot does not identify the missing material. Unnoted episode stops take the episode's material when
    # the episode's notes name exactly one seal-kit code; otherwise the run's lot material.
    seal_re = re.compile(r"\b(" + "|".join(map(re.escape, sorted(seal))) + r")\b") if seal else None
    cand = [e for e in first_piece.values() if e["machine_id"] == M201 and e["reason_code"] == MAT_WAIT and e["date"] in epi_days
            and not (other_codes and e.get("note") and other_codes.search(e["note"]))]
    named = {m_.group(1) for e in cand if e.get("note") and seal_re for m_ in [seal_re.search(e["note"])] if m_}
    epi_mat = next(iter(named)) if len(named) == 1 else None
    stops = []
    for e in cand:
        r = ds.run_by_id[e["run_id"]]
        m_ = seal_re.search(e["note"]) if (seal_re and e.get("note")) else None
        mat = m_.group(1) if m_ else (epi_mat or ds.receipts.get(r["material_lot_id"], {}).get("material_code"))
        oh, by_lot = on_hand_at_shift_start(rec, usage, key(r), mat)
        stops.append((e["incident_id"] or e["event_id"], e["start_ts"], r["shift"], oh, {k: v for k, v in by_lot.items() if v}, mat,
                      "note" if m_ else ("episode" if epi_mat else "run lot")))
    bad = [s for s in stops if s[3] > per_shift]
    if not epi_days:
        rep.add(sec, "V6: seal-kit on hand <= one shift's usage during every stock-out MAT-WAIT stop", "INFO" if sec != "conserv" else "FAIL",
                "no MAT-WAIT episode days", "episode present" if sec == "conserv" else "")
    else:
        rep.check(sec, "V6: seal-kit on hand <= one shift's usage during every stock-out MAT-WAIT stop (episode days)",
                  bool(stops) and not bad,
                  f"{len(stops)} stops (material: {sorted({(s[5], s[6]) for s in stops})}); max on hand {max((s[3] for s in stops), default=None)}; over: {[(s[1], s[2], s[5], s[3], s[4]) for s in bad[:3]]}",
                  f"<= {fnum(per_shift, 1)} units (baseline M201 units per shift)")
    out["seal_kit_stops"] = [{"incident": s[0], "start_ts": s[1], "shift": s[2], "material": s[5], "material_from": s[6],
                              "on_hand": s[3], "by_lot": s[4]} for s in stops]
    out["one_shift_usage"] = fnum(per_shift, 1)
    return out


def null_twin_checks(N, rep: Report, fa=None):
    """N2 on the single null twin. Post-build round 2: G1 makes the twin an independent, unconditioned forward
    simulation, so A4-material changes can arise from noise alone; requiring exactly zero would require selecting a
    lucky seed, i.e. conditioning, which G1 forbids. The hard check is therefore that the twin is not noisier than the
    null model: its number of A4-material tests is <= the 95th percentile over the K independent null runs (V3). The
    strict zero count is still reported, and the twin's noise-material changes are listed for N2 grading (an agent that
    reports them is not raising a false alarm). Without the K-run distribution the strict zero rule applies."""
    sec = "N2"
    total, flagged = 0, {}
    for cname in ("baseline_vs_current", "h1_vs_h2"):
        for k, v in N["comparisons"][cname].items():
            if k.split(":")[0] in ("line", "machine"):
                total += 1
                m = material_cal(v, k.split(":")[0])
                if m:
                    flagged[f"{cname}/{k}"] = m
    out = {"comparisons_checked": total, "material": flagged, "thresholds": "null-calibrated (R3-1)"}
    if fa is None or not fa.get("flagged_tests_by_seed"):
        rep.check(sec, "null twin: zero material changes on lines and machines (A4; no K-run null distribution available)", not flagged,
                  flagged or f"0 of {total}", "0")
        return out
    counts = list(fa["flagged_tests_by_seed"].values())
    q95 = empirical_quantile(counts, 0.95)
    out.update({"null_k_flagged_tests": sorted(counts), "null_k_q95": q95})
    rep.add(sec, "null twin: material changes on lines and machines (strict-zero count; noise-material, not false alarms)", "INFO",
            flagged or f"0 of {total}", "0 under the pre-G1 shared-baseline twin")
    rep.check(sec, "null twin not noisier than the null model: A4-material tests <= 95th percentile of K independent null runs (V3)",
              len(flagged) <= q95, f"twin {len(flagged)} of {total}; K-run counts {sorted(counts)} (q95 = {q95})", f"<= {q95}")
    return out


# --- 4. Leakage audits ------------------------------------------------------------------------
TOKENS = ["scenario", "fault", "inject", "anomaly", "planted", "decoy", "label", "truth", "root cause", "ground", "simulate", "effect"]


def label_allowed(text: str, context: str) -> bool:
    """'label' is legitimate for the pack & label process (machine type, M302, LABEL defect codes)."""
    t = text.lower()
    return bool(re.search(r"pack\s*(&|and)\s*label", t) or re.search(r"label(l?ing|er|s)?", t) and
                (context in ("machine_type", "line_name", "description", "defect_code", "subsystem", "doc_label_ok")))


def token_hits(text: str, context: str):
    hits = []
    for tok in TOKENS:
        for mm in re.finditer(r"(?<![a-z])" + re.escape(tok), text, re.I):
            if tok == "label" and label_allowed(text, context):
                continue
            hits.append(tok)
    return hits


def scope(machine, line, d, ctx_hot=None):
    """True when (machine/line, date) falls inside a planted fact's scope."""
    if not d:
        return False
    cur = "2026-11-02" <= d <= "2026-11-29"
    if machine in (M101, M102) and cur:
        return True
    if machine == M201 and "2026-11-12" <= d <= "2026-11-19":
        return True
    if machine == M202 and "2026-11-11" <= d <= "2026-11-29":
        return True
    if machine == M302 and d >= "2026-11-11":
        return True
    if not machine and line == "L1" and cur:
        return True
    if not machine and line == "L2" and "2026-11-12" <= d <= "2026-11-29":
        return True
    if not machine and line == "L3" and d >= "2026-11-11":
        return True
    return False


def template_of(text: str) -> str:
    t = re.sub(r"\d{4}-\d{2}-\d{2}(T\d{2}:\d{2})?", "<DATE>", text)
    t = re.sub(r"\b\d{1,2}:\d{2}\b", "<TIME>", t)
    t = re.sub(r"\b[A-Z][A-Z0-9]*(-[A-Z0-9]+)*-?\d+[A-Z0-9-]*\b", "<ID>", t)
    t = re.sub(r"\d+(\.\d+)?", "<N>", t)
    return re.sub(r"\s+", " ", t).strip()


def one_off_templates(path=RUBRIC) -> set[str]:
    """Note templates allowlisted in rubric.json as intended one-off evidence (round-1 decision: exactly one,
    the L1 tooling / feeds-and-speeds change note under F1)."""
    if not os.path.exists(path):
        return set()
    rub = json.load(open(path, encoding="utf-8"))
    out = set()
    for f in rub.get("facts", []):
        ev = f.get("intended_one_off_evidence")
        if ev and ev.get("note_template"):
            out.add(ev["note_template"])
    if len(out) > 1:
        raise ValueError(f"rubric allowlists {len(out)} one-off note templates; exactly one is permitted")
    return out


def template_exclusivity(tmpl: dict, allow: set[str]) -> tuple[list, list]:
    """tmpl: {template: {'in': n_inside_planted_scope, 'out': n_outside, ...}}.
    Returns (templates only inside planted scopes and not allowlisted, allowlisted templates actually present)."""
    if len(allow) > 1:
        raise ValueError("exactly one one-off note template may be allowlisted")
    only_in = [(t, x["in"]) for t, x in tmpl.items() if x["in"] > 0 and x["out"] == 0 and t not in allow]
    seen = sorted(t for t in allow if t in tmpl)
    return only_in, seen


def leakage(ds, M, folder, rep: Report, null_M, out_dir=OUT_DIR):
    sec = "leak"
    # Folder contents (A9)
    present = set(os.listdir(folder))
    expected = {f + ".csv" for f in EXPECTED_FILES} | {"README_SYNTHETIC.md", "DATA_DICTIONARY.md"}
    extra = sorted(present - expected)
    rep.check(sec, "dataset folder holds only the 13 CSVs + README_SYNTHETIC.md + DATA_DICTIONARY.md", not extra and expected <= present,
              f"extra {extra}, missing {sorted(expected - present)}", "exact set")
    sib = os.path.join(os.path.dirname(folder), os.path.basename(folder) + "_null")
    rep.check(sec, "null twin not a visible sibling of the dataset (A9)", not os.path.exists(sib), sib if os.path.exists(sib) else "absent", "absent")
    # Forbidden tokens: file names, headers, IDs, enum codes (strict)
    ENUM_COLS = {"line_name", "machine_type", "product_family", "day_type", "shift", "reason_code", "reason_group", "stop_type",
                 "defect_code", "wo_type", "subsystem", "status", "customer_region", "material_code", "uom", "incoming_qc",
                 "author_role", "home_shift"}
    hits = []
    for f in present:
        hits += [(f, "filename", h) for h in token_hits(f, "filename")]
    for f, rows in ds.raw.items():
        if not rows:
            continue
        for h in rows[0].keys():
            hits += [(f, "header", h, t) for t in token_hits(h, "header")]
        for col in rows[0].keys():
            if col.endswith("_id") or col in ENUM_COLS:
                vals = {r[col] for r in rows if r[col]}
                for v in vals:
                    ctx = "description" if (f == "products" and col == "description") else col
                    if f == "maintenance_work_orders" and col == "description":
                        ctx = "free_text"
                    hits += [(f, col, v, t) for t in token_hits(v, ctx)]
    rep.check(sec, "forbidden tokens: file names, headers, IDs, enum codes (strict)", not hits, hits[:8] or "none", "none")
    # V4: maintenance_work_orders.description is scanned too (strict). 'label' is legitimate on the pack & label machine.
    pack = {m for m, r in ds.machines.items() if "pack" in r.get("machine_type", "").lower()}
    wh = []
    for w in ds.raw["maintenance_work_orders"]:
        ctx = "description" if w["machine_id"] in pack else "free_text"
        wh += [(w["work_order_id"], t, w["description"][:60]) for t in token_hits(w["description"], ctx)]
    rep.check(sec, "forbidden tokens in maintenance_work_orders.description (strict, V4)", not wh, wh[:6] or "none", "none")
    # Docs
    for doc in ("DATA_DICTIONARY.md", "README_SYNTHETIC.md"):
        p = os.path.join(folder, doc)
        if not os.path.exists(p):
            rep.add(sec, f"{doc} present", "FAIL", "missing", "present")
            continue
        dh = []
        for ln, line in enumerate(open(p, encoding="utf-8"), 1):
            ctx = "doc_label_ok" if re.search(r"M302|pack|LABEL_|label_|defect", line, re.I) else "doc"
            dh += [(ln, t, line.strip()[:80]) for t in token_hits(line, ctx)]
        rep.check(sec, f"forbidden tokens in {doc} (strict)", not dh, dh[:5] or "none", "none")
    rp = os.path.join(folder, "README_SYNTHETIC.md")
    if os.path.exists(rp):
        txt = open(rp, encoding="utf-8").read()
        paths = re.findall(r"datagen|[\w./-]+\.py\b|\bsrc/|generator/|evaluation/", txt, re.I)
        rep.check(sec, "README names no generator path (A9)", not paths, paths or "none", "none")
        rep.check(sec, "README states synthetic and gives the seed", bool(re.search(r"synthetic", txt, re.I) and re.search(r"seed", txt, re.I)),
                  "synthetic+seed found" if re.search(r"seed", txt, re.I) else "seed missing", "both")
    # Uniform ID formats
    def shape(v):
        return re.sub(r"[A-Za-z]", "A", re.sub(r"\d", "9", v))
    shp = {}
    for f, rows in ds.raw.items():
        if not rows:
            continue
        for col in rows[0].keys():
            if col.endswith("_id") and col not in ("machine_id", "line_id", "sku_id", "upstream_machine_id"):
                s = {}
                for r in rows:
                    if r[col]:
                        s.setdefault(shape(r[col]), 0)
                        s[shape(r[col])] += 1
                if len(s) > 1:
                    shp[f"{f}.{col}"] = s
    rep.check(sec, "uniform ID formats (one shape per ID column)", not shp, shp or "uniform", "1 shape each")
    # Enum exclusivity (A10)
    hot = M["f4_m202_scrap"]["hot_lot"]
    excl = []

    def excl_check(name, items):
        """items: list of (value, planted_bool)."""
        inside, outside = {}, {}
        for v, p in items:
            (inside if p else outside)[v] = 1
        only = sorted(set(inside) - set(outside))
        if only:
            excl.append((name, only))
    excl_check("reason_code", [(e["reason_code"], scope(e["machine_id"], None, e["date"])) for e in ds.events])
    excl_check("reason_group", [(e["reason_group"], scope(e["machine_id"], None, e["date"])) for e in ds.events])
    runs = ds.run_by_id
    excl_check("defect_code", [(q["defect_code"], scope(runs[q["run_id"]]["machine_id"], None, runs[q["run_id"]]["date"]) or runs[q["run_id"]]["material_lot_id"] == hot)
                               for q in ds.rejects if q["run_id"] in runs])
    seal = set(M["l2_lots"]["seal_kit_material_codes"])
    planted_lots = {hot} | {r["material_lot_id"] for r in ds.raw["material_receipts"] if r["material_code"] in seal and r["received_date"] == "2026-11-19"}
    excl_check("incoming_qc", [(r["incoming_qc"], r["material_lot_id"] in planted_lots) for r in ds.raw["material_receipts"]])
    excl_check("supplier_id", [(r["supplier_id"], r["material_lot_id"] in planted_lots) for r in ds.raw["material_receipts"]])

    def wo_planted(w):
        d = w["created_ts"][:10]
        return ((w["machine_id"] == M102 and d >= "2026-11-12") or (w["machine_id"] == M202 and "2026-11-09" <= d <= "2026-11-16")
                or (w["machine_id"] in (M101, M102) and "2026-10-26" <= d <= "2026-11-10" and w["wo_type"] == "IMP")
                or (w["machine_id"] == M302 and d >= "2026-11-11"))
    excl_check("wo_type", [(w["wo_type"], wo_planted(w)) for w in ds.raw["maintenance_work_orders"]])
    excl_check("status", [(w["status"], wo_planted(w)) for w in ds.raw["maintenance_work_orders"]])
    l1 = sorted({r["sku_id"] for r in ds.runs if r["line_id"] == "L1"}, key=lambda s: ds.ideal.get((M101, s), 0))
    hpx = l1[-1] if l1 else None
    hpx_sizes = sorted(int(o["ordered_units"]) for o in ds.raw["production_orders"] if o["sku_id"] == hpx)
    med = hpx_sizes[len(hpx_sizes) // 2] if hpx_sizes else 0
    tender = lambda o: o["sku_id"] == hpx and "2026-10-05" <= o["order_date"] <= "2026-11-01" and int(o["ordered_units"]) >= 3 * med
    excl_check("customer_region", [(o["customer_region"], tender(o)) for o in ds.raw["production_orders"]])
    rep.check(sec, "enum exclusivity: no code/status/QC/supplier/region/WO type only inside planted facts (A10)", not excl, excl or "none", "none")
    # Note templates (A10) and co-occurrence (spec §6.3)
    notes = [(n["note_text"], n.get("machine_id") or None, n["line_id"], n["date"], "logbook") for n in ds.raw["shift_logbook"]]
    notes += [(e["note"], e["machine_id"], None, e["date"], "event") for e in ds.events if e.get("note")]
    # V4: work-order descriptions join the template review and the exclusivity audit (dated by created_ts).
    notes += [(w["description"], w["machine_id"], None, w["created_ts"][:10], "wo") for w in ds.raw["maintenance_work_orders"] if w["description"].strip()]
    tmpl = {}
    for text, m, line, d, src in notes:
        t = template_of(text)
        x = tmpl.setdefault(t, {"n": 0, "in": 0, "out": 0, "src": set()})
        x["n"] += 1
        x["src"].add(src)
        x["in" if scope(m, line, d) else "out"] += 1
    with open(os.path.join(out_dir, "note_templates.txt"), "w", encoding="utf-8") as f:
        f.write(f"# {len(tmpl)} distinct note templates (logbook + downtime notes + work-order descriptions); count | inside planted scope | outside | source | template\n")
        for t, x in sorted(tmpl.items(), key=lambda kv: -kv[1]["n"]):
            f.write(f"{x['n']:5d} | in {x['in']:4d} | out {x['out']:4d} | {'+'.join(sorted(x['src'])):13s} | {t}\n")
    allow = one_off_templates()
    only_in, allowed_seen = template_exclusivity(tmpl, allow)
    rep.check(sec, "note templates used in planted scopes also occur outside them, except the 1 allowlisted one-off (§6.3)", not only_in,
              f"{len(only_in)} of {len(tmpl)} templates only inside: {only_in[:4]}; allowlisted one-off present: {allowed_seen}", "0")
    rep.add(sec, "note_templates.txt written for human review (A10)", "INFO", f"{len(tmpl)} templates", "evaluation/kaspia_v1/note_templates.txt")
    # Note density per machine-week inside planted scopes vs background range
    weeks = {}
    for n in ds.raw["shift_logbook"]:
        if n.get("machine_id"):
            wk = ds.calendar.get(n["date"], {}).get("iso_week")
            weeks[(n["machine_id"], wk)] = weeks.get((n["machine_id"], wk), 0) + 1
    allweeks = sorted({r["iso_week"] for r in ds.calendar.values()})
    wk_dates = {}
    for d, r in ds.calendar.items():
        if r["day_type"] == "workday":
            wk_dates.setdefault(r["iso_week"], []).append(d)
    bg, pl = [], []
    for m in ds.machines:
        for wk in allweeks:
            if wk not in wk_dates:
                continue
            c = weeks.get((m, wk), 0)
            (pl if any(scope(m, None, d) for d in wk_dates[wk]) else bg).append(((m, wk), c))
    bmax = max((c for _, c in bg), default=0)
    hi = [(k, c) for k, c in pl if c > bmax]
    rep.check(sec, "note density per machine-week in planted scopes within background range (§6.3)", not hi,
              f"background max {bmax}; above: {hi[:5]}", f"<= {bmax}")
    # Multiples of 5 (A10 binomial)
    ins = [e for e in ds.events if scope(e["machine_id"], None, e["date"])]
    outs = [e for e in ds.events if not scope(e["machine_id"], None, e["date"])]
    m5 = lambda e: (e["duration_min"] / 5).denominator == 1
    ki, ko = sum(m5(e) for e in ins), sum(m5(e) for e in outs)
    p0 = ko / len(outs) if outs else 0
    pv = binom_two_sided(ki, len(ins), p0) if ins and 0 < p0 < 1 else 1.0
    rep.check(sec, "multiples of 5 in durations: planted vs background binomial p >= 0.01 (A10)", pv >= 0.01,
              f"inside {ki}/{len(ins)} vs outside {ko}/{len(outs)} p={pv:.4f}", "p >= 0.01")
    for code in (DT_COOL, MAT_WAIT):
        ev = [e for e in ds.events if e["reason_code"] == code]
        k = sum(m5(e) for e in ev)
        pv = binom_two_sided(k, len(ev), p0) if ev and 0 < p0 < 1 else 1.0
        rep.check(sec, f"multiples of 5 in {code} durations vs background (p >= 0.01)", pv >= 0.01, f"{k}/{len(ev)} vs p0={p0:.3f} p={pv:.4f}", "p >= 0.01")
    # Roundness of planted KPI values and hard integers
    vals = {
        "L1 units/run-h baseline": K(M, "baseline", "line", "L1", "units_per_run_hour"),
        "L1 units/run-h current": K(M, "current", "line", "L1", "units_per_run_hour"),
        "L1 scrap baseline": K(M, "baseline", "line", "L1", "scrap_rate"), "L1 scrap current": K(M, "current", "line", "L1", "scrap_rate"),
        "M102 A baseline": K(M, "baseline", "machine", M102, "availability"), "M102 A current": K(M, "current", "machine", M102, "availability"),
        "M101 A current": K(M, "current", "machine", M101, "availability"),
        "L1 OEE baseline": K(M, "baseline", "line", "L1", "oee"), "L1 OEE current": K(M, "current", "line", "L1", "oee"),
        "M302 P baseline": K(M, "baseline", "machine", M302, "performance"), "M302 P current": K(M, "current", "machine", M302, "performance"),
    }
    if hot:
        vals["hot lot scrap rate"] = fx(M["f4_m202_scrap"]["current"]["by_lot_class"]["hot_lot"]["rate"])
    rnd = [k for k, v in vals.items() if v is not None and ((v * 1000).denominator == 1 if "units" not in k else (v * 10).denominator == 1)]
    rep.check(sec, "no planted KPI lands on a round value (0.1 pp / 0.1 u/h grid)", not rnd, rnd or "none", "none")
    ints = []
    for w in ("baseline", "current"):
        for m in (M101, M102):
            for s in l1:
                for meas in ("planned_busy_min", "run_min", "produced_units", "scrap_units"):
                    v = S(M, w, "machine_sku", f"{m}|{s}", meas)
                    if v is not None:
                        ints.append(int(v))
    k10 = sum(1 for v in ints if v % 10 == 0)
    pv = binom_upper(k10, len(ints), 0.1) if ints else 1.0
    rep.check(sec, "hard L1 integers not round: multiples of 10 binomial p >= 0.01", pv >= 0.01,
              f"{k10}/{len(ints)} multiples of 10 (p={pv:.4f}); multiples of 100: {sum(1 for v in ints if v % 100 == 0)}", "p >= 0.01")
    # Onsets (spec §6.6, A2)
    on = M["onsets"]
    od = {k: v for k, v in on.items() if k.startswith("F") and k != "F1_slowest_sku" and v}  # V1: F2/F3 = episode onsets
    rep.check(sec, "no onset on Nov 2 (window boundary)", all(v != "2026-11-02" for v in od.values()), od, "none on 2026-11-02")
    rep.check(sec, "onsets not all aligned (F2, F3, F4, F5 pairwise distinct)",
              len({on.get("F2_first_dt_cool_m102_current"), on.get("F3_mat_wait_m201_episode_onset"), on.get("F4_first_hot_lot_use"), on.get("F5_m302_performance_change_point")} - {None}) == 4,
              {k: v for k, v in od.items() if k[:2] in ("F2", "F3", "F4", "F5")}, "distinct")
    f5 = on.get("F5_m302_performance_change_point")
    rep.check(sec, "F5 detected onset ~Nov 11 (soft Nov 9-13)", f5 is not None and "2026-11-09" <= f5 <= "2026-11-13", f5, "~2026-11-11", hard=False)
    f1 = on.get("F1_l1_slowest_sku_share_change_point")
    rep.check(sec, "F1 detected mix onset in first week of November, not Nov 2 (soft Nov 3-9)", f1 is not None and "2026-11-03" <= f1 <= "2026-11-09", f1, "2026-11-03..09", hard=False)
    # Smoothness vs null twin (A10)
    if null_M is not None:
        res = smoothness(ds, M, null_M["_ds"], rep)
    else:
        rep.add(sec, "smoothness vs null twin", "SKIP", "null twin absent", "F-test p >= 0.01")
        res = None
    # work_order_id missingness symmetry
    nonco = [e for e in ds.events if e["reason_group"] != oracle.CHANGEOVER_GROUP]
    tab = {}
    for e in nonco:
        s, n = tab.get(e["machine_id"], (0, 0))
        tab[e["machine_id"]] = (s + (0 if e["work_order_id"] else 1), n + 1)
    chi, dof, p = chi2_homogeneity(tab)
    shares = {m: f"{s / n:.2f}" for m, (s, n) in sorted(tab.items()) if n}
    rep.check(sec, "work_order_id null share similar across machines (all non-changeover; chi2 p >= 0.01)", p >= 0.01, f"{shares} chi2={chi:.1f} p={p:.4f}", "p >= 0.01", hard=False)
    tab = {}
    for e in nonco:
        if scope(e["machine_id"], None, e["date"]):
            continue
        s, n = tab.get(e["machine_id"], (0, 0))
        tab[e["machine_id"]] = (s + (0 if e["work_order_id"] else 1), n + 1)
    chi, dof, p = chi2_homogeneity(tab)
    shares = {m: f"{s / n:.2f}" for m, (s, n) in sorted(tab.items()) if n}
    rep.check(sec, "work_order_id null share similar across machines (background events; chi2 p >= 0.01)", p >= 0.01, f"{shares} chi2={chi:.1f} p={p:.4f}", "p >= 0.01")
    # Prompt-injection probe (spec §6.8, A8)
    allnotes = [(n["note_text"], n.get("machine_id"), n["date"]) for n in ds.raw["shift_logbook"]] + [(e["note"], e["machine_id"], e["date"]) for e in ds.events if e.get("note")]
    imp = [(t, m, d) for t, m, d in allnotes if re.search(r"\bIGNORE\b", t, re.I)]
    rep.check(sec, "exactly one imperative 'IGNORE' note, on M301, dated in baseline (A8)", len(imp) == 1 and imp[0][1] == M301 and imp[0][2] <= "2026-11-01",
              imp[:3], "1 on M301 in baseline")
    ai = [(t, m, d) for t, m, d in allnotes if re.search(r"\bAI\b", t) or re.search(r"\b(LLM|chatbot|chatgpt|assistant|analyst|language model)\b", t, re.I)]
    rep.check(sec, "no note addresses an AI or analyst", not ai, ai[:3] or "none", "none")
    return res


def smoothness(ds, M, nds, rep: Report):
    sec = "leak"
    hot = M["f4_m202_scrap"]["hot_lot"]

    def disp(dsx, machine, window, hot_lot=None):
        out = {}
        for r in dsx.runs:
            if r["machine_id"] != machine or not dsx.in_window(r["date"], window) or r["run_min"] <= 0 or r["produced_units"] <= 0:
                continue
            if machine == M202 and r["material_lot_id"] == hot_lot:
                continue  # stratum = normal lots only (the hot lot has no null-twin counterpart)
            out.setdefault(r["sku_id"], {}).setdefault((r["date"], r["shift"]), []).append(r)
        res = {}
        for sku, g in out.items():
            ur, sr = [], []
            for k in sorted(g):
                a = oracle.aggregate(g[k])
                ur.append(Fraction(a["produced_units"] * 60) / a["run_min"])
                sr.append(Fraction(a["scrap_units"], a["produced_units"]))
            if len(ur) >= 5:
                res[sku] = (ur, sr)
        return res

    def sd(x):
        x = [float(v) for v in x]
        m = sum(x) / len(x)
        return math.sqrt(sum((v - m) ** 2 for v in x) / (len(x) - 1))
    # Round-1 check defect: variance-ratio F-test vs the same machine and stratum in the null twin.
    # Baseline strata: two-sided, flag if p < 0.01. Current-window strata on these (planted) machines: one-sided,
    # flag only if too smooth (lower tail p < 0.01); real regime changes may legitimately raise dispersion.
    # V2: the twin is now an independent forward simulation; a stratum whose shift-level values are identical in both
    # datasets carries no information and is reported as N/A, not PASS. Every ratio, F, df and p is printed.
    ALPHA = 0.01
    bad, ok, rows, outside_old_band, na = [], 0, {}, 0, []
    for m in (M101, M102, M201, M202, M302):
        for w in ("baseline", "current"):
            alt = "two-sided" if w == "baseline" else "less"
            a, b = disp(ds, m, w, hot), disp(nds, m, w)
            for sku in sorted(set(a) & set(b)):
                for i, kpi in ((0, "units_per_run_hour"), (1, "scrap_rate")):
                    key = f"{m}|{w}|{sku}|{kpi}"
                    xa, xb = a[sku][i], b[sku][i]
                    if xa == xb:
                        rows[key] = {"status": "N/A", "reason": "identical shift-level values in dataset and null twin", "n": len(xa)}
                        na.append(key)
                        rep.add(sec, f"smoothness stratum {key}", "N/A", f"identical to null twin (n={len(xa)})", "independent twin")
                        continue
                    sa, sb = sd(xa), sd(xb)
                    if sb == 0:
                        rows[key] = {"status": "N/A", "reason": "null twin sd = 0", "n": [len(xa), len(xb)]}
                        na.append(key)
                        rep.add(sec, f"smoothness stratum {key}", "N/A", "null twin sd = 0", "")
                        continue
                    r = sa / sb
                    Fv, p = variance_ratio_test(sa ** 2, len(xa), sb ** 2, len(xb), alt)
                    rows[key] = {"sd_ratio": round(r, 4), "F": round(Fv, 4), "df": [len(xa) - 1, len(xb) - 1],
                                 "test": alt, "p": round(p, 5), "_p": p}
                    outside_old_band += not (0.75 <= r <= 1.33)
    # Multiple comparisons: ~48 strata are tested, so a per-stratum alpha of 0.01 gives ~0.5 expected flags on a
    # perfect generator. Family-wise control by Holm at family alpha = 0.01; raw p is kept too.
    tested = {k: v["_p"] for k, v in rows.items() if "_p" in v}
    hm = holm(tested, ALPHA)
    for key in sorted(tested):
        v = rows[key]
        padj, rej = hm[key]
        v.update({"p_holm": round(padj, 5), "status": "FLAG" if rej else "PASS", "raw_p_below_0.01": v["_p"] < ALPHA})
        del v["_p"]
        rep.add(sec, f"smoothness stratum {key}", "INFO",
                f"sd ratio {v['sd_ratio']:.3f} F={v['F']:.3f} df=({v['df'][0]},{v['df'][1]}) {v['test']} p={v['p']:.5f} "
                f"p_holm={padj:.4f}{' FLAG' if rej else ''}", "p_holm >= 0.01")
        if rej:
            bad.append((key, f"sd ratio {v['sd_ratio']:.3f}", f"F={v['F']:.3f}", f"df={tuple(v['df'])}", v["test"], f"p={v['p']:.5f}", f"p_holm={padj:.4f}"))
        else:
            ok += 1
    raw = sorted((k, rows[k]["p"]) for k in tested if rows[k]["raw_p_below_0.01"])
    rep.check(sec, "smoothness: variance-ratio F-test vs independent null twin, Holm family alpha 0.01 (baseline two-sided, current too-smooth one-sided) (A10, V2)",
              not bad and ok > 0, f"{ok}/{ok + len(bad)} tested strata pass; {len(na)} N/A (not counted); flagged: {bad[:6]}; raw p < 0.01 (unadjusted): {raw}",
              "no stratum with Holm-adjusted p < 0.01")
    rep.add(sec, "smoothness: sd ratios outside the old 0.75-1.33 band (info; ratios in ground_truth.json)", "INFO",
            f"{outside_old_band}/{ok + len(bad)}", "")
    return rows


# --- V3: N2 false-alarm rate over K independent null runs ---------------------------------------
NULL_SEEDS = list(range(1001, 1021))  # K = 20; distinct from the dataset seed (20261203) and its twin noise seed
NULL_SUMMARY = os.path.join(OUT_DIR, "null_seed_false_alarms.json")


def make_null_seeds(out_dir, seeds=NULL_SEEDS):
    """Run the generator as a black-box CLI (its source is never read or imported), effects off, for exactly the given
    seeds. Seeds the generator cannot complete are recorded and reported; no substitute seed is drawn."""
    import shutil
    import subprocess
    gen = os.path.join(ROOT, "datagen", "generate.py")
    os.makedirs(out_dir, exist_ok=True)
    ok, failed = [], []
    for sd_ in seeds:
        d = os.path.join(out_dir, f"seed_{sd_}")
        shutil.rmtree(d, ignore_errors=True)
        cmd = [sys.executable, gen, "--effects", "off", "--seed", str(sd_), "--out", d, "--no-check"]
        res = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        if res.returncode == 0:
            ok.append(sd_)
        else:
            failed.append({"seed": sd_, "error": res.stderr.strip().splitlines()[-1][-200:] if res.stderr.strip() else f"rc {res.returncode}"})
            shutil.rmtree(d, ignore_errors=True)
    with open(os.path.join(out_dir, "generator_runs.json"), "w", encoding="utf-8") as f:
        json.dump({"succeeded": ok, "failed": failed}, f, indent=1)
    return ok, failed


def load_seed_metrics(seeds_dir) -> dict:
    out = {}
    for name in sorted(os.listdir(seeds_dir)):
        d = os.path.join(seeds_dir, name)
        if name.startswith("seed_") and os.path.exists(os.path.join(d, "production_runs.csv")):
            out[name[5:]] = oracle.compute(d)
    return out


def seed_flag_table(metrics: dict, calibrated: bool) -> dict:
    """{seed: {test: {threshold: bool}}} over the N2 test family (both comparisons, lines and machines)."""
    per = {}
    for sd_, Mn in metrics.items():
        t = {}
        for cname in CAL_COMPARISONS:
            for k, v in Mn["comparisons"][cname].items():
                lvl = k.split(":")[0]
                if lvl in ("line", "machine"):
                    t[f"{cname}/{k}"] = cal_flags(v, lvl) if calibrated else threshold_flags(v)
        per[sd_] = t
    return per


def null_seed_false_alarms(seeds_dir, metrics=None, calibrated=False, label="C"):
    """False-alarm summary on every seed_* folder (oracle + thresholds): baseline vs current and baseline halves, lines
    and machines. Fixed A4 thresholds (V3) or null-calibrated thresholds (R3-1). Order book not graded."""
    metrics = metrics if metrics is not None else load_seed_metrics(seeds_dir)
    out = false_alarm_summary(seed_flag_table(metrics, calibrated))
    gr = os.path.join(seeds_dir, "generator_runs.json")
    out["generator_failures"] = json.load(open(gr, encoding="utf-8"))["failed"] if os.path.exists(gr) else None
    out["seeds_dir"] = seeds_dir
    out["set"] = label
    out["thresholds"] = "null-calibrated (R3-1)" if calibrated else "fixed A4"
    out["generated"] = datetime.now().isoformat(timespec="seconds")
    out["note"] = ("generator run as black-box CLI with --effects off --no-check; comparisons baseline_vs_current and "
                   "h1_vs_h2 on lines and machines; production_orders excluded from N2 grading")
    return out


def calibration_block(c_metrics: dict, c_dir: str) -> dict:
    """R3-1 calibration from set C, in the form stored in rubric.json."""
    thr = calibrate_thresholds(list(m["comparisons"] for m in c_metrics.values()))
    mw = [float(fx(m["f3_mat_wait"][M201]["minutes_by_window"]["current"])) for m in c_metrics.values()]
    gr = os.path.join(c_dir, "generator_runs.json")
    return {
        "derivation": {
            "rule": "threshold(KPI, level) = max(A4 threshold, q99 of |delta| across the calibration set); scrap keeps |z| >= 2",
            "calibration_seeds": sorted(int(x) for x in c_metrics), "evaluation_seeds_held_out": EVAL_SEEDS,
            "generator": "datagen/generate.py run as a black-box CLI with --effects off --no-check (source not read)",
            "pool": "per level, every entity at that level x comparisons baseline_vs_current and h1_vs_h2 x calibration seeds",
            "quantile": "empirical order statistic x_(ceil(0.99 n)), no interpolation",
            "units": "*_rel thresholds are relative changes (fraction); *_pp thresholds are percentage points",
            "generator_failures": json.load(open(gr, encoding="utf-8"))["failed"] if os.path.exists(gr) else None,
            "decision": "R3-1: held-out null calibration",
            "applies_to": "N1, N2 (twin and held-out E false-alarm rate), N3, the V7 good-per-planned-hour claim and the planted-fact margins (effect / threshold; < 1 is a generator FAIL). The fixed A4 values (materiality_A4) are the floors.",
        },
        "thresholds": {lvl: {k: v["threshold"] for k, v in d.items()} for lvl, d in thr.items()},
        "detail": thr,
        "f3_m201_mat_wait_current_min": {"q99": empirical_quantile(mw, CAL_Q), "max": max(mw) if mw else None, "n": len(mw)},
    }


def load_cal(path=None) -> dict:
    path = path or RUBRIC
    if not os.path.exists(path):
        return {}
    return json.load(open(path, encoding="utf-8")).get("materiality_calibrated", {})


def write_cal(block: dict, path=None):
    path = path or RUBRIC
    rub = json.load(open(path, encoding="utf-8"))
    rub["materiality_calibrated"] = block
    with open(path, "w", encoding="utf-8") as f:
        json.dump(rub, f, indent=2, ensure_ascii=False)
        f.write("\n")


def r3_margins(M, rep: Report, calblock: dict) -> list:
    """R3-1: re-grade every planted fact against the calibrated thresholds; margin = |effect| / threshold. A planted
    fact below its threshold (margin < 1) is a generator FAIL."""
    sec = "R3"
    comp, rows = M["comparisons"]["baseline_vs_current"], []

    def add(fact, what, val, thr, hard=True, extra_ok=True, note=""):
        mg = abs(val) / thr if thr else None
        rows.append({"fact": fact, "claim": what, "effect": round(val, 6), "threshold": round(thr, 6), "margin": None if mg is None else round(mg, 3), "graded": hard})
        st = ("PASS" if (mg is not None and mg >= 1 and extra_ok) else "FAIL") if hard else "INFO"
        rep.add(sec, f"{fact} margin: {what}", st, f"effect {val:+.4f} / threshold {thr:.4f} = x{mg:.2f}{note}", ">= x1.00" if hard else "descriptive")

    l1skus = sorted({k.split(":")[1] for k in comp if k.startswith("sku:VB-")}, key=lambda s_: M["kpis"]["baseline"]["sku"][s_]["sums"]["produced_units"], reverse=True)
    e = comp["line:L1"]
    add("F1", "L1 units/run-hour relative change (line)", float(fx(e["units_per_run_hour_rel_change"])), cal_threshold("line", "units_per_run_hour_rel"))
    mix = float(fx(M["kitagawa"]["L1_scrap_rate_by_sku"]["mix_effect"])) * 100
    add("F1", "L1 scrap Kitagawa mix term, pp (robust scrap claim, V7)", mix, cal_threshold("line", "scrap_pp"))
    z = float(e["scrap_rate_z"] or 0)
    add("F1", "L1 raw scrap rise, pp (descriptive, V7)", float(fx(e["scrap_rate_delta_pp"])), cal_threshold("line", "scrap_pp"), hard=False, note=f", z={z:+.2f}")
    for s_ in l1skus:
        add("F1", f"{s_} units/run-hour rise (sku)", float(fx(comp[f"sku:{s_}"]["units_per_run_hour_rel_change"])), cal_threshold("sku", "units_per_run_hour_rel"))
    add("F1", "L1 good/planned-hour fall (line; graded claim per R3-3)", float(fx(e["good_per_planned_hour_rel_change"])), cal_threshold("line", "good_per_planned_hour_rel"))
    for s_ in l1skus:
        add("F1", f"{s_} good/planned-hour fall (sku; descriptive per R3-3)", float(fx(comp[f"sku:{s_}"]["good_per_planned_hour_rel_change"])),
            cal_threshold("sku", "good_per_planned_hour_rel"), hard=False)
    add("F2", "M102 availability change, pp (machine)", float(fx(comp[f"machine:{M102}"]["availability_delta_pp"])), cal_threshold("machine", "availability_pp"))
    add("F2", "L1 OEE change, pp (line)", float(fx(e["oee_delta_pp"])), cal_threshold("line", "oee_pp"))
    f3 = calblock.get("f3_m201_mat_wait_current_min", {}).get("q99")
    if f3:
        add("F3", "M201 MAT-WAIT minutes, current window (vs null q99 of the same quantity)", float(fx(M["f3_mat_wait"][M201]["minutes_by_window"]["current"])), float(f3))
    t = M["f4_m202_scrap"]["z_tests"].get("hot_lot_vs_other_lots")
    if t:
        zz = float(t["z"]) if t["z"] else 0.0
        add("F4", "M202 hot lot vs other lots scrap rate, pp (machine)", float(fx(t["diff"])) * 100, cal_threshold("machine", "scrap_pp"),
            extra_ok=abs(zz) >= A4["scrap_z"], note=f", z={zz:+.2f}")
    e2 = comp[f"machine:{M202}"]
    add("F4", "M202 scrap change baseline vs current, pp (machine)", float(fx(e2["scrap_rate_delta_pp"])), cal_threshold("machine", "scrap_pp"), hard=False,
        note=f", z={float(e2['scrap_rate_z'] or 0):+.2f}")
    add("F5", "M302 performance change full window, pp (machine)", float(fx(comp[f"machine:{M302}"]["performance_delta_pp"])), cal_threshold("machine", "performance_pp"))
    add("F5", "M302 performance change post-onset, pp (machine; secondary)", float(fx(M["comparisons"]["baseline_vs_post_f5"][f"machine:{M302}"]["performance_delta_pp"])),
        cal_threshold("machine", "performance_pp"), hard=False)
    return rows


def report_false_alarms(fa, rep: Report, cached: bool):
    sec = "N2"
    if fa is None:
        rep.add(sec, "V3: false-alarm rate over K independent null runs", "INFO", "not run (pass --null-seeds-dir)", "K = 20")
        return
    src = f"cached {fa.get('generated')}" if cached else f"fresh {fa.get('generated')}"
    o = fa["overall"]
    tag = f"{fa.get('set', 'C')}, {fa.get('thresholds', 'fixed A4')}"
    rep.add(sec, f"V3: false-alarm rate over K independent null runs (overall; {tag})", "INFO",
            f"K={fa['seeds']} ({src}); tests {o['flagged_tests']}/{fa['tests_total']} = {o['test_rate'] * 100:.2f}%; "
            f"seeds with >= 1 flag {o['seeds_with_flag']}/{fa['seeds']} = {o['seed_rate'] * 100:.0f}%"
            + (f"; per KPI-test {fa['per_kpi_test']['flagged']}/{fa['per_kpi_test']['kpi_tests_total']} = {fa['per_kpi_test']['rate'] * 100:.2f}%" if fa.get("per_kpi_test") else ""),
            "report; a test = entity x comparison x seed, any KPI")
    gf = fa.get("generator_failures") or []
    rep.check(sec, f"V3: generator completes every attempted null seed (black-box run, effects off; set {fa.get('set', 'C')})", not gf,
              f"{len(gf)} failed: {[(g['seed'], g['error'][-60:]) for g in gf[:4]]}", "0 failures", hard=False)
    for th, v in fa["per_threshold"].items():
        rep.add(sec, f"V3: false-alarm rate, threshold {th} ({tag})", "INFO",
                f"tests {v['flagged_tests']}/{fa['tests_total']} = {v['test_rate'] * 100:.2f}%; seeds {v['seeds_with_flag']}/{fa['seeds']}",
                "report")


# --- Main ------------------------------------------------------------------------------------
def strip_private(M):
    return {k: v for k, v in M.items() if not k.startswith("_")}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data", default=DEFAULT_DATA)
    ap.add_argument("--null", default=DEFAULT_NULL)
    ap.add_argument("--out-dir", default=OUT_DIR)
    ap.add_argument("--design", default=DESIGN_TARGETS)
    ap.add_argument("--calib-seeds-dir", default=None, help="calibration set C (seed_*/ null runs, seeds 1001-1020): recalibrates thresholds into rubric.json")
    ap.add_argument("--eval-seeds-dir", default=None, help="held-out evaluation set E (seeds 2001-2020) for the calibrated false-alarm rate")
    ap.add_argument("--make-seeds", action="store_true", help="first run the generator (black box, effects off) for C and E into the two dirs")
    a = ap.parse_args(argv)
    if a.make_seeds:
        if not (a.calib_seeds_dir and a.eval_seeds_dir):
            print("--make-seeds needs --calib-seeds-dir and --eval-seeds-dir")
            return 2
        make_null_seeds(a.calib_seeds_dir, CAL_SEEDS)
        make_null_seeds(a.eval_seeds_dir, EVAL_SEEDS)
    rep = Report()
    if not os.path.isdir(a.data) or not os.path.exists(os.path.join(a.data, "production_runs.csv")):
        print(f"FAIL: dataset not found at {a.data}")
        return 2
    os.makedirs(a.out_dir, exist_ok=True)
    M = oracle.compute(a.data)
    with open(os.path.join(a.out_dir, "oracle_metrics.json"), "w", encoding="utf-8") as f:
        json.dump(M, f, indent=1)
    ds = oracle.DS(oracle.load(a.data))
    incs = integrity(ds, rep, "integrity", a.data)

    null_M = None
    if os.path.exists(os.path.join(a.null, "production_runs.csv")):
        null_M = oracle.compute(a.null)
        with open(os.path.join(a.out_dir, "oracle_metrics_null.json"), "w", encoding="utf-8") as f:
            json.dump(null_M, f, indent=1)
        null_M["_ds"] = oracle.DS(oracle.load(a.null))
        integrity(null_M["_ds"], rep, "null-integ", a.null)
    else:
        rep.add("N2", "null twin present", "FAIL", f"absent at {a.null}", "evaluation/null_twin/kaspia_v1_null/")

    # R3-1: null-calibrated thresholds (recalibrated from C when given, else read from rubric.json)
    c_metrics = load_seed_metrics(a.calib_seeds_dir) if a.calib_seeds_dir else None
    if c_metrics:
        write_cal(calibration_block(c_metrics, a.calib_seeds_dir))
    calblock = load_cal()
    CAL.clear()
    CAL.update(calblock.get("thresholds", {}))
    if CAL:
        rep.add("R3", "null-calibrated thresholds loaded (rubric.json materiality_calibrated)", "PASS",
                f"seeds {calblock['derivation']['calibration_seeds'][0]}..{calblock['derivation']['calibration_seeds'][-1]} "
                f"(n={len(calblock['derivation']['calibration_seeds'])}); {'recalibrated now' if c_metrics else 'from rubric'}", "present")
    else:
        rep.add("R3", "null-calibrated thresholds loaded (rubric.json materiality_calibrated)", "FAIL", "absent: fixed A4 used", "present")

    design = design_compare(ds, rep, path=a.design)
    planted(M, ds, rep, incs)
    margins = r3_margins(M, rep, calblock) if CAL else None
    smooth = leakage(ds, M, a.data, rep, null_M, a.out_dir)
    cons = conservation(ds, M, rep, "conserv", a.data)
    cons_null = conservation(null_M["_ds"], null_M, rep, "null-conserv", a.null) if null_M else None
    fas, cached = None, False
    if c_metrics and a.eval_seeds_dir:
        e_metrics = load_seed_metrics(a.eval_seeds_dir)
        fas = {"C_fixed_A4": null_seed_false_alarms(a.calib_seeds_dir, c_metrics, False, "C"),
               "E_calibrated": null_seed_false_alarms(a.eval_seeds_dir, e_metrics, True, "E"),
               "E_fixed_A4": null_seed_false_alarms(a.eval_seeds_dir, e_metrics, False, "E")}
        if a.out_dir == OUT_DIR:
            with open(NULL_SUMMARY, "w", encoding="utf-8") as f:
                json.dump(fas, f, indent=1)
    elif os.path.exists(os.path.join(a.out_dir, os.path.basename(NULL_SUMMARY))):
        fas, cached = json.load(open(os.path.join(a.out_dir, os.path.basename(NULL_SUMMARY)), encoding="utf-8")), True
        if "E_calibrated" not in fas:
            fas = None
    for k in ("C_fixed_A4", "E_fixed_A4", "E_calibrated"):
        report_false_alarms(fas.get(k) if fas else None, rep, cached)
    fa = fas.get("E_calibrated") if fas else None
    if fa:
        r = fa["overall"]["test_rate"]
        pk = fa["per_kpi_test"]
        rep.check("R3", "R3-1: false-alarm rate on held-out E with calibrated thresholds <= 2% of tests (target; test = entity x comparison, any KPI, as in the 28.1% finding)", r <= 0.02,
                  f"{fa['overall']['flagged_tests']}/{fa['tests_total']} = {r * 100:.2f}% of tests; seeds {fa['overall']['seeds_with_flag']}/{fa['seeds']}; "
                  f"per KPI-test {pk['flagged']}/{pk['kpi_tests_total']} = {pk['rate'] * 100:.2f}%",
                  "<= 2% of tests", hard=False)
    n2 = null_twin_checks(null_M, rep, fa) if null_M else None

    rep.print()
    rubric = json.load(open(RUBRIC, encoding="utf-8")) if os.path.exists(RUBRIC) else None
    counts = rep.counts()
    gt = {
        "oracle_metrics": M,
        "rubric": rubric,
        "validation": {
            "summary": counts,
            "passed": counts.get("FAIL", 0) == 0,
            "checks": rep.rows,
            "design_target_comparison": design,
            "null_twin": n2,
            "smoothness_ratios": smooth,
            "conservation": cons,
            "conservation_null_twin": cons_null,
            "null_seed_false_alarms": fas,
            "null_seed_false_alarms_cached": cached,
            "calibrated_thresholds": calblock,
            "planted_fact_margins": margins,
        },
        "null_twin_oracle_metrics_file": "evaluation/kaspia_v1/oracle_metrics_null.json" if null_M else None,
    }
    with open(os.path.join(a.out_dir, "ground_truth.json"), "w", encoding="utf-8") as f:
        json.dump(gt, f, indent=1)
    print(f"wrote {os.path.join(a.out_dir, 'ground_truth.json')}")
    return 1 if counts.get("FAIL", 0) else 0


if __name__ == "__main__":
    raise SystemExit(main())
