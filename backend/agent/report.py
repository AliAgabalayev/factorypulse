"""Build the verified CEO report from one audit's evidence."""

import json
from .verifier import Verifier

BASELINE = ("2026-09-07", "2026-11-01")
CURRENT = ("2026-11-02", "2026-11-29")
PERIOD_LABELS = {"baseline": "7 sen–1 noy", "current": "2–29 noy"}
KPI_ALIASES = {"a": "availability", "p": "performance", "q_std": "quality_std", "scrap": "scrap_rate"}
PERCENT_KPIS = {"availability", "performance", "quality_std", "scrap_rate", "oee"}
KPI_LABELS = {
    "availability": ("əlçatanlıq", "%", "pp"),
    "performance": ("performans", "%", "pp"),
    "quality_std": ("keyfiyyət", "%", "pp"),
    "oee": ("OEE", "%", "pp"),
    "scrap_rate": ("brak dərəcəsi", "%", "pp"),
    "units_per_run_hour": ("iş saatına məhsul", "units/run-h", "units/run-h"),
    "good_per_planned_hour": ("planlı saata keyfiyyətli məhsul", "good/planned-h", "good/planned-h"),
}
KPI_CARD_LABELS = {
    "availability": "Əlçatanlıq",
    "performance": "Performans",
    "quality_std": "Keyfiyyət",
    "scrap_rate": "Brak dərəcəsi",
    "oee": "OEE",
    "units_per_run_hour": "İş saatına məhsul",
    "good_per_planned_hour": "Planlı saata keyfiyyətli məhsul",
}
KPI_HEADLINE_NOUNS = {
    "availability": "əlçatanlıq",
    "performance": "performans",
    "quality_std": "keyfiyyət",
    "scrap_rate": "brak",
    "oee": "OEE",
    "units_per_run_hour": "iş saatına məhsul",
    "good_per_planned_hour": "planlı saata məhsul",
}
EVIDENCE_CHARTS = {
    "kitagawa_decompose": "kitagawa_waterfall",
    "lmdi_oee": "lmdi_bridge",
    "daily_series": "daily_series",
    "scrap_crosstab": "crosstab_heatmap",
    "downtime_breakdown": "bar",
}
CHART_TOOLS = tuple(EVIDENCE_CHARTS.values())
METHODS = {
    "plant_overview": "Zavod, xətt və avadanlıq göstəriciləri baza və cari dövrlər üzrə müqayisə edildi.",
    "scan_anomalies": "Zavodun əvvəlki dəyişkənlik həddini aşan göstəricilər yayınmanın ölçüsünə görə sıralandı.",
    "compare_kpi": "Göstərici istehsal qeydlərinin yekunları əsasında baza və cari dövrlər üzrə müqayisə edildi.",
    "kitagawa_decompose": "Məhsul çeşidinin təsiri hər məhsul üzrə göstəricinin dəyişməsindən ayrıldı.",
    "lmdi_oee": "Ümumi avadanlıq səmərəliliyindəki dəyişmə əlçatanlıq, performans və keyfiyyət üzrə bölündü.",
    "downtime_breakdown": "Dayanmalar qeydə alınmış səbəblər üzrə müqayisə edildi və artımın başlama vaxtı araşdırıldı.",
    "daily_series": "Göstəricinin nə vaxt dəyişdiyini müəyyənləşdirmək üçün gündəlik istehsal qeydləri yoxlanıldı.",
    "scrap_crosstab": "Brak dərəcəsi istehsal qrupları və onların birləşmələri üzrə müqayisə edildi.",
    "material_trace": "Material qəbulu və keyfiyyət yoxlamaları istehsalda istifadə qeydləri ilə tutuşduruldu.",
    "logs_search": "Növbə qeydləri, iş sifarişləri və dayanma qeydləri araşdırıldı.",
    "correlate_check": "İstehsalda qeydə alınan dəyişikliklərin adi dəyişkənlik həddini aşıb-aşmadığı yoxlanıldı.",
    "whatif": "Müşahidə olunan istehsal göstəriciləri əsasında verilmiş ssenari üçün nəticə hesablandı.",
}
WHATIF_SCENARIOS = {
    "restore_mix": "Baza məhsul bölgüsü bərpa edilərsə",
    "restore_availability": "Əlçatanlıq baza səviyyəsinə qayıdarsa",
    "remove_lot": "Seçilmiş partiya çıxarılsa",
}
VERDICT_LEVELS = {
    "supported": "təsdiqləndi",
    "partial": "qismən",
    "insufficient": "müəyyən edilmədi",
}
VERDICT_PLAIN_FALLBACKS = {
    "supported": "Əsas amil müşahidə sübutları ilə təsdiqləndi.",
    "partial": "Mövcud sübutlar əsas istiqaməti göstərir, əlavə yoxlama lazımdır.",
    "insufficient": "Mövcud qeydlərdə səbəb müəyyən edilmədi; əlavə ölçüm lazımdır.",
}
OWNER_ROLES = ("Keyfiyyət", "Texniki xidmət", "Planlama", "İstehsalat", "Təchizat")
NEXT_STEP = {
    "action": "Proses üzrə müstəqil müşahidələr toplayın və KPI qeydləri ilə tutuşdurun.",
    "owner": "İstehsalat",
    "why": "Əlavə müşahidələr açıq qalan fərziyyələri yoxlamağa kömək edər.",
}
HYPOTHESIS_FALLBACK = "Araşdırılan fərziyyə."
CAUSE_FALLBACK = "Mövcud sübutlarla göstəricinin dəyişmə səbəbini ayırd etmək olmur."
RULED_OUT_WHY_FALLBACK = "Diaqnostik sübutlar bu ehtimalı istisna etdi."
UNKNOWNS_FALLBACK = "Dəyişmənin dəqiq mexanizmi və tədbirin təsiri əlavə yoxlama tələb edir."
NEEDED_DATA_FALLBACK = [
    "Dəzgahın faktiki dövr vaxtı və sürət parametrləri üzrə ölçüm qeydləri",
    "Növbə və operator üzrə yerində müşahidə məlumatları",
    "Material partiyası üzrə əlavə keyfiyyət yoxlamaları",
]
COMPARISON_TOOLS = {"scan_anomalies", "plant_overview", "compare_kpi", "whatif"}


