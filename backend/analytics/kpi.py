from math import log, log1p, prod, sqrt

from .data import RUN_NUMBERS

# A divisor of 60 converts minutes to hours.
KPI_PARTS = {
    "availability": ("run_min", "planned_busy_min", 1),
    "performance": ("ideal_x_produced", "run_min", 1),
    "quality_std": ("ideal_x_good", "ideal_x_produced", 1),
    "oee": ("ideal_x_good", "planned_busy_min", 1),
    "scrap_rate": ("scrap_units", "produced_units", 1),
    "units_per_run_hour": ("produced_units", "run_min", 60),
    "good_per_planned_hour": ("good_units", "planned_busy_min", 60),
    "short_stops_per_run_hour": ("short_stop_count", "run_min", 60),
}
CORE_KPIS = tuple(kpi for kpi in KPI_PARTS if kpi != "short_stops_per_run_hour")
FACTORS = ("availability", "performance", "quality_std")
SUM_COLUMNS = (*RUN_NUMBERS, "ideal_x_produced", "ideal_x_good")


def ratio(numerator, denominator):
    return numerator / denominator if denominator else None


def difference(before, after):
    return after - before if before is not None and after is not None else None


def aggregate(rows):
    return {column: sum(row[column] for row in rows) for column in SUM_COLUMNS}


def measure(sums, kpi):
    if kpi not in KPI_PARTS:
        raise ValueError(f"Unknown KPI: {kpi}")
    numerator_col, denominator_col, divisor = KPI_PARTS[kpi]
    numerator = sums[numerator_col]
    denominator = sums[denominator_col] / divisor
    return {
        "value": ratio(numerator, denominator),
        "numerator": numerator,
        "denominator": denominator,
        "numerator_field": numerator_col,
        "denominator_field": denominator_col,
        "denominator_divisor": divisor,
    }


def two_proportion_z(scrap, produced, other_scrap, other_produced):
    if not produced or not other_produced:
        return None
    pooled = (scrap + other_scrap) / (produced + other_produced)
    variance = pooled * (1 - pooled) * (1 / produced + 1 / other_produced)
    if not variance:
        return 0.0
    return (scrap / produced - other_scrap / other_produced) / sqrt(variance)


def kitagawa(baseline, current):
    """Decompose a ratio of sums from per-segment (denominator, numerator) pairs."""
    den0 = sum(pair[0] for pair in baseline.values())
    den1 = sum(pair[0] for pair in current.values())
    rate0 = ratio(sum(pair[1] for pair in baseline.values()), den0)
    rate1 = ratio(sum(pair[1] for pair in current.values()), den1)
    delta = difference(rate0, rate1)
    result = {
        "R0": rate0, "R1": rate1, "R_bar": None, "delta": delta,
        "rate_effect": None, "mix_effect": None, "residual": None,
        "segments": {}, "simpson_reversal": False, "rate_opposes_delta": False,
    }
    if delta is None:
        return result

    centre = (rate0 + rate1) / 2
    segments = {}
    for segment in sorted(baseline.keys() | current.keys()):
        d0, n0 = baseline.get(segment, (0, 0))
        d1, n1 = current.get(segment, (0, 0))
        if not (d0 or d1):
            continue
        # With one period missing, use the observed rate so the shift is entirely mix.
        r0 = n0 / d0 if d0 else n1 / d1
        r1 = n1 / d1 if d1 else r0
        w0, w1 = d0 / den0, d1 / den1
        segments[segment] = {
            "r0": r0, "r1": r1, "w0": w0, "w1": w1,
            "r0_imputed": not d0, "r1_imputed": not d1,
            "denominator0": d0, "denominator1": d1, "numerator0": n0, "numerator1": n1,
            "rate_term": (w0 + w1) / 2 * (r1 - r0),
            "mix_term_centred": ((r0 + r1) / 2 - centre) * (w1 - w0),
        }

    rate_effect = sum(row["rate_term"] for row in segments.values())
    mix_effect = sum(row["mix_term_centred"] for row in segments.values())
    residual = delta - rate_effect - mix_effect
    assert abs(residual) < 1e-9, f"Kitagawa residual exceeds tolerance: {residual}"
    observed_changes = [
        row["r1"] - row["r0"] for row in segments.values()
        if row["denominator0"] and row["denominator1"]
    ]
    reversal = (
        bool(observed_changes)
        and all(change * delta <= 0 for change in observed_changes)
        and any(change * delta < 0 for change in observed_changes)
    )
    return {
        **result, "R_bar": centre, "rate_effect": rate_effect, "mix_effect": mix_effect,
        "residual": residual, "segments": segments,
        "simpson_reversal": reversal,
        "rate_opposes_delta": abs(delta) > 1e-12 and rate_effect * delta < 0,
    }


def lmdi(sums0, sums1):
    before = {kpi: measure(sums0, kpi)["value"] for kpi in (*FACTORS, "oee")}
    after = {kpi: measure(sums1, kpi)["value"] for kpi in (*FACTORS, "oee")}
    oee0, oee1 = before["oee"], after["oee"]
    delta = difference(oee0, oee1)
    result = {
        "V0": oee0, "V1": oee1, "OEE0": oee0, "OEE1": oee1,
        "delta": delta, "baseline": before, "current": after,
        "effects": {factor: None for factor in FACTORS}, "residual": None,
    }
    if any(value is None for value in (*before.values(), *after.values())):
        return {**result, "abstention": "A period has an undefined OEE factor"}
    for period in (before, after):
        assert abs(period["oee"] - prod(period[factor] for factor in FACTORS)) < 1e-9, "OEE factors do not reconcile"
    if not oee0 or not oee1:
        # A single zero factor has a unique one-zero limit. Multiple zero factors
        # have path-dependent shares, so the data do not identify their allocation.
        zeros0 = [factor for factor in FACTORS if before[factor] == 0]
        zeros1 = [factor for factor in FACTORS if after[factor] == 0]
        zeros = zeros0 + zeros1
        if len(zeros) != 1:
            return {**result, "abstention": "Zero OEE factors do not identify a unique allocation"}
        effects = {factor: delta if factor == zeros[0] else 0.0 for factor in FACTORS}
    else:
        mean = oee0 if delta == 0 else delta / log1p(delta / oee0)
        effects = {factor: mean * log(after[factor] / before[factor]) for factor in FACTORS}
    residual = delta - sum(effects.values())
    assert abs(residual) < 1e-9, f"LMDI residual exceeds tolerance: {residual}"
    return {**result, "effects": effects, "residual": residual}
