import type { AgentEvent, EntityRef } from '../agent/events';
import { incidentFocus, incidents, type BriefingKpi, type IncidentCopy } from '../content/incidents';
import { az } from '../i18n/az';
import type { AuditReport, AuditSelection, Data, Evidence, IncidentKey, OverviewResponse, RunMetadata, WireEvent } from './client';
import {
  clearDebugErrorFlag,
  clearDebugLog,
  entityBadgeHtml,
  entityDisplay,
  entityLabel,
  getDebugLog,
  getLastToolName,
  inferToolFromEvidenceId,
  isEnglishAscii,
  isToolErrorObservation,
  kpiBadgeHtml,
  kpiDisplay,
  kpiLabel,
  markDebugError,
  NEUTRAL_RETRY_TEXT,
  observationStepLabels,
  recordDebugEntry,
  resetEventAdapterState,
  setLastToolName,
  type DebugLogEntry,
  type LabelWithTag,
} from './display';

export {
  clearDebugLog,
  entityBadgeHtml,
  entityDisplay,
  entityLabel,
  getDebugLog,
  kpiBadgeHtml,
  kpiDisplay,
  kpiLabel,
  observationStepLabels,
  resetEventAdapterState,
  type DebugLogEntry,
  type LabelWithTag,
};

export type IncidentId = string;
export type BriefingIncident = Pick<IncidentCopy, 'title' | 'where' | 'teaser' | 'whyItMatters' | 'impact'> & {
  id: IncidentId;
  key?: IncidentKey;
  selection: AuditSelection;
  target: { line: string; entity: string };
  comparison?: string;
};

export interface BriefingData {
  headline: string;
  currentPeriod: string;
  baselinePeriod: string;
  kpis: BriefingKpi[];
  incidents: BriefingIncident[];
}

export interface MetricPair {
  baseline: number;
  current: number;
  delta?: number;
  relative?: number;
}

export interface KitagawaData {
  kpi: MetricPair & { unit: string };
  effects: { rate: number; mix: number; residual?: number };
  segments: { sku: string; baselineShare: number; currentShare: number; baselineRate: number; currentRate: number }[];
  simpson: boolean;
  line: string;
}

export interface MixProjection {
  rate: number;
  shares: { sku: string; share: number }[];
  delta?: number;
}

export type ChartData =
  | { kind: 'kitagawa_waterfall'; evidence: Evidence; data: KitagawaData }
  | { kind: 'lmdi_bridge'; evidence: Evidence; data: { baseline: number; current: number; availability: number; performance: number; quality: number } }
  | { kind: 'daily_series'; evidence: Evidence; data: { label: string; percent: boolean; points: { date: string; value: number | null }[] } }
  | { kind: 'crosstab_heatmap' | 'bar'; evidence: Evidence; data: { label: string; percent: boolean; dimensions: string[]; groups: { keys: string[]; rate: number; count?: number }[] } };

export interface AuditResult {
  report: AuditReport;
  charts: ChartData[];
  evidence: Map<string, Evidence>;
  unavailable: string[];
  loading: boolean;
  comparison?: MetricPair & { label: string; percent: boolean; increaseAdverse: boolean };
  mix?: KitagawaData;
}

export const toolLabels: Record<string, string> = {
  plant_overview: 'Zavodun göstəriciləri',
  scan_anomalies: 'Diqqət tələb edən dəyişikliklər',
  compare_kpi: az.log.compare,
  kitagawa_decompose: az.log.effect,
  lmdi_oee: 'Avadanlıq səmərəliliyinin bölgüsü',
  downtime_breakdown: az.log.downtime,
  daily_series: 'Gündəlik göstəricilər',
  scrap_crosstab: az.log.lots,
  material_trace: 'Material partiyasının izlənməsi',
  logs_search: 'İstehsal və təmir qeydləri',
  correlate_check: 'Əlaqəli dəyişikliklərin yoxlanması',
  whatif: az.whatIf,
  focus: 'Avadanlığa baxış',
  propose_hypothesis: 'Fərziyyə irəli sürülür',
  update_hypothesis: 'Fərziyyə yenilənir',
  finish: 'Hesabat hazırlanır',
};