def _clip(text: str, limit: int) -> str:
    cleaned = " ".join(text.strip().split())
    if len(cleaned) <= limit:
        return cleaned
    clipped = cleaned[: max(1, limit - 1)].rstrip(" ,;:-")
    return clipped + "…"


def _locative(entity_id: str) -> str:
    if not entity_id or entity_id == "PLANT":
        return "Zavodda"
    return f"{entity_id}-də"


def canonical_kpi(kpi: str) -> str:
    key = kpi.lower()
    return KPI_ALIASES.get(key, key)


def primary_comparison(item: dict, candidate: dict) -> bool:
    if item["tool"] != "compare_kpi":
        return False
    args = item["args"]
    if any(args.get(field) != candidate.get(field) for field in ("entity_type", "entity_id", "kpi")):
        return False
    filters = item.get("source", {}).get("filters", {})
    windows = filters.get("windows", {})
    before = windows.get("baseline", filters.get("window_a", BASELINE))
    after = windows.get("current", filters.get("window_b", CURRENT))
    return tuple(before) == BASELINE and tuple(after) == CURRENT


def scan_candidate(item: dict, candidate: dict) -> tuple[str, dict] | None:
    """Find the audited candidate and its original pointer in a scan result."""
    if item["tool"] != "scan_anomalies" or not candidate:
        return None
    result = item["result"]
    group = "candidates" if "candidates" in result else "anomalies"
    for index, row in enumerate(result.get(group, [])):
        entity = row.get("entity")
        entity = entity if isinstance(entity, dict) else {"id": entity}
        entity_id = str(row.get("entity_id") or entity.get("id") or "").strip().upper()
        if entity_id == "KASPIA":
            entity_id = "PLANT"
        entity_type = row.get("entity_type") or entity.get("type") or candidate["entity_type"]
        if (entity_type, entity_id, canonical_kpi(row.get("kpi", ""))) == (
            candidate["entity_type"], candidate["entity_id"], candidate["kpi"],
        ):
            return f"/{group}/{index}", row
    return None


def headline_evidence(item: dict, candidate: dict) -> bool:
    return primary_comparison(item, candidate) or scan_candidate(item, candidate) is not None


def _negative_correlate(result: dict) -> bool:
    if any(result.get(key) is True for key in ("no_correlate_changed", "no_correlates_changed", "abstain")):
        return True
    for key in ("any_changed", "any_correlate_changed", "any_correlates_changed", "has_changed_correlate"):
        if result.get(key) is not None:
            return result[key] is False
    for key in ("changed", "changed_correlates", "significant_correlates", "correlates_changed"):
        if isinstance(result.get(key), list):
            return not result[key]
    return result.get("conclusion", "").strip().lower().rstrip(".") == "no correlate changed"


def no_correlate_evidence(evidence: dict[str, dict], candidate: dict) -> list[str]:
    """Return explicit negative correlate results for the audited machine and KPI."""
    return [
        key for key, item in evidence.items()
        if item["tool"] == "correlate_check"
        and item["args"].get("machine_id") == candidate.get("entity_id")
        and item["args"].get("kpi") == candidate.get("kpi")
        and _negative_correlate(item["result"])
    ]