const incidentCopy = new Map(incidents.map(incident => [incident.id, incident]));
const incidentMetrics = {
  mix: ['L1', 'units_per_run_hour'],
  cooling: ['M102', 'availability'],
  leak: ['M202', 'scrap_rate'],
  packing: ['M302', 'performance'],
} as const;

export function object(value: unknown): Data {
  return value != null && typeof value === 'object' && !Array.isArray(value) ? value as Data : {};
}

function entries(value: unknown): Data[] {
  return Array.isArray(value) ? value.map(object) : [];
}

export function string(value: unknown): string | undefined {
  return typeof value === 'string' && value.length ? value : undefined;
}

function trimmedString(value: unknown): string | undefined {
  if (typeof value !== 'string') return undefined;
  const trimmed = value.trim();
  return trimmed.length ? trimmed : undefined;
}

export function numeric(value: unknown): number | undefined {
  return typeof value === 'number' && Number.isFinite(value) ? value : undefined;
}

function textField(value: Data, ...keys: string[]) {
  return keys.map(key => string(value[key])).find(item => item !== undefined);
}

function numberField(value: Data, ...keys: string[]) {
  return keys.map(key => numeric(value[key])).find(item => item !== undefined);
}

export function number(value: number, digits = 1) {
  return value.toFixed(digits).replace('-', '−').replace('.', ',');
}

export function signed(value: number, digits = 1) {
  return (value > 0 ? '+' : '') + number(value, digits);
}

export function percentage(fraction: number, digits = 1) {
  return number(fraction * 100, digits) + '%';
}

function isPercent(kpi: string) {
  return ['availability', 'performance', 'quality', 'q_std', 'quality_std', 'oee', 'scrap_rate'].includes(kpi);
}

function formatKpi(value: number, kpi: string) {
  if (isPercent(kpi)) return percentage(value);
  const unit = kpi === 'units_per_run_hour' ? az.runUnit
    : kpi === 'good_per_planned_hour' ? 'yararlı ədəd / planlı saat' : '';
  return `${number(value, 2)}${unit ? ' ' + unit : ''}`;
}

function metricPair(value: unknown): MetricPair | undefined {
  const data = object(value);
  const baseline = numeric(object(data.baseline).value) ?? numberField(data, 'baseline', 'baseline_value', 'before', 'value_a', 'kpi0', 'R0', 'old');
  const current = numeric(object(data.current).value) ?? numberField(data, 'current', 'current_value', 'after', 'value_b', 'kpi1', 'R1', 'new');
  if (baseline == null || current == null) return;
  return {
    baseline, current,
    delta: numberField(data, 'delta', 'change', 'delta_abs'),
    relative: numberField(data, 'relative_change', 'relative_delta', 'relative'),
  };
}

function verdict(pair: MetricPair, kpi: string) {
  if (pair.baseline === pair.current) return 'sabit';
  const increased = pair.current > pair.baseline;
  return increased === (kpi !== 'scrap_rate') ? 'yaxşılaşıb' : 'pisləşib';
}

function period(value: unknown) {
  if (Array.isArray(value) && value.length === 2 && value.every(item => typeof item === 'string')) return value.join(' – ');
  const date = object(value);
  const start = textField(date, 'start', 'date_from', 'from');
  const end = textField(date, 'end', 'date_to', 'to');
  if (start && end) return `${start} – ${end}`;
  return string(value);
}