def _performance_evidence_gap(evidence: dict[str, dict], candidate: dict, claims: list[str]) -> list[str]:
    if candidate.get("kpi") != "performance":
        return []
    for key in claims:
        item = evidence[key]
        args = item["args"]
        if item["tool"] == "daily_series" and args.get("entity_id") == candidate["entity_id"]:
            if args.get("kpi") == "short_stops_per_run_hour":
                return []
    gaps = []
    for key, item in evidence.items():
        args = item["args"]
        if item["tool"] != "correlate_check" or args.get("machine_id") != candidate["entity_id"]:
            continue
        if args.get("kpi") != candidate["kpi"]:
            continue
        checks = item["result"].get("checks", [])
        during_run = [row for row in checks if row.get("per") == "run_hours"]
        if during_run and all(row.get("changed") is False for row in during_run):
            gaps.append(key)
    return gaps


def _extract_pair(result: dict) -> tuple[float, float, float] | None:
    extracted = []
    for choices in (
        ("baseline", "window_a", "a", "value_a", "baseline_value"),
        ("current", "window_b", "b", "value_b", "current_value"),
        ("delta", "Δ", "delta_value", "change"),
    ):
        found = None
        for choice in choices:
            value = result.get(choice)
            if isinstance(value, dict):
                value = value.get("value")
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                found = float(value)
                break
        if found is None:
            return None
        extracted.append(found)
    return extracted[0], extracted[1], extracted[2]


def _comparison_text(verifier: Verifier, key: str, candidate: dict, result: dict, prefix: str) -> str | None:
    label, level_unit, delta_unit = KPI_LABELS.get(candidate["kpi"], ("göstərici", "", ""))
    bindings = []
    for field, choices, unit in (
        ("audit_baseline", ("baseline", "window_a", "a", "value_a", "baseline_value"), level_unit),
        ("audit_current", ("current", "window_b", "b", "value_b", "current_value"), level_unit),
        ("audit_change", ("delta", "Δ", "delta_value", "change"), delta_unit),
    ):
        for choice in choices:
            value = result.get(choice)
            pointer = f"{prefix}/{choice}"
            if isinstance(value, dict):
                value = value.get("value")
                pointer += "/value"
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                bindings.append((field, pointer, unit))
                break
    if len(bindings) != 3 or not all(verifier.bind(name, key, pointer, unit) for name, pointer, unit in bindings):
        return None
    text = (
        f"{candidate['entity_id']} üzrə {label} baza dövründə "
        "{{audit_baseline}}, cari dövrdə isə {{audit_current}} olub. Fərq {{audit_change}} təşkil edib."
    )
    return verifier.text("what_happened.template", text, [key])


def _primary_template(verifier: Verifier, candidate: dict) -> dict:
    comparison = next((key for key, item in verifier.evidence.items() if primary_comparison(item, candidate)), None)
    if comparison is not None:
        text = _comparison_text(verifier, comparison, candidate, verifier.evidence[comparison]["result"], "")
        if text is not None:
            return {"text": text, "claims": [comparison]}
    for key, item in verifier.evidence.items():
        if (match := scan_candidate(item, candidate)) is not None:
            pointer, row = match
            text = _comparison_text(verifier, key, candidate, row, pointer)
            if text is not None:
                return {"text": text, "claims": [key]}
    if comparison is not None:
        return {"text": "Göstəricinin müqayisəsi əlavə edilmiş sübutda göstərilib.", "claims": [comparison]}
    return {"text": "Auditdə göstəricinin yoxlanmış müqayisəsi əldə edilmədi.", "claims": []}


def _kpi_card(evidence: dict[str, dict], candidate: dict) -> dict | None:
    if not candidate:
        return None
    kpi = candidate.get("kpi", "")
    pair = None
    evidence_id = None
    comparison = next((key for key, item in evidence.items() if primary_comparison(item, candidate)), None)
    if comparison is not None:
        pair = _extract_pair(evidence[comparison]["result"])
        evidence_id = comparison
    if pair is None:
        for key, item in evidence.items():
            if (match := scan_candidate(item, candidate)) is not None:
                pair = _extract_pair(match[1])
                evidence_id = key
                if pair is not None:
                    break
    if pair is None or evidence_id is None:
        return None
    baseline, current, delta = pair
    is_pct = kpi in PERCENT_KPIS
    scale = 100.0 if is_pct else 1.0
    return {
        "label": KPI_CARD_LABELS.get(kpi, kpi),
        "entity_label": candidate["entity_id"],
        "baseline": round(baseline * scale, 2),
        "current": round(current * scale, 2),
        "delta": round(delta * scale, 2),
        "unit": "%" if is_pct else "ədəd/saat",
        "better_when": "lower" if kpi == "scrap_rate" else "higher",
        "period_labels": dict(PERIOD_LABELS),
        "evidence_id": evidence_id,
    }


def _headline_fallback(candidate: dict, kpi_card: dict | None) -> str:
    entity_id = candidate.get("entity_id", "")
    kpi = candidate.get("kpi", "")
    noun = KPI_HEADLINE_NOUNS.get(kpi, "göstərici")
    delta = kpi_card["delta"] if kpi_card is not None else candidate.get("delta")
    if isinstance(delta, (int, float)):
        verb = "artıb" if delta > 0 else "azalıb" if delta < 0 else "sabit qalıb"
    else:
        verb = "dəyişib"
    return _clip(f"{_locative(entity_id)} {noun} {verb}", 80)


def _segments_from_evidence(evidence: dict[str, dict], candidate: dict) -> tuple[list[dict], dict] | None:
    kitagawas = [
        (key, item) for key, item in evidence.items()
        if item["tool"] == "kitagawa_decompose" and item["result"].get("segments")
        and item["result"].get("R0") is not None and item["result"].get("R1") is not None
    ]
    if kitagawas:
        selected = next(
            (pair for pair in reversed(kitagawas)
             if pair[1]["args"].get("line_id") == candidate.get("entity_id")
             and pair[1]["args"].get("kpi") == candidate.get("kpi")),
            kitagawas[-1],
        )
        key, item = selected
        result = item["result"]
        scale = 100.0 if result.get("kpi") in PERCENT_KPIS else 1.0
        rows = []
        for sku, seg in result["segments"].items():
            r0, r1 = seg.get("r0"), seg.get("r1")
            if r0 is None or r1 is None:
                continue
            weight = abs(seg.get("mix_term_centred") or 0) + abs(seg.get("rate_term") or 0)
            rows.append((weight, {
                "label": sku,
                "baseline": round(r0 * scale, 2),
                "current": round(r1 * scale, 2),
                "delta_pct": round(((r1 - r0) / r0) * 100, 1) if r0 else 0.0,
                "evidence_id": key,
            }))
        rows.sort(key=lambda pair: (-pair[0], pair[1]["label"]))
        if rows:
            r0_tot, r1_tot = result["R0"], result["R1"]
            total = {
                "label": "Cəmi",
                "baseline": round(r0_tot * scale, 2),
                "current": round(r1_tot * scale, 2),
                "delta_pct": round(((r1_tot - r0_tot) / r0_tot) * 100, 1) if r0_tot else 0.0,
                "evidence_id": key,
            }
            return [row for _, row in rows[:4]], total

    crosstabs = [
        (key, item) for key, item in evidence.items()
        if item["tool"] == "scrap_crosstab" and item["result"].get("tables")
    ]
    if crosstabs:
        selected = next(
            (pair for pair in reversed(crosstabs)
             if pair[1]["args"].get("machine_id") == candidate.get("entity_id")),
            crosstabs[-1],
        )
        key, item = selected
        result = item["result"]
        tables = result["tables"]
        table = tables.get("material_lot_id")
        if table is None:
            table = next((tbl for name, tbl in tables.items() if "|" not in name and tbl), None)
        if not table:
            return None
        valid = [
            (name, row) for name, row in table.items()
            if isinstance(row, dict) and row.get("rate") is not None and (row.get("produced") or 0) > 0
        ]
        if not valid:
            return None
        top_name, top = max(
            valid, key=lambda pair: (pair[1].get("z_vs_rest") or float("-inf"), pair[1]["rate"]),
        )
        total_info = result.get("total") or {}
        total_scrap = total_info.get("scrap", 0)
        total_prod = total_info.get("produced", 0)
        rest_scrap = total_scrap - top.get("scrap", 0)
        rest_prod = total_prod - top.get("produced", 0)
        rest_rate = rest_scrap / rest_prod if rest_prod > 0 else 0.0
        top_rate = top["rate"]
        total_rate = total_info.get("rate")
        if total_rate is None:
            total_rate = total_scrap / total_prod if total_prod > 0 else 0.0
        segments = [
            {
                "label": top_name,
                "baseline": round(rest_rate * 100, 2),
                "current": round(top_rate * 100, 2),
                "delta_pct": round(((top_rate - rest_rate) / rest_rate) * 100, 1) if rest_rate else 0.0,
                "evidence_id": key,
            },
            {
                "label": "Digər partiyalar",
                "baseline": round(rest_rate * 100, 2),
                "current": round(rest_rate * 100, 2),
                "delta_pct": 0.0,
                "evidence_id": key,
            },
        ]
        total = {
            "label": "Cəmi",
            "baseline": round(rest_rate * 100, 2),
            "current": round(total_rate * 100, 2),
            "delta_pct": round(((total_rate - rest_rate) / rest_rate) * 100, 1) if rest_rate else 0.0,
            "evidence_id": key,
        }
        return segments, total
    return None