export function overviewData(response: OverviewResponse): BriefingData {
  const { entities, windows } = response.overview.result;
  const byId = new Map(entities.map(row => [row.entity.id, row.kpis]));
  const issues = response.cards.map((card): BriefingIncident => {
    const { id, type } = card.entity;
    const kpi = card.kpi;
    const copy = card.incident_key ? incidentCopy.get(card.incident_key) : undefined;
    const location = type === 'plant' || id.toUpperCase() === 'PLANT' ? 'Zavod üzrə' : entityLabel(id);
    const line = copy ? incidentFocus[copy.id][0] : type === 'machine' ? `L${id.charAt(1)}` : id;
    return {
      id: copy?.id ?? card.candidate_id,
      key: copy?.id,
      selection: copy ? { incident_key: copy.id } : { candidate_id: card.candidate_id },
      target: { line, entity: id },
      title: copy?.id === 'leak' ? 'Sızma sınağından keçməyən klapanların payı artıb'
        : copy?.title ?? `${location} · ${kpiLabel(kpi, 'short')}`,
      where: copy?.where ?? location,
      teaser: copy?.id === 'mix' ? 'Səbəb göründüyü kimi olmaya bilər.' : '',
      whyItMatters: copy?.id === 'cooling'
        ? 'Dayanmalar planlı iş vaxtını azaldır. Bu, saatlıq emal tempindən ayrı məsələdir.'
        : copy?.id === 'mix' ? 'Saatlıq temp istehsal planının yerinə yetirilməsinə təsir edir.'
          : copy?.id === 'leak' ? 'Sınaqdan keçməyən klapanlar təkrar iş və ya itki yaradır.'
            : copy?.whyItMatters ?? '',
      impact: copy?.impact ?? 'orta',
      comparison: `${formatKpi(card.baseline, kpi)} → ${formatKpi(card.current, kpi)}`,
    };
  });
  const briefingMetrics = [incidentMetrics.mix, incidentMetrics.cooling, ['L1', 'scrap_rate'], incidentMetrics.packing];
  const kpis = briefingMetrics.flatMap(([id, kpi]): BriefingKpi[] => {
    const pair = metricPair(byId.get(id)?.[kpi]);
    if (!pair) return [];
    return [{
      label: `${entityLabel(id, 'short')}: ${kpiLabel(kpi, 'short')}`,
      before: formatKpi(pair.baseline, kpi), now: formatKpi(pair.current, kpi), verdict: verdict(pair, kpi),
    }];
  });
  return {
    headline: issues.some(issue => issue.key === 'mix')
      ? `Emal sexində saatlıq məhsul azalıb. Zavod üzrə ${issues.length} göstərici diqqət tələb edir.`
      : issues.length ? `Bu dövrdə zavodda ${issues.length} göstərici diqqət tələb edir.`
        : 'Zavodun bu dövr üzrə göstəriciləri',
    currentPeriod: period(windows.current) ?? az.period,
    baselinePeriod: period(windows.baseline) ?? '7 sentyabr – 1 noyabr 2026',
    kpis,
    incidents: issues,
  };
}

export function auditEvent(event: WireEvent, fallbackTime: number): AgentEvent | undefined {
  if (event.kind === 'report' || event.kind === 'error') {
    resetEventAdapterState();
    return;
  }
  const t = typeof event.t === 'number' ? Math.max(0, event.t / 1000) : fallbackTime;
  if (event.kind === 'tool_call') {
    const rawTool = String(event.tool);
    setLastToolName(rawTool);
    const source = object(event.source);
    const labelAz = trimmedString(event.text_az);
    return {
      t, kind: 'tool_call', tool: labelAz ?? toolLabels[rawTool] ?? rawTool,
      args: object(event.args),
      source: string(event.source) ?? (Array.isArray(source.files) ? source.files.join(' · ') : undefined),
      rows: numeric(event.rows ?? source.rows),
    };
  }
  if (event.kind === 'observation') {
    const rawText = typeof event.text === 'string' ? event.text : '';
    if (isToolErrorObservation(event)) {
      recordDebugEntry({
        t,
        text: rawText || trimmedString(event.text_az) || '(debug observation)',
        tool: getLastToolName(),
        debug: event.debug === true || undefined,
      });
      if (!markDebugError()) return;
      return { t, kind: 'observation', text: NEUTRAL_RETRY_TEXT, entities: [] };
    }
    clearDebugErrorFlag();
    const evidenceId = string(event.evidenceId ?? event.evidence_id);
    const textAz = trimmedString(event.text_az);
    let text = textAz ?? rawText;
    if (!textAz && isEnglishAscii(rawText)) {
      const prevTool = getLastToolName();
      const toolKey = (prevTool && prevTool in observationStepLabels ? prevTool : undefined)
        ?? inferToolFromEvidenceId(evidenceId);
      const stepLabel = toolKey ? observationStepLabels[toolKey] : undefined;
      if (stepLabel) text = stepLabel;
    }
    return { ...event, t, text, evidenceId, entities: event.entities ?? [] } as AgentEvent;
  }
  if (event.kind === 'phase') {
    if (event.phase === 'scan' || event.phase === 'idle') resetEventAdapterState();
    const labelAz = trimmedString(event.text_az ?? event.label_az);
    return { ...event, t, label: labelAz ?? az.phase[event.phase] ?? event.label };
  }
  if (event.kind === 'focus') {
    const entities = event.entities.map(ref => ref.type === 'plant' ? { ...ref, id: 'plant' } : ref);
    const reasonAz = trimmedString(event.text_az ?? event.reason_az);
    return { ...event, t, entities, reason: reasonAz ?? event.reason };
  }
  if (event.kind === 'hypothesis') {
    const textAz = trimmedString(event.text_az);
    const reasonAz = trimmedString(event.reason_az);
    return {
      ...event,
      t,
      text: textAz ?? event.text,
      ...(reasonAz ? { reason: reasonAz } : {}),
    } as AgentEvent;
  }
  if (event.kind === 'finding') {
    const textAz = trimmedString(event.text_az);
    return (textAz ? { ...event, t, text: textAz } : { ...event, t }) as AgentEvent;
  }
}