def _drivers_from_evidence(evidence: dict[str, dict], candidate: dict) -> list[dict]:
    def kitagawa_drivers(key: str, item: dict) -> list[dict]:
        res = item["result"]
        if res.get("mix_effect") is None or res.get("rate_effect") is None:
            return []
        kpi = res.get("kpi", "")
        is_pct = kpi in PERCENT_KPIS
        scale = 100.0 if is_pct else 1.0
        unit = "pp" if is_pct else "ədəd/saat"
        rate_label = "Məhsul daxilində brak təsiri" if kpi == "scrap_rate" else "Məhsul daxilində sürət təsiri"
        items = []
        for label, value in (("Məhsul çeşidi (mix) təsiri", res["mix_effect"]), (rate_label, res["rate_effect"])):
            adverse = value > 0 if kpi == "scrap_rate" else value < 0
            items.append({
                "label": label,
                "contribution": round(value * scale, 2),
                "unit": unit,
                "direction": "adverse" if adverse else "favourable",
                "evidence_id": key,
            })
        items.sort(key=lambda row: -abs(row["contribution"]))
        return items

    def lmdi_drivers(key: str, item: dict) -> list[dict]:
        effects = item["result"].get("effects") or {}
        labels = {"availability": "Əlçatanlıq", "performance": "Performans", "quality_std": "Keyfiyyət"}
        items = [
            {
                "label": labels.get(name, name),
                "contribution": round(value * 100, 2),
                "unit": "pp",
                "direction": "adverse" if value < 0 else "favourable",
                "evidence_id": key,
            }
            for name, value in effects.items() if value is not None
        ]
        items.sort(key=lambda row: -abs(row["contribution"]))
        return items[:3]

    def downtime_drivers(key: str, item: dict) -> list[dict]:
        changes = item["result"].get("top_changes") or []
        adverse = [row for row in changes if (row.get("delta_minutes_per_planned_hour") or 0) > 0]
        return [
            {
                "label": f"{row['reason_code']} dayanması",
                "contribution": round(row["delta_minutes_per_planned_hour"], 2),
                "unit": "dəq/planlı saat",
                "direction": "adverse",
                "evidence_id": key,
            }
            for row in adverse[:3]
        ]

    # Match the most relevant decomposition/driver tool for the audited candidate first.
    for key, item in reversed(evidence.items()):
        if item["tool"] == "kitagawa_decompose" and (
            item["args"].get("line_id") == candidate.get("entity_id")
            and item["args"].get("kpi") == candidate.get("kpi")
        ):
            if rows := kitagawa_drivers(key, item):
                return rows
    for key, item in reversed(evidence.items()):
        if item["tool"] == "lmdi_oee" and item["args"].get("entity_id") == candidate.get("entity_id"):
            if rows := lmdi_drivers(key, item):
                return rows
    for key, item in reversed(evidence.items()):
        if item["tool"] == "downtime_breakdown" and item["args"].get("machine_id") == candidate.get("entity_id"):
            if rows := downtime_drivers(key, item):
                return rows
    # Fall back to any available decomposition/downtime evidence produced in the audit.
    for tool_name, builder in (
        ("kitagawa_decompose", kitagawa_drivers),
        ("lmdi_oee", lmdi_drivers),
        ("downtime_breakdown", downtime_drivers),
    ):
        for key, item in reversed(evidence.items()):
            if item["tool"] == tool_name:
                if rows := builder(key, item):
                    return rows
    return []


def _final_hypotheses(verifier: Verifier, hypotheses: dict[str, dict]) -> list[dict]:
    output = []
    for index, item in enumerate(hypotheses.values()):
        field = f"hypotheses.{index}"
        citations = verifier.claims(f"{field}.evidence_ids", item.get("evidence_ids", [])) or []
        text = verifier.text(f"{field}.text", item["text"], citations, hypothesis=True)
        checked = {**item, "text": text or HYPOTHESIS_FALLBACK, "evidence_ids": citations}
        if item.get("reason"):
            reason = verifier.text(f"{field}.reason", item["reason"], citations)
            checked["reason"] = reason or "Bu nəticənin əsasını diaqnostik sübutlarda yoxlayın."
        else:
            checked.pop("reason", None)
        output.append(checked)
    return output


def _ruled_out(
    verifier: Verifier, hypotheses: list[dict], draft_ruled_out: list[dict] | None, all_claims: list[str],
) -> list[dict]:
    override_by_id: dict[str, str] = {}
    if isinstance(draft_ruled_out, list):
        for index, entry in enumerate(draft_ruled_out):
            if not isinstance(entry, dict):
                continue
            hid = entry.get("id")
            why = entry.get("why")
            if isinstance(hid, str) and isinstance(why, str):
                verified = verifier.text(f"ruled_out.{index}.why", why, all_claims)
                if verified:
                    override_by_id[hid.strip().lower()] = verified
    items = []
    for hyp in hypotheses:
        if hyp.get("status") != "ruled_out":
            continue
        why = override_by_id.get(hyp.get("id", "")) or hyp.get("reason") or RULED_OUT_WHY_FALLBACK
        items.append({"hypothesis": _clip(hyp["text"], 80), "why": _clip(why, 100)})
        if len(items) >= 3:
            break
    return items


def _direct_attribution(item: dict, candidate: dict) -> bool:
    args, result = item["args"], item["result"]
    if item["tool"] == "kitagawa_decompose":
        return (
            args.get("line_id") == candidate.get("entity_id") and args.get("kpi") == candidate.get("kpi")
            and result.get("mix_effect") is not None and result.get("rate_effect") is not None
        )
    if item["tool"] == "lmdi_oee":
        effects = result.get("effects") or {}
        return (
            candidate.get("kpi") == "oee" and args.get("entity_id") == candidate.get("entity_id")
            and bool(effects) and all(value is not None for value in effects.values())
        )
    return False


def _hypothesis_cause(evidence: dict[str, dict], candidate: dict, hypotheses: list[dict]) -> dict:
    fallback = {
        "text": CAUSE_FALLBACK,
        "claims": [],
        "confidence": "insufficient",
    }
    checked = []
    for item in hypotheses:
        claims = item["evidence_ids"]
        if item["status"] in {"ruled_out", "abstain"}:
            checked.extend(claims)
        diagnostic = [evidence[key] for key in claims if evidence[key]["tool"] not in COMPARISON_TOOLS]
        if item["status"] != "supported" or not diagnostic:
            continue
        direct = any(_direct_attribution(result, candidate) for result in diagnostic)
        if direct or fallback["confidence"] == "insufficient":
            hypothesis = item["text"] if item["text"] != HYPOTHESIS_FALLBACK else item.get("reason")
            text = "Diaqnostik sübutlar araşdırılan fərziyyələrdən biri ilə üst-üstə düşür."
            if hypothesis:
                text += f" {hypothesis}"
            fallback = {"text": text, "claims": claims, "confidence": "supported" if direct else "partial"}
        if direct:
            break
    if fallback["confidence"] == "insufficient":
        fallback["claims"] = list(dict.fromkeys(checked))
    return fallback


def _cause_report(verifier: Verifier, candidate: dict, hypotheses: list[dict], draft: dict | None) -> dict:
    evidence = verifier.evidence
    fallback = _hypothesis_cause(evidence, candidate, hypotheses)
    confidence = draft.get("confidence", "insufficient") if draft is not None else fallback["confidence"]
    claims = (
        verifier.claims("possible_cause.claims", draft.get("claims", []), required=confidence != "insufficient")
        if draft is not None else fallback["claims"]
    )
    if claims is not None and confidence != "insufficient" and not any(
        evidence[key]["tool"] not in COMPARISON_TOOLS for key in claims
    ):
        verifier.fail("possible_cause.claims", "The cause needs evidence from a diagnostic tool.")
        claims = None
    text = None
    if draft is not None and claims is not None:
        text = verifier.text("possible_cause.text", draft.get("text"), claims)
    if claims is None:
        claims, confidence = fallback["claims"], fallback["confidence"]

    negative = no_correlate_evidence(evidence, candidate)
    performance_gap = _performance_evidence_gap(evidence, candidate, claims)
    if negative or (performance_gap and confidence != "insufficient"):
        if draft is not None and confidence != "insufficient":
            failure = ("The correlate check requires abstention." if negative
                       else "The available checks did not corroborate a within-run driver.")
            verifier.fail("possible_cause.confidence", failure)
        if negative:
            if confidence != "insufficient" or not set(claims).intersection(negative):
                text = None
            text = text or "Yoxlanan istehsal göstəriciləri baza dövrünün adi dəyişkənlik həddini aşmayıb. Səbəb müəyyən edilməyib."
            claims = list(dict.fromkeys([*negative, *(claims if confidence == "insufficient" else [])]))
        else:
            text = "Avadanlığın işlədiyi vaxtda qeydə alınmış göstəricilər sürət itkisinin səbəbini müəyyən etməyə imkan vermədi."
            claims = performance_gap
        confidence = "insufficient"
    elif text is None:
        if confidence == fallback["confidence"] and set(fallback["claims"]).issubset(claims):
            text = fallback["text"]
        elif confidence == "insufficient":
            text = CAUSE_FALLBACK
        elif confidence == "partial":
            text = "Diaqnostik nəticələr əlavə araşdırma üçün istiqamət göstərir."
        else:
            text = "Diaqnostik nəticələr göstəricinin dəyişməsində müşahidə edilən payı göstərir."
    return {"text": text, "confidence": confidence, "claims": claims}