export function replayTimestamp(data: RunMetadata, isReplay: boolean) {
  return data.replay_timestamp ?? data.replay_ts ?? data.recorded_at ?? data.source_timestamp
    ?? data.ts ?? data.timestamp ?? (isReplay ? undefined : data.started_at ?? data.created_at);
}

export function modeLabel(mode: 'live' | 'replay', timestamp?: string) {
  if (mode === 'live') return 'CANLI AUDİT · real AI agent';
  if (!timestamp) return 'DEMO REPLAY · auditin təkrarı';
  const date = new Date(timestamp);
  const formatted = Number.isFinite(date.getTime()) ? new Intl.DateTimeFormat('az-AZ', {
    dateStyle: 'medium', timeStyle: 'short', timeZone: 'Asia/Baku',
  }).format(date) : timestamp;
  return `DEMO REPLAY · ${formatted} tarixli auditin təkrarı`;
}

export function reportEvidenceIds(report: AuditReport) {
  const ceoIds = [
    report.kpi_card?.evidence_id,
    ...(report.segments?.map(segment => segment.evidence_id) ?? []),
    report.segments_total?.evidence_id,
    ...(report.drivers?.map(driver => driver.evidence_id) ?? []),
    report.impact?.evidence_id,
  ].filter((id): id is string => typeof id === 'string' && id.length > 0);
  return [...new Set([
    ...report.what_happened.claims, ...report.possible_cause.claims,
    ...report.next_steps.flatMap(step => step.claims),
    ...report.charts.map(chart => chart.evidence_id),
    ...Object.values(report.numbers).map(item => item.evidence_id),
    ...ceoIds,
  ])];
}

export function entityIds(evidence: Evidence) {
  return evidence.entities.map((ref: EntityRef) => ref.id);
}

export function evidenceFormula(evidence: Evidence) {
  const formula = evidence.result.formula ?? evidence.source.filters.formula;
  if (typeof formula === 'string') return formula;
  if (formula != null) return JSON.stringify(formula);
  if (evidence.tool === 'kitagawa_decompose') return az.evidenceRows.splitFormula;
  if (evidence.tool === 'lmdi_oee') return 'L(V₁, V₀) × ln(amil₁ ÷ amil₀)';
  if (evidence.tool === 'scrap_crosstab') return az.evidenceRows.scrapFormula;
  if (evidence.tool === 'downtime_breakdown') return 'Σ dayanma dəqiqələri ÷ Σ planlı saat';
  if (evidence.tool === 'scan_anomalies') return textField(object(evidence.result.method), 'statistic');
  if (evidence.tool === 'whatif' && evidence.args.scenario === 'restore_mix') return 'Σ ssenari payı × cari məhsul tempi';
  if (evidence.tool === 'whatif' && evidence.args.scenario === 'restore_availability') return 'A (baza) × P (cari) × Q (cari)';
  const measured = object(evidence.result.baseline ?? entries(evidence.result.points)[0]);
  const numerator = textField(measured, 'numerator_field');
  const denominator = textField(measured, 'denominator_field');
  if (numerator && denominator) {
    const divisor = numberField(measured, 'denominator_divisor') ?? 1;
    return `Σ ${numerator} ÷ (${divisor === 1 ? `Σ ${denominator}` : `Σ ${denominator} ÷ ${divisor}`})`;
  }
  const kpi = textField(evidence.args, 'kpi') ?? textField(evidence.result, 'kpi');
  const formulas: Record<string, string> = {
    units_per_run_hour: az.evidenceRows.rateFormula,
    scrap_rate: az.evidenceRows.scrapFormula,
    availability: az.evidenceRows.availableFormula,
    performance: az.evidenceRows.speedFormula,
  };
  return kpi ? formulas[kpi] : undefined;
}

export function evidencePeriod(evidence: Evidence) {
  const filters = evidence.source.filters;
  const windows = object(filters.windows ?? evidence.result.windows);
  return [period(windows.baseline ?? filters.baseline ?? filters.window_a ?? evidence.args.window_a),
    period(windows.current ?? filters.current ?? filters.window_b ?? evidence.args.window_b),
    period(evidence.args.window ?? filters.window)].filter(Boolean).join(' · ');
}

export function chartData(chart: AuditReport['charts'][number], evidence: Evidence): ChartData | undefined {
  const { result, args } = evidence;
  const type = chart.type;
  if (type === 'kitagawa_waterfall') {
    const pair = metricPair(result) ?? metricPair(result.kpi);
    const effects = object(result.effects);
    const rate = numberField(result, 'rate_effect', 'rate') ?? numberField(effects, 'rate', 'rate_effect');
    const mix = numberField(result, 'mix_effect', 'mix') ?? numberField(effects, 'mix', 'mix_effect');
    if (!pair || rate == null || mix == null) return;
    const rawSegments = result.segments ?? result.per_segment;
    const segments = (Array.isArray(rawSegments) ? entries(rawSegments)
      : Object.entries(object(rawSegments)).map(([sku, row]) => ({ sku, ...object(row) }))).flatMap(row => {
      const sku = textField(row, 'sku_id', 'sku', 'segment', 'id');
      const baselineShare = numberField(row, 'baseline_share', 'share_baseline', 'share0', 'w0');
      const currentShare = numberField(row, 'current_share', 'share_current', 'share1', 'w1');
      const baselineRate = numberField(row, 'baseline_rate', 'rate_baseline', 'rate0', 'r0');
      const currentRate = numberField(row, 'current_rate', 'rate_current', 'rate1', 'r1');
      if (!sku || baselineShare == null || currentShare == null || baselineRate == null || currentRate == null) return [];
      return [{ sku, baselineShare, currentShare, baselineRate, currentRate }];
    });
    const kpi = textField(args, 'kpi') ?? textField(result, 'kpi');
    return {
      kind: type, evidence,
      data: {
        kpi: { ...pair, unit: kpi === 'scrap_rate' ? 'pay' : az.runUnit },
        line: textField(args, 'line_id') ?? textField(result, 'line_id') ?? '',
        effects: { rate, mix, residual: numberField(result, 'residual') },
        simpson: result.simpson_reversal === true, segments,
      },
    };
  }
  if (type === 'lmdi_bridge') {
    const effects = object(result.effects);
    const baseline = numberField(result, 'V0', 'oee0', 'OEE0', 'baseline_oee', 'baseline');
    const current = numberField(result, 'V1', 'oee1', 'OEE1', 'current_oee', 'current');
    const availability = numberField(effects, 'A', 'availability') ?? numberField(result, 'availability_effect', 'effect_a');
    const performance = numberField(effects, 'P', 'performance') ?? numberField(result, 'performance_effect', 'effect_p');
    const quality = numberField(effects, 'Q', 'Q_std', 'quality_std', 'quality') ?? numberField(result, 'quality_effect', 'effect_q');
    if (baseline == null || current == null || availability == null || performance == null || quality == null) return;
    return { kind: type, evidence, data: { baseline, current, availability, performance, quality } };
  }
  if (type === 'daily_series') {
    const kpi = textField(result, 'kpi') ?? textField(args, 'kpi') ?? '';
    const points = entries(result.points ?? result.series ?? result.daily).flatMap(row => {
      const date = textField(row, 'date', 'day');
      if (!date) return [];
      return [{ date, value: numberField(row, 'value', kpi) ?? null }];
    }).sort((a, b) => a.date.localeCompare(b.date));
    if (!points.some(point => point.value != null)) return;
    return { kind: type, evidence, data: { label: kpiLabel(kpi), percent: isPercent(kpi), points } };
  }
  const tables = Object.entries(object(result.tables));
  const mostDetailed = tables.reduce<[string, unknown] | undefined>((best, row) =>
    !best || row[0].split('|').length > best[0].split('|').length ? row : best, undefined);
  const dimensions = mostDetailed ? mostDetailed[0].split('|')
    : Array.isArray(args.dims) ? args.dims.filter((item): item is string => typeof item === 'string') : [];
  const sourceRows = mostDetailed ? Object.values(object(mostDetailed[1])).map(object)
    : entries(result.rows ?? result.groups ?? result.cells ?? result.table ?? result.top_changes);
  if (type === 'bar' && evidence.tool === 'compare_kpi') {
    const pair = metricPair(result);
    if (!pair) return;
    const kpi = textField(result, 'kpi') ?? '';
    return { kind: type, evidence, data: {
      label: kpiLabel(kpi), percent: isPercent(kpi), dimensions: [], groups: [
        { keys: [az.baseline], rate: pair.baseline }, { keys: [az.current], rate: pair.current },
      ],
    } };
  }
  const grouped = sourceRows.flatMap(row => {
    const rate = numberField(row, 'rate', 'scrap_rate', 'reject_rate', 'value', 'minutes', 'current_minutes', 'delta_minutes_per_planned_hour');
    const keys = dimensions.map(dim => textField(row, dim) ?? textField(object(row.group ?? row.keys), dim) ?? '—');
    if (!keys.length) keys.push(textField(row, 'label', 'id', 'reason_code', 'reason_group') ?? '—');
    if (rate == null) return [];
    return [{ keys, rate, count: numberField(row, 'units', 'total_units', 'produced', 'n', 'count') }];
  });
  if (!grouped.length) return;
  return { kind: type, evidence, data: { label: type === 'crosstab_heatmap' ? kpiLabel('scrap_rate') : 'Müqayisə',
    percent: evidence.tool === 'scrap_crosstab', dimensions, groups: grouped } };
}