def _whatif_impact(verifier: Verifier) -> tuple[dict | None, str | None]:
    for key, item in reversed(verifier.evidence.items()):
        if item["tool"] != "whatif":
            continue
        result = item["result"]
        scenario = WHATIF_SCENARIOS.get(result.get("scenario"))
        kpi_name = result.get("kpi", "")
        kpi = KPI_LABELS.get(kpi_name)
        projected = result.get("projected")
        if scenario is None or kpi is None or projected is None:
            continue
        label, unit, _ = kpi
        if not verifier.bind("audit_projected", key, "/result/projected", unit):
            continue
        entity_id = item["args"].get("line_id") if result["scenario"] == "restore_mix" else item["args"].get("machine_id")
        subject = f"{entity_id} üzrə {label}" if entity_id else label
        if result.get("current") is not None and verifier.bind("audit_observed", key, "/result/current", unit):
            change = "cari {{audit_observed}} əvəzinə {{audit_projected}} səviyyəsində proqnozlaşdırılır"
        else:
            change = "{{audit_projected}} səviyyəsində proqnozlaşdırılır"
        text = verifier.text("impact.text", f"{scenario}, {subject} {change}.", [key])
        if text is None:
            continue
        is_pct = kpi_name in PERCENT_KPIS
        delta = result.get("delta")
        if delta is not None:
            value = round(delta * (100.0 if is_pct else 1.0), 2)
            impact_unit = "pp" if is_pct else "ədəd/saat"
        else:
            value = round(projected * (100.0 if is_pct else 1.0), 2)
            impact_unit = "%" if is_pct else "ədəd/saat"
        return {"text": _clip(text, 140), "value": value, "unit": impact_unit, "evidence_id": key}, _clip(text, 200)
    return None, None


def _normalize_owner(raw: str | None) -> str:
    if not isinstance(raw, str) or not raw.strip():
        return NEXT_STEP["owner"]
    cleaned = raw.strip()
    lowered = cleaned.casefold()
    for role in OWNER_ROLES:
        if role.casefold() == lowered or role.casefold() in lowered:
            return role
    aliases = {
        "quality": "Keyfiyyət",
        "keyfiy": "Keyfiyyət",
        "maintenance": "Texniki xidmət",
        "təmir": "Texniki xidmət",
        "texniki": "Texniki xidmət",
        "plan": "Planlama",
        "production": "İstehsalat",
        "operations": "İstehsalat",
        "istehsal": "İstehsalat",
        "supply": "Təchizat",
        "procurement": "Təchizat",
        "supplier": "Təchizat",
        "tədarük": "Təchizat",
    }
    for token, role in aliases.items():
        if token in lowered:
            return role
    return _clip(cleaned, 40)