export function projectionData(evidence: Evidence): MixProjection | undefined {
  const { result } = evidence;
  const rate = numberField(result, 'projected', 'projected_kpi', 'projected_rate', 'projected_units_per_run_hour', 'value');
  if (rate == null) return;
  const shareData = result.projected_shares ?? result.shares;
  const shares = Array.isArray(shareData)
    ? entries(shareData).flatMap(row => {
      const sku = textField(row, 'sku', 'sku_id', 'segment', 'id');
      const share = numberField(row, 'share', 'projected_share', 'scenario_share');
      return sku && share != null ? [{ sku, share }] : [];
    })
    : Object.entries(object(shareData)).flatMap(([sku, value]) => numeric(value) == null ? [] : [{ sku, share: Number(value) }]);
  return { rate, shares, delta: numeric(result.delta) };
}

export function comparisonData(evidence: Evidence, incident: BriefingIncident): AuditResult['comparison'] {
  if (evidence.tool !== 'compare_kpi' || evidence.args.entity_id !== incident.target.entity) return;
  const kpi = string(evidence.result.kpi);
  const expectedKpi = incident.key ? incidentMetrics[incident.key][1] : incident.id.split(':').at(-1);
  if (!kpi || kpi !== expectedKpi) return;
  const pair = metricPair(evidence.result);
  if (!pair) return;
  return { ...pair, label: kpiLabel(kpi), percent: isPercent(kpi), increaseAdverse: kpi === 'scrap_rate' };
}

export function formatReportNumber({ value, unit }: AuditReport['numbers'][string]) {
  if (unit === '%') return percentage(value, 2);
  if (unit === 'pp') return `${signed(value * 100, 2)} faiz bəndi`;
  if (unit === 'units/run-h') return `${number(value, 2)} ${az.runUnit}`;
  if (!unit || unit === 'ratio') return number(value, 4);
  return `${number(value, 2)} ${unit}`;
}

const reportText: Readonly<Record<string, string>> = {
  'The KPI comparison is available in the attached evidence.': 'Göstəricinin müqayisəsi əlavə edilmiş sübutlarda göstərilib.',
  'The plant scan flagged the KPI for investigation.': 'Zavod üzrə yoxlama bu göstəricini araşdırma üçün seçdi.',
  'The audit did not produce a verified KPI comparison.': 'Auditdə göstəricinin yoxlanmış müqayisəsi əldə edilmədi.',
  'None of the checked operational signals changed beyond baseline variation. The cause remains unknown.':
    'Yoxlanan istehsal siqnalları baza dövrünün adi dəyişkənlik həddini aşmayıb. Səbəb müəyyən edilməyib.',
  'Some logged signals changed, but the measured signals during run time did not explain the performance loss.':
    'Bəzi qeydə alınmış göstəricilər dəyişib. İş vaxtı üzrə ölçülər isə sürət itkisini izah etmir.',
  'The available evidence does not isolate a driver for the KPI change.':
    'Mövcud sübutlarla göstəricinin dəyişmə səbəbini ayırd etmək olmur.',
  'Collect independent observations of the affected process and reconcile them with the KPI records.':
    'Bu proses üzrə əlavə müşahidələr toplayın və onları göstəricinin qeydləri ilə tutuşdurun.',
  'Operations and quality': 'İstehsal və keyfiyyət',
  'Additional observations can test explanations the available records leave unresolved.':
    'Əlavə müşahidələr mövcud qeydlərin açıq saxladığı fərziyyələri yoxlamağa kömək edə bilər.',
  'The underlying mechanism and the effect of any intervention still need independent validation.':
    'Dəyişmənin səbəbi və görüləcək tədbirin təsiri əlavə yoxlama tələb edir.',
};

export function reportUnknowns(report: Pick<AuditReport, 'unknowns'>): string[] {
  const raw: unknown = report.unknowns;
  if (Array.isArray(raw)) return raw.filter((item): item is string => typeof item === 'string' && item.trim().length > 0);
  return typeof raw === 'string' && raw.trim().length > 0 ? [raw] : [];
}

export function localizedReport(report: AuditReport, incident: BriefingIncident): AuditReport {
  const translated = (text: string) => reportText[text] ?? text;
  const { audit_baseline: before, audit_current: after, audit_change: delta } = report.numbers ?? {};
  const fallbackComparison = / moved from .* to .*, a change of /u.test(report.what_happened.text) && before && after && delta;
  const kpi = incident.key ? incidentMetrics[incident.key][1] : incident.id.split(':').at(-1) ?? '';
  const kpiName = kpi ? kpiLabel(kpi) : 'göstərici';
  const lowerKpiName = kpiName.charAt(0).toLocaleLowerCase('az-AZ') + kpiName.slice(1);
  const rawUnknowns: unknown = report.unknowns;
  const unknowns = (Array.isArray(rawUnknowns)
    ? rawUnknowns
    : typeof rawUnknowns === 'string'
      ? translated(rawUnknowns)
      : rawUnknowns) as AuditReport['unknowns'];
  return {
    ...report,
    what_happened: {
      ...report.what_happened,
      text: fallbackComparison
        ? `${incident.where} üzrə ${lowerKpiName} ${formatReportNumber(before)} → ${formatReportNumber(after)} oldu. Fərq ${formatReportNumber(delta)}.`
        : translated(report.what_happened.text),
    },
    possible_cause: { ...report.possible_cause, text: translated(report.possible_cause.text) },
    next_steps: Array.isArray(report.next_steps)
      ? report.next_steps.map(step => ({
        ...step, owner: translated(step.owner), action: translated(step.action), why: translated(step.why),
      }))
      : [],
    unknowns,
  };
}