def build_report(
    draft: dict | None, *, evidence: dict[str, dict], candidate: dict, hypotheses: dict[str, dict],
    model: str, cost_usd: float, tool_calls: int, interruption: str | None = None,
) -> dict:
    verifier = Verifier(evidence)
    draft = draft or {}
    all_evidence_ids = list(evidence)

    for item in draft.get("numbers", []):
        if not isinstance(item, dict) or not isinstance(item.get("name"), str):
            verifier.fail("numbers", "Invalid number binding entry.")
        elif item["name"].startswith("audit_"):
            verifier.fail(f"numbers.{item['name']}", "The audit_ prefix is reserved for deterministic report numbers.")
        else:
            verifier.bind(item.get("name"), item.get("evidence_id"), item.get("pointer"), item.get("unit"))

    what_draft = draft.get("what_happened")
    what = None
    if what_draft is not None:
        claims = verifier.claims("what_happened.claims", what_draft.get("claims"), required=True)
        if claims is not None and not any(headline_evidence(evidence[key], candidate) for key in claims):
            verifier.fail("what_happened.claims", "The headline needs the target KPI and standard time-window comparison.")
            claims = None
        if claims is None:
            template = _primary_template(verifier, candidate)
            claims = template["claims"]
        else:
            template = None
        text = verifier.text("what_happened.text", what_draft.get("text"), claims)
        if text and any(headline_evidence(evidence[key], candidate) for key in claims):
            what = {"text": text, "claims": claims}
        else:
            template = template or _primary_template(verifier, candidate)
            what = {"text": template["text"], "claims": list(dict.fromkeys([*claims, *template["claims"]]))}
    if what is None:
        what = _primary_template(verifier, candidate)

    final_hypotheses = _final_hypotheses(verifier, hypotheses)
    cause = _cause_report(verifier, candidate, final_hypotheses, draft.get("possible_cause"))

    kpi_card = _kpi_card(evidence, candidate)
    headline_text = None
    if "headline" in draft and draft["headline"] is not None:
        headline_text = verifier.headline_text("headline", draft["headline"], max_length=80)
    if headline_text is None:
        headline_text = _headline_fallback(candidate, kpi_card)

    confidence = cause["confidence"]
    verdict_plain = None
    if draft.get("verdict_plain"):
        checked_plain = verifier.text("verdict_badge.plain", draft["verdict_plain"], all_evidence_ids)
        if checked_plain and len(checked_plain) <= 110:
            # Do not keep an assertive model verdict if correlate_check forced abstention.
            if not (confidence == "insufficient" and draft.get("possible_cause", {}).get("confidence") != "insufficient"):
                verdict_plain = checked_plain
        elif checked_plain:
            verifier.fail("verdict_badge.plain", "Verdict plain text exceeds 110 characters.")
    verdict_badge = {
        "level": VERDICT_LEVELS.get(confidence, "müəyyən edilmədi"),
        "plain": verdict_plain or VERDICT_PLAIN_FALLBACKS.get(confidence, VERDICT_PLAIN_FALLBACKS["insufficient"]),
    }

    next_steps = []
    default_claims = cause["claims"] or what["claims"]
    for index, step in enumerate(draft.get("next_steps", [])[:3]):
        if not isinstance(step, dict):
            continue
        field = f"next_steps.{index}"
        citations = default_claims
        if "claims" in step:
            citations = verifier.claims(f"{field}.claims", step["claims"], required=True) or default_claims
        action = verifier.text(f"{field}.action", step["action"], citations) if "action" in step else None
        why = verifier.text(f"{field}.why", step["why"], citations) if "why" in step else None
        owner_raw = verifier.text(f"{field}.owner", step["owner"], citations) if "owner" in step else None
        next_steps.append({
            "action": _clip(action or NEXT_STEP["action"], 90),
            "owner": _normalize_owner(owner_raw) if owner_raw else NEXT_STEP["owner"],
            "why": _clip(why or NEXT_STEP["why"], 110),
            "claims": citations,
        })
    if not next_steps:
        next_steps.append({**NEXT_STEP, "claims": default_claims})

    unknowns_items: list[str] = []
    raw_unknowns = draft.get("unknowns")
    unknown_claims = (
        verifier.claims("unknowns.claims", draft["unknowns_claims"])
        if "unknowns_claims" in draft else None
    )
    unknown_scope = unknown_claims if unknown_claims else all_evidence_ids
    if isinstance(raw_unknowns, str) and raw_unknowns.strip().startswith("["):
        # Some models send the list JSON-encoded inside a string.
        try:
            decoded = json.loads(raw_unknowns)
            if isinstance(decoded, list):
                raw_unknowns = [item for item in decoded if isinstance(item, str)]
        except ValueError:
            pass
    if isinstance(raw_unknowns, list):
        for index, entry in enumerate(raw_unknowns[:2]):
            verified = verifier.text(f"unknowns.{index}", entry, unknown_scope)
            if verified:
                unknowns_items.append(_clip(verified, 110))
    elif isinstance(raw_unknowns, str):
        verified = verifier.text("unknowns", raw_unknowns, unknown_scope)
        if verified:
            unknowns_items.append(_clip(verified, 110))
    if not unknowns_items:
        unknowns_items = [UNKNOWNS_FALLBACK]
    if interruption:
        if len(unknowns_items) < 2:
            unknowns_items.append(_clip(interruption, 110))
        unknowns_str = " ".join(unknowns_items)
        if interruption not in unknowns_str:
            unknowns_str += f" {interruption}"
    else:
        unknowns_str = " ".join(unknowns_items)

    impact, default_business = _whatif_impact(verifier)
    business = None
    if draft.get("business"):
        checked_business = verifier.text("business", draft["business"], all_evidence_ids)
        if checked_business and len(checked_business) <= 200:
            business = checked_business
        elif checked_business:
            verifier.fail("business", "Business summary exceeds 200 characters.")
    if business is None:
        business = default_business

    needed_data: list[str] | None = None
    if confidence == "insufficient":
        checked_needed: list[str] = []
        raw_needed = draft.get("needed_data")
        if isinstance(raw_needed, list):
            for index, entry in enumerate(raw_needed[:3]):
                verified = verifier.text(f"needed_data.{index}", entry, all_evidence_ids)
                if verified:
                    checked_needed.append(_clip(verified, 110))
        needed_data = checked_needed or list(NEEDED_DATA_FALLBACK)

    charts = [
        {"type": EVIDENCE_CHARTS[item["tool"]], "evidence_id": key}
        for key, item in evidence.items() if item["tool"] in EVIDENCE_CHARTS
    ]
    methods = [
        {"tool": name, "plain": METHODS[name]}
        for name in dict.fromkeys(item["tool"] for item in evidence.values()) if name in METHODS
    ]

    report = {
        "headline": headline_text,
        "verdict_badge": verdict_badge,
        "kpi_card": kpi_card,
        "what_happened": what,
        "possible_cause": cause,
        "drivers": _drivers_from_evidence(evidence, candidate),
        "ruled_out": _ruled_out(verifier, final_hypotheses, draft.get("ruled_out"), all_evidence_ids),
        "next_steps": next_steps,
        "impact": impact,
        "business": business,
        "unknowns": unknowns_str,
        "unknowns_list": unknowns_items[:2],
        "hypotheses": final_hypotheses,
        "charts": charts,
        "method": methods,
        "numbers": verifier.numbers,
        "verification": verifier.summary(),
        "model": model,
        "cost_usd": cost_usd,
        "tool_calls": tool_calls,
        "replay": False,
    }
    if (segment_block := _segments_from_evidence(evidence, candidate)) is not None:
        report["segments"], report["segments_total"] = segment_block
    if needed_data is not None:
        report["needed_data"] = needed_data
    return report
