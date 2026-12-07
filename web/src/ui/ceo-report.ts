import '../styles/ceo-report.css';
import { incidents, uiCopy, type IncidentCopy } from '../content/incidents';
import { az } from '../i18n/az';
import { fixture, secondary } from '../mock/fixture';
import {
  formatReportNumber, number, percentage, signed, type AuditResult, type BriefingIncident,
} from '../api/adapters';
import type { AuditReport } from '../api/client';
import { mixControl, symbol } from './charts';
import { escape } from './html';
import { entityName, entityTag } from './names';
import { installPdfExport } from './pdf';

installPdfExport();

export type VerdictLevel = 'təsdiqləndi' | 'qismən' | 'müəyyən edilmədi';

export interface CeoVerdictBadge {
  level: VerdictLevel;
  plain?: string;
}

export interface CeoKpiCard {
  label: string;
  entity_label?: string;
  baseline: number;
  current: number;
  delta?: number;
  unit?: string;
  evidence_id?: string;
  better_when?: 'higher' | 'lower';
  period_labels?: { baseline?: string; current?: string };
}

export interface CeoSegmentRow {
  label: string;
  baseline: number;
  current: number;
  delta_pct: number;
  evidence_id?: string;
}

export interface CeoDriverRow {
  label: string;
  contribution: number;
  unit?: string;
  direction?: 'adverse' | 'favourable' | 'neutral';
  evidence_id?: string;
}

export interface CeoRuledOutItem {
  hypothesis: string;
  why: string;
}

export interface CeoImpact {
  text: string;
  value?: number;
  unit?: string;
  evidence_id?: string;
}

export interface CeoNextStep {
  action: string;
  owner: string;
  why?: string;
  claims?: string[];
}

export interface CeoReportExtension {
  headline?: string;
  verdict_badge?: CeoVerdictBadge;
  kpi_card?: CeoKpiCard;
  segments?: CeoSegmentRow[];
  segments_total?: CeoSegmentRow;
  drivers?: CeoDriverRow[];
  ruled_out?: CeoRuledOutItem[];
  impact?: CeoImpact | null;
  business?: string;
  needed_data?: string[];
  synthetic?: boolean;
}

type ExtendedReport = Omit<AuditReport, 'unknowns'> & {
  unknowns: string | string[];
  unknowns_list?: string[];
} & CeoReportExtension;

const demoIncidentsById = new Map<IncidentCopy['id'], IncidentCopy>(
  incidents.map(item => [item.id, item]),
);

const DOC_CODES: Readonly<Record<string, string>> = {
  mix: 'FP-11-F1',
  cooling: 'FP-11-F2',
  leak: 'FP-11-F4',
  packing: 'FP-11-F5',
};

function cleanText(value: unknown): string {
  return typeof value === 'string' ? value.trim() : '';
}

function splitFirstSentence(text: string): { first: string; rest: string } {
  const trimmed = text.trim();
  if (!trimmed) return { first: '', rest: '' };
  for (let i = 0; i < trimmed.length - 1; i++) {
    const ch = trimmed[i];
    if ((ch === '.' || ch === '!' || ch === '?') && /\s/u.test(trimmed[i + 1])) {
      // Avoid splitting decimal numbers like 18.6 or single-letter initials
      const prev = trimmed[i - 1] ?? '';
      if (ch === '.' && /\d/u.test(prev) && /\d/u.test(trimmed[i + 2] ?? '')) continue;
      return {
        first: trimmed.slice(0, i + 1).trim(),
        rest: trimmed.slice(i + 1).trim(),
      };
    }
  }
  return { first: trimmed, rest: '' };
}

function fitBudget(text: string, maxChars: number): { short: string; overflow: string } {
  const trimmed = text.trim();
  if (!trimmed) return { short: '', overflow: '' };
  const { first, rest } = splitFirstSentence(trimmed);
  if (first.length <= maxChars) {
    return { short: first, overflow: rest };
  }
  const cut = first.slice(0, maxChars - 1);
  const space = cut.lastIndexOf(' ');
  const short = (space > maxChars * 0.55 ? cut.slice(0, space) : cut).replace(/[,;:\-–—]+$/u, '') + '…';
  return { short, overflow: trimmed };
}

function humanize(label: string, form: 'label' | 'short' = 'short'): string {
  const mapped = entityName(label, form);
  return mapped || label;
}

function humanizeWithTag(label: string, form: 'label' | 'short' = 'short'): string {
  const human = entityName(label, form);
  if (human !== label) {
    return `${escape(human)} ${entityTag(label)}`;
  }
  return escape(label);
}

function isPercentUnit(unit?: string): boolean {
  if (!unit) return false;
  const u = unit.trim().toLowerCase();
  return u === '%' || u === 'percent' || u === 'pay' || u === 'ratio';
}

function formatUnitLabel(unit?: string): string {
  if (!unit) return '';
  if (unit === 'units/run-h') return az.runUnit;
  if (unit === 'pay' || unit === '%') return '';
  if (unit === 'pp') return 'faiz bəndi';
  return unit;
}

function formatKpiPair(card: CeoKpiCard, isAbstain: boolean): {
  deltaText: string;
  rangeText: string;
  unitText: string;
  tone: 'adverse' | 'favourable' | 'abstain' | 'neutral';
  arrow: 'up' | 'down' | 'flat';
} {
  const { baseline, current } = card;
  const betterWhen = card.better_when ?? 'higher';
  const rawDiff = current - baseline;
  const arrow: 'up' | 'down' | 'flat' = rawDiff > 1e-6 ? 'up' : rawDiff < -1e-6 ? 'down' : 'flat';

  let tone: 'adverse' | 'favourable' | 'abstain' | 'neutral' = 'neutral';
  if (isAbstain) {
    tone = 'abstain';
  } else if (arrow !== 'flat') {
    const improved = betterWhen === 'higher' ? rawDiff > 0 : rawDiff < 0;
    tone = improved ? 'favourable' : 'adverse';
  }

  const pctLike = isPercentUnit(card.unit);
  if (pctLike) {
    const isFraction = Math.abs(baseline) <= 1.5 && Math.abs(current) <= 1.5;
    const bPct = isFraction ? baseline * 100 : baseline;
    const cPct = isFraction ? current * 100 : current;
    const diffPp = card.delta != null
      ? (isFraction && Math.abs(card.delta) <= 1.5 ? card.delta * 100 : card.delta)
      : cPct - bPct;
    return {
      deltaText: `${signed(diffPp, 1)} bənd`,
      rangeText: `${number(bPct, 1)}% → ${number(cPct, 1)}%`,
      unitText: '',
      tone,
      arrow,
    };
  }

  const relPct = baseline !== 0 ? ((current / baseline) - 1) * 100 : 0;
  const deltaText = baseline !== 0
    ? `${signed(relPct, 1)}%`
    : `${signed(card.delta ?? rawDiff, 2)}`;

  return {
    deltaText,
    rangeText: `${number(baseline, 2)} → ${number(current, 2)}`,
    unitText: formatUnitLabel(card.unit),
    tone,
    arrow,
  };
}

function normalizeDeltaPct(seg: CeoSegmentRow): number {
  const raw = seg.delta_pct;
  if (seg.baseline !== 0) {
    const expectedPct = ((seg.current / seg.baseline) - 1) * 100;
    if (Math.abs(raw) <= 1.5 && Math.abs(raw * 100 - expectedPct) < Math.abs(raw - expectedPct)) {
      return raw * 100;
    }
  }
  return raw;
}

function slopeSvg(direction: 'up' | 'down' | 'flat', toneClass: string): string {
  const path = direction === 'up' ? 'M2 12 L22 2'
    : direction === 'down' ? 'M2 2 L22 12'
      : 'M2 7 L22 7';
  const ends = direction === 'up'
    ? '<circle cx="2" cy="12" r="2"/><circle cx="22" cy="2" r="2"/>'
    : direction === 'down'
      ? '<circle cx="2" cy="2" r="2"/><circle cx="22" cy="12" r="2"/>'
      : '<circle cx="2" cy="7" r="2"/><circle cx="22" cy="7" r="2"/>';
  return `<svg class="ceo-slope-svg ${toneClass}" viewBox="0 0 24 14" aria-hidden="true"><path d="${path}"/>${ends}</svg>`;
}

function downloadArrowSvg(): string {
  return `<svg class="symbol" viewBox="0 0 20 20" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true"><path d="M10 3.5v9.5m0 0-3.8-3.8M10 13l3.8-3.8M4 16.5h12"/></svg>`;
}

function traceButton(evidenceId?: string): string {
  if (!evidenceId) return '';
  return `<button class="trace-link" type="button" data-action="trace" data-id="${escape(evidenceId)}">${az.evidenceMore}</button>`;
}

function formatDriverValue(driver: CeoDriverRow): string {
  const u = (driver.unit ?? '').trim();
  const val = driver.contribution;
  if (u === 'pp' || u === 'f.b.' || u === 'faiz bəndi') {
    const scaled = Math.abs(val) <= 1.5 && u === 'pp' ? val * 100 : val;
    return `${signed(scaled, 1)} f.b.`;
  }
  if (u === '%') {
    const scaled = Math.abs(val) <= 1.5 ? val * 100 : val;
    return `${number(scaled, 1)}%`;
  }
  if (u === 'units/run-h') {
    return `${signed(val, 2)} ${az.runUnit}`;
  }
  return `${signed(val, 2)}${u ? ' ' + u : ''}`;
}

function resolveVerdictLevel(report: ExtendedReport): VerdictLevel {
  const level = report.verdict_badge?.level;
  if (level === 'təsdiqləndi' || level === 'qismən' || level === 'müəyyən edilmədi') {
    return level;
  }
  if (report.possible_cause.confidence === 'supported') return 'təsdiqləndi';
  if (report.possible_cause.confidence === 'partial') return 'qismən';
  return 'müəyyən edilmədi';
}

function stampMeta(level: VerdictLevel): { glyph: string; text: string; cssClass: string } {
  if (level === 'təsdiqləndi') {
    return { glyph: '✓', text: 'Səbəb tapıldı', cssClass: 'status-stamp--supported' };
  }
  if (level === 'qismən') {
    return { glyph: '◐', text: 'Qismən təsdiqləndi', cssClass: 'status-stamp--partial' };
  }
  return { glyph: '?', text: 'Səbəb müəyyən edilmədi', cssClass: 'status-stamp--abstain' };
}

function normalizeUnknowns(raw: string | string[] | undefined, fallback?: string): string[] {
  if (Array.isArray(raw)) {
    const items = raw.map(item => cleanText(item)).filter(Boolean).slice(0, 2);
    if (items.length) return items;
  } else if (typeof raw === 'string' && raw.trim()) {
    return [raw.trim()];
  }
  return fallback ? [fallback] : [];
}

function resolveKpiCard(
  incident: BriefingIncident,
  audit: AuditResult,
  report: ExtendedReport,
): { card?: CeoKpiCard; usedMock: boolean } {
  if (report.kpi_card) {
    return { card: report.kpi_card, usedMock: false };
  }

  if (report.segments_total) {
    const t = report.segments_total;
    return {
      card: {
        label: t.label || 'Cəmi',
        entity_label: humanize(incident.target.entity, 'label'),
        baseline: t.baseline,
        current: t.current,
        delta: t.current - t.baseline,
        unit: audit.mix?.kpi.unit ?? az.runUnit,
        evidence_id: t.evidence_id,
        better_when: incident.key === 'leak' ? 'lower' : 'higher',
        period_labels: { baseline: az.baselinePeriod, current: az.currentPeriod },
      },
      usedMock: false,
    };
  }

  if (audit.mix) {
    const { kpi, line } = audit.mix;
    return {
      card: {
        label: kpi.unit === 'pay' ? 'Brak payı' : 'Sex cəmi',
        entity_label: humanize(line || incident.target.entity, 'label'),
        baseline: kpi.baseline,
        current: kpi.current,
        delta: kpi.current - kpi.baseline,
        unit: kpi.unit,
        better_when: kpi.unit === 'pay' ? 'lower' : 'higher',
        period_labels: { baseline: az.baselinePeriod, current: az.currentPeriod },
      },
      usedMock: false,
    };
  }

  if (audit.comparison) {
    const c = audit.comparison;
    return {
      card: {
        label: c.label,
        entity_label: humanize(incident.target.entity, 'label'),
        baseline: c.baseline,
        current: c.current,
        delta: c.delta ?? (c.current - c.baseline),
        unit: c.percent ? '%' : '',
        better_when: c.increaseAdverse ? 'lower' : 'higher',
        period_labels: { baseline: az.baselinePeriod, current: az.currentPeriod },
      },
      usedMock: false,
    };
  }

  const before = report.numbers.audit_baseline;
  const after = report.numbers.audit_current;
  if (before && after) {
    const isScrap = incident.key === 'leak' || incident.id.includes('scrap');
    return {
      card: {
        label: isScrap ? 'Qüsur payı' : 'Əsas göstərici',
        entity_label: humanize(incident.target.entity, 'label'),
        baseline: before.value,
        current: after.value,
        delta: after.value - before.value,
        unit: before.unit,
        evidence_id: after.evidence_id || before.evidence_id,
        better_when: isScrap ? 'lower' : 'higher',
        period_labels: { baseline: az.baselinePeriod, current: az.currentPeriod },
      },
      usedMock: false,
    };
  }

  // Fallback to mock fixture numbers for demo incidents
  if (incident.key === 'mix') {
    return {
      card: {
        label: 'Sex cəmi',
        entity_label: humanize('L1', 'label'),
        baseline: fixture.kpi.baseline,
        current: fixture.kpi.current,
        delta: fixture.kpi.current - fixture.kpi.baseline,
        unit: fixture.kpi.unit,
        better_when: 'higher',
        period_labels: { baseline: az.baselinePeriod, current: az.currentPeriod },
      },
      usedMock: true,
    };
  }
  if (incident.key === 'cooling') {
    return {
      card: {
        label: 'İşlək vaxt payı',
        entity_label: humanize('M102', 'label'),
        baseline: secondary.F2_M102_availability.baseline,
        current: secondary.F2_M102_availability.current,
        unit: '%',
        better_when: 'higher',
        period_labels: { baseline: az.baselinePeriod, current: az.currentPeriod },
      },
      usedMock: true,
    };
  }
  if (incident.key === 'leak') {
    return {
      card: {
        label: 'Sızma brakı',
        entity_label: humanize('M202', 'label'),
        baseline: secondary.F4_M202.other_lots_reject_pct,
        current: secondary.F4_M202.lot_reject_pct,
        unit: '%',
        better_when: 'lower',
        period_labels: { baseline: 'Digər partiyalar', current: 'Qüsurlu partiya' },
      },
      usedMock: true,
    };
  }
  if (incident.key === 'packing') {
    return {
      card: {
        label: 'Normaya nisbətən sürət',
        entity_label: humanize('M302', 'label'),
        baseline: secondary.F5_M302_performance.baseline,
        current: secondary.F5_M302_performance.current,
        unit: '%',
        better_when: 'higher',
        period_labels: { baseline: az.baselinePeriod, current: az.currentPeriod },
      },
      usedMock: true,
    };
  }

  return { card: undefined, usedMock: false };
}

function resolveSegments(
  incident: BriefingIncident,
  audit: AuditResult,
  report: ExtendedReport,
): { segments: CeoSegmentRow[]; bridge?: string; usedMock: boolean } {
  if (Array.isArray(report.segments) && report.segments.length > 0) {
    const hpx = audit.mix?.segments.find(s => s.sku === 'VB-HPX');
    const bridge = hpx && hpx.currentShare > hpx.baselineShare
      ? az.mixBridge(percentage(hpx.baselineShare, 0), percentage(hpx.currentShare, 0))
      : undefined;
    return { segments: report.segments.slice(0, 4), bridge, usedMock: false };
  }

  if (audit.mix?.segments.length) {
    const hpx = audit.mix.segments.find(s => s.sku === 'VB-HPX');
    const bridge = hpx && hpx.currentShare > hpx.baselineShare
      ? az.mixBridge(percentage(hpx.baselineShare, 0), percentage(hpx.currentShare, 0))
      : undefined;
    return {
      segments: audit.mix.segments.slice(0, 4).map(seg => ({
        label: seg.sku,
        baseline: seg.baselineRate,
        current: seg.currentRate,
        delta_pct: seg.baselineRate ? ((seg.currentRate / seg.baselineRate) - 1) * 100 : 0,
      })),
      bridge,
      usedMock: false,
    };
  }

  if (incident.key === 'mix' && report.replay) {
    const hpx = fixture.segments.find(s => s.sku === 'VB-HPX');
    const bridge = hpx && hpx.currentShare > hpx.baselineShare
      ? az.mixBridge(percentage(hpx.baselineShare, 0), percentage(hpx.currentShare, 0))
      : undefined;
    return {
      segments: fixture.segments.slice(0, 4).map(seg => ({
        label: seg.sku,
        baseline: seg.baselineRate,
        current: seg.currentRate,
        delta_pct: seg.baselineRate ? ((seg.currentRate / seg.baselineRate) - 1) * 100 : 0,
      })),
      bridge,
      usedMock: true,
    };
  }

  return { segments: [], usedMock: false };
}

function resolveDrivers(
  incident: BriefingIncident,
  audit: AuditResult,
  report: ExtendedReport,
  kpiCard?: CeoKpiCard,
): { title: string; drivers: CeoDriverRow[]; usedMock: boolean } {
  if (Array.isArray(report.drivers) && report.drivers.length > 0) {
    return { title: 'Əsas amillər', drivers: report.drivers.slice(0, 3), usedMock: false };
  }

  const lmdi = audit.charts.find(c => c.kind === 'lmdi_bridge');
  if (lmdi && lmdi.kind === 'lmdi_bridge') {
    const { availability, performance, quality } = lmdi.data;
    const rows: CeoDriverRow[] = [
      { label: 'İşlək vaxt təsiri', contribution: availability, unit: 'pp', direction: availability < 0 ? 'adverse' : 'favourable', evidence_id: lmdi.evidence.evidence_id },
      { label: 'Sürət təsiri', contribution: performance, unit: 'pp', direction: performance < 0 ? 'adverse' : 'favourable', evidence_id: lmdi.evidence.evidence_id },
      { label: 'Keyfiyyət təsiri', contribution: quality, unit: 'pp', direction: quality < 0 ? 'adverse' : 'favourable', evidence_id: lmdi.evidence.evidence_id },
    ];
    rows.sort((a, b) => Math.abs(b.contribution) - Math.abs(a.contribution));
    return { title: 'Əsas amillər', drivers: rows.slice(0, 3), usedMock: false };
  }

  const grouped = audit.charts.find(c => c.kind === 'crosstab_heatmap' || c.kind === 'bar');
  if (grouped && (grouped.kind === 'crosstab_heatmap' || grouped.kind === 'bar') && grouped.data.groups.length) {
    const sorted = [...grouped.data.groups].sort((a, b) => Math.abs(b.rate) - Math.abs(a.rate)).slice(0, 3);
    const maxRate = Math.max(...sorted.map(g => Math.abs(g.rate)), 0);
    return {
      title: grouped.data.label || 'Seqmentlər üzrə paylanma',
      drivers: sorted.map((g, idx) => ({
        label: g.keys.map(k => humanize(k, 'short')).join(' · '),
        contribution: g.rate,
        unit: grouped.data.percent ? '%' : '',
        direction: idx === 0 && g.rate >= maxRate * 0.85 ? 'adverse' : 'neutral',
        evidence_id: grouped.evidence.evidence_id,
      })),
      usedMock: false,
    };
  }

  if (incident.key === 'leak') {
    return {
      title: 'Partiyalar üzrə sızma brakı',
      drivers: [
        { label: 'Şərti qəbul edilmiş partiya', contribution: secondary.F4_M202.lot_reject_pct, unit: '%', direction: 'adverse' },
        { label: 'Digər möhür dəsti partiyaları', contribution: secondary.F4_M202.other_lots_reject_pct, unit: '%', direction: 'neutral' },
      ],
      usedMock: true,
    };
  }

  if (kpiCard) {
    const pct = isPercentUnit(kpiCard.unit);
    const bVal = pct && Math.abs(kpiCard.baseline) <= 1.5 ? kpiCard.baseline * 100 : kpiCard.baseline;
    const cVal = pct && Math.abs(kpiCard.current) <= 1.5 ? kpiCard.current * 100 : kpiCard.current;
    const adverse = (kpiCard.better_when ?? 'higher') === 'higher' ? cVal < bVal : cVal > bVal;
    return {
      title: kpiCard.label || 'Dövr müqayisəsi',
      drivers: [
        { label: kpiCard.period_labels?.baseline ?? az.baseline, contribution: bVal, unit: pct ? '%' : formatUnitLabel(kpiCard.unit), direction: 'neutral' },
        { label: kpiCard.period_labels?.current ?? az.current, contribution: cVal, unit: pct ? '%' : formatUnitLabel(kpiCard.unit), direction: adverse ? 'adverse' : 'favourable' },
      ],
      usedMock: false,
    };
  }

  return { title: 'Əsas amillər', drivers: [], usedMock: false };
}

function resolveRuledOut(
  incident: BriefingIncident,
  report: ExtendedReport,
  isAbstain: boolean,
): CeoRuledOutItem[] {
  if (Array.isArray(report.ruled_out) && report.ruled_out.length > 0) {
    return report.ruled_out
      .filter(item => cleanText(item.hypothesis))
      .slice(0, 3)
      .map(item => ({
        hypothesis: cleanText(item.hypothesis),
        why: cleanText(item.why),
      }));
  }

  const fromHypotheses = report.hypotheses
    .filter(h => h.status === 'ruled_out')
    .slice(0, 3)
    .map(h => ({ hypothesis: h.text, why: '' }));
  if (fromHypotheses.length) return fromHypotheses;

  if (isAbstain && incident.key === 'packing') {
    return [
      { hypothesis: 'Növbələr üzrə fərq', why: 'Sürət itkisi bütün növbələrdə oxşardır.' },
      { hypothesis: 'Məhsul çeşidi (standart / ixrac)', why: 'Hər iki qablaşdırma növündə yavaşlama eynidir.' },
      { hypothesis: 'Planlı dayanma qeydləri', why: 'Dayanma jurnalında uyğun artım qeydə alınmayıb.' },
    ];
  }

  return [];
}

function resolveNeededData(
  incident: BriefingIncident,
  report: ExtendedReport,
  steps: CeoNextStep[],
): string[] {
  if (Array.isArray(report.needed_data) && report.needed_data.length > 0) {
    return report.needed_data.map(cleanText).filter(Boolean).slice(0, 3);
  }
  if (incident.key === 'packing') {
    return [
      'Qablaşdırma dəzgahının PLC sürət və dövr vaxtı qeydləri',
      'İki həftəlik qısa dayanmaların növbə jurnalı',
      'Yeni qeydlərlə təkrar yoxlama',
    ];
  }
  const fromSteps = steps.map(s => fitBudget(s.action, 76).short).filter(Boolean).slice(0, 3);
  if (fromSteps.length) return fromSteps;
  return ['Proses üzrə əlavə dövr vaxtı və qısa dayanma qeydləri'];
}

function renderHeroVisual(
  isAbstain: boolean,
  kpiCard: CeoKpiCard | undefined,
  segments: CeoSegmentRow[],
  segmentBridge: string | undefined,
  driversTitle: string,
  drivers: CeoDriverRow[],
  neededData: string[],
): string {
  const kpiHtml = kpiCard ? (() => {
    const formatted = formatKpiPair(kpiCard, isAbstain);
    const arrowGlyph = formatted.arrow === 'up' ? '↗' : formatted.arrow === 'down' ? '↘' : '→';
    const periods = kpiCard.period_labels?.baseline && kpiCard.period_labels?.current
      ? `${kpiCard.period_labels.baseline} → ${kpiCard.period_labels.current}`
      : '';
    return `<div class="ceo-kpi-card ceo-kpi-card--${formatted.tone}">
      <div class="ceo-kpi-label">${escape(kpiCard.label)}</div>
      ${kpiCard.entity_label ? `<div class="ceo-kpi-entity">${escape(kpiCard.entity_label)}</div>` : ''}
      <div class="ceo-kpi-delta"><span aria-hidden="true">${arrowGlyph}</span><span>${escape(formatted.deltaText)}</span></div>
      <div class="ceo-kpi-range">${escape(formatted.rangeText)}</div>
      ${formatted.unitText ? `<div class="ceo-kpi-unit">${escape(formatted.unitText)}</div>` : ''}
      ${periods ? `<div class="ceo-kpi-periods">${escape(periods)}</div>` : ''}
      ${kpiCard.evidence_id ? `<div class="ceo-kpi-trace">${traceButton(kpiCard.evidence_id)}</div>` : ''}
    </div>`;
  })() : '';

  let leftHtml = '';
  let bridgeHtml = '';

  if (isAbstain) {
    leftHtml = `<div class="ceo-hero-visual">
      <div class="ceo-needed-heading">Lazım olan məlumatlar</div>
      <ul class="ceo-needed-list">${neededData.map(item => `<li><span class="ceo-check-box" aria-hidden="true"></span><span>${escape(item)}</span></li>`).join('')}</ul>
    </div>`;
  } else if (segments.length > 0) {
    const betterWhen = kpiCard?.better_when ?? 'higher';
    const allUp = betterWhen === 'higher' && segments.every(s => normalizeDeltaPct(s) > 0);
    const heading = allUp ? 'Hər məhsul sürətlənib' : 'Seqmentlər üzrə dəyişiklik';
    const rows = segments.map(seg => {
      const pct = normalizeDeltaPct(seg);
      const dir: 'up' | 'down' | 'flat' = pct > 0.05 ? 'up' : pct < -0.05 ? 'down' : 'flat';
      const favourable = dir !== 'flat' && (betterWhen === 'higher' ? dir === 'up' : dir === 'down');
      const tone = dir === 'flat' ? 'ceo-slope--flat' : favourable ? 'ceo-slope--up' : 'ceo-slope--down';
      const deltaTone = dir === 'flat' ? 'ceo-seg-delta--flat' : favourable ? 'ceo-seg-delta--up' : 'ceo-seg-delta--down';
      return `<div class="ceo-seg-row">
        <span class="ceo-seg-name">${humanizeWithTag(seg.label, 'short')}</span>
        <span class="ceo-seg-vals">${number(seg.baseline, 1)} → ${number(seg.current, 1)}</span>
        ${slopeSvg(dir, tone)}
        <span class="ceo-seg-delta ${deltaTone}">${signed(pct, 1)}%</span>
      </div>`;
    }).join('');
    leftHtml = `<div class="ceo-hero-visual">
      <div class="ceo-hero-title">${heading}</div>
      <div class="ceo-segments">${rows}</div>
    </div>`;
    if (segmentBridge) {
      bridgeHtml = `<p class="ceo-hero-bridge">${escape(segmentBridge)}</p>`;
    }
  } else if (drivers.length > 0) {
    const maxAbs = Math.max(...drivers.map(d => Math.abs(d.contribution)), 1e-6);
    const rows = drivers.map(driver => {
      const pctWidth = Math.max(8, Math.min(100, Math.round((Math.abs(driver.contribution) / maxAbs) * 100)));
      const dir = driver.direction ?? 'neutral';
      const fillClass = dir === 'adverse' ? 'ceo-bar-fill--adverse' : dir === 'favourable' ? 'ceo-bar-fill--favourable' : '';
      const valClass = dir === 'adverse' ? 'ceo-driver-val--adverse' : dir === 'favourable' ? 'ceo-driver-val--favourable' : '';
      return `<div class="ceo-driver-row">
        <div class="ceo-driver-head">
          <span class="ceo-driver-label">${humanizeWithTag(driver.label, 'short')}</span>
          <span class="ceo-driver-val ${valClass}">${escape(formatDriverValue(driver))}</span>
        </div>
        <div class="ceo-bar-track" aria-hidden="true"><div class="ceo-bar-fill ${fillClass}" style="width:${pctWidth}%"></div></div>
      </div>`;
    }).join('');
    leftHtml = `<div class="ceo-hero-visual">
      <div class="ceo-hero-title">${escape(driversTitle)}</div>
      <div class="ceo-drivers">${rows}</div>
    </div>`;
  }

  if (!leftHtml && !kpiHtml) return '';
  const single = !leftHtml || !kpiHtml;
  return `<section class="ceo-hero${isAbstain ? ' ceo-hero--abstain' : ''}" aria-label="Əsas göstərici">
    <div class="ceo-hero-grid${single ? ' ceo-hero-grid--single' : ''}">
      ${leftHtml}
      ${kpiHtml}
      ${bridgeHtml}
    </div>
  </section>`;
}

function renderRuledOutBlock(items: CeoRuledOutItem[], expanded: boolean): string {
  if (!items.length) return '';
  const list = `<ul class="ceo-ruled-list">${items.map(item => `<li class="ceo-ruled-item">
    <div class="ceo-ruled-hyp">✕ ${escape(item.hypothesis)}</div>
    ${item.why ? `<div class="ceo-ruled-why">${escape(item.why)}</div>` : ''}
  </li>`).join('')}</ul>`;
  return `<details class="ceo-disclosure${expanded ? ' ceo-ruled-out-abstain' : ''}"${expanded ? ' open' : ''}>
    <summary>
      <span class="ceo-disclosure-title"><span class="ceo-disclosure-glyph" aria-hidden="true">▸</span>Nə yoxlanıldı və istisna edildi</span>
    </summary>
    <div class="ceo-disclosure-body">${list}</div>
  </details>`;
}

function renderDecisions(steps: CeoNextStep[], isAbstain: boolean): string {
  if (!steps.length) return '';
  const items = steps.slice(0, 3).map((step, index) => {
    const trimmed = fitBudget(step.action, 88);
    const owner = fitBudget(step.owner || 'Komanda', 20).short;
    const whyParts: string[] = [];
    if (trimmed.overflow && trimmed.overflow !== trimmed.short) whyParts.push(trimmed.overflow);
    if (step.why && step.why.trim()) whyParts.push(step.why.trim());
    const claimId = step.claims?.[0];
    const hasDetails = whyParts.length > 0 || Boolean(claimId);

    if (hasDetails) {
      return `<li>
        <details class="ceo-decision-details">
          <summary class="ceo-decision-summary">
            <span class="ceo-decision-num">${index + 1}.</span>
            <span class="ceo-decision-text">${escape(trimmed.short)}</span>
            <span class="ceo-decision-meta">
              <span class="owner-chip">${escape(owner)}</span>
              <span class="ceo-chevron" aria-hidden="true">▸</span>
            </span>
          </summary>
          <div class="ceo-decision-why">
            ${whyParts.map(p => `<p>${escape(p)}</p>`).join('')}
            ${claimId ? `<div>${traceButton(claimId)}</div>` : ''}
          </div>
        </details>
      </li>`;
    }

    return `<li>
      <div class="ceo-decision-row">
        <span class="ceo-decision-num">${index + 1}.</span>
        <span class="ceo-decision-text">${escape(trimmed.short)}</span>
        <span class="ceo-decision-meta">
          <span class="owner-chip">${escape(owner)}</span>
        </span>
      </div>
    </li>`;
  }).join('');

  return `<section class="ceo-decisions-section" aria-label="Qərarlar">
    <h2 class="ceo-section-label">${isAbstain ? 'Növbəti məlumat addımları' : 'Qərarlar'}</h2>
    <ol class="ceo-decisions">${items}</ol>
  </section>`;
}

export function ceoReportSheet(incident: BriefingIncident, audit: AuditResult, weight: number): string {
  const report = audit.report as unknown as ExtendedReport;
  const demoCopy = incident.key ? demoIncidentsById.get(incident.key) : undefined;
  const level = resolveVerdictLevel(report);
  const isAbstain = level === 'müəyyən edilmədi';
  const stamp = stampMeta(level);

  let usedDemoFallback = false;

  // Headline (hard budget <= 80 chars, overflow moves to disclosure)
  const overflowNotes: string[] = [];
  let headlineText = cleanText(report.headline);
  if (!headlineText) {
    const rawWhat = cleanText(report.what_happened.text);
    const whatBudget = fitBudget(rawWhat, 80);
    if (isAbstain) {
      const abstainFallback = incident.key === 'packing'
        ? 'Qablaşdırma sürəti azalıb, lakin səbəb müəyyən edilmədi.'
        : fitBudget(incident.title || rawWhat || 'Səbəb müəyyən edilmədi.', 80).short;
      headlineText = abstainFallback;
      if (rawWhat) overflowNotes.push(rawWhat);
    } else if (demoCopy?.result.headline && (report.replay || !rawWhat || rawWhat.length > 90)) {
      headlineText = fitBudget(demoCopy.result.headline, 80).short;
      usedDemoFallback = true;
      if (rawWhat && rawWhat !== demoCopy.result.headline) overflowNotes.push(rawWhat);
    } else if (whatBudget.short) {
      headlineText = whatBudget.short;
      if (whatBudget.overflow) overflowNotes.push(whatBudget.overflow);
    } else {
      headlineText = fitBudget(incident.title, 80).short;
    }
  } else {
    const fitted = fitBudget(headlineText, 80);
    headlineText = fitted.short;
    if (fitted.overflow) overflowNotes.push(fitted.overflow);
  }

  // KPI card + Hero visual
  const kpiRes = resolveKpiCard(incident, audit, report);
  if (kpiRes.usedMock) usedDemoFallback = true;
  const segRes = isAbstain ? { segments: [], bridge: undefined, usedMock: false } : resolveSegments(incident, audit, report);
  if (segRes.usedMock) usedDemoFallback = true;
  const drvRes = !isAbstain && !segRes.segments.length
    ? resolveDrivers(incident, audit, report, kpiRes.card)
    : { title: '', drivers: [], usedMock: false };
  if (drvRes.usedMock) usedDemoFallback = true;

  // Decisions
  const rawSteps: CeoNextStep[] = report.next_steps.length
    ? report.next_steps.slice(0, 3)
    : (demoCopy?.result.nextSteps ?? []).slice(0, 3).map(s => ({ action: s.action, owner: s.owner }));
  if (!report.next_steps.length && demoCopy?.result.nextSteps.length) usedDemoFallback = true;

  const neededData = isAbstain ? resolveNeededData(incident, report, rawSteps) : [];
  const ruledOut = resolveRuledOut(incident, report, isAbstain);

  // Business meaning ("Niyə belə düşünürük")
  const businessText = cleanText(report.business)
    || cleanText(report.possible_cause.text)
    || (demoCopy?.result.business ? (usedDemoFallback = true, demoCopy.result.business) : '');
  const badgePlain = cleanText(report.verdict_badge?.plain);
  const impact = report.impact ?? null;

  // Visible one-line plain explanation under the headline (deterministic for the mix paradox)
  const segs = report.segments ?? [];
  const mixParadox = !isAbstain && segs.length > 1 && report.segments_total
    && segs.every(s => s.delta_pct > 0) && report.segments_total.delta_pct < 0;
  const plainLine = mixParadox
    ? 'Saatlıq istehsal düşüb, çünki sex daha mürəkkəb, uzun emal tələb edən məhsula keçib; hər məhsulun öz emal sürəti isə artıb.'
    : fitBudget(businessText, 200).short;

  // Unknowns ("Nə bilinmir")
  const unknowns = normalizeUnknowns(Array.isArray(report.unknowns_list) && report.unknowns_list.length ? report.unknowns_list : report.unknowns, demoCopy?.result.unknowns);

  const isDemo = Boolean(report.replay || report.synthetic || usedDemoFallback);
  const docCode = (incident.key && DOC_CODES[incident.key]) || '';
  const areaLabel = humanize(incident.target.entity, 'short') !== incident.target.entity
    ? incident.where || humanize(incident.target.entity, 'label')
    : incident.where;

  const verifiedCount = Object.keys(report.numbers).length;
  const verifiedList = Object.entries(report.numbers)
    .filter(([, item]) => report.what_happened.claims.includes(item.evidence_id))
    .slice(0, 4);

  // Build "Niyə belə düşünürük" disclosure content
  const whyBlocks: string[] = [];
  if (badgePlain && badgePlain !== businessText) {
    whyBlocks.push(`<p><strong>${escape(badgePlain)}</strong></p>`);
  }
  if (businessText) {
    whyBlocks.push(`<p>${escape(businessText)}</p>`);
  }
  if (impact?.text) {
    const impactVal = impact.value != null ? ` <span class="mono">${escape(number(impact.value, 1))}${impact.unit ? ' ' + escape(impact.unit) : ''}</span>` : '';
    whyBlocks.push(`<div class="ceo-impact">${escape(impact.text)}${impactVal} ${traceButton(impact.evidence_id)}</div>`);
  }
  for (const note of overflowNotes) {
    if (note && note !== businessText && note !== badgePlain) {
      whyBlocks.push(`<p>${escape(note)}</p>`);
    }
  }
  if (report.possible_cause.claims.length) {
    whyBlocks.push(`<div>${traceButton(report.possible_cause.claims[0])}</div>`);
  }
  if (verifiedList.length) {
    whyBlocks.push(`<p class="ceo-caveat-line">${verifiedList.map(([name, item]) =>
      `${escape(name.replaceAll('_', ' '))}: <span class="mono">${escape(formatReportNumber(item))}</span>`).join(' · ')}</p>`);
  }
  whyBlocks.push(`<p class="ceo-caveat-line">${az.caveat}</p>`);

  const heroHtml = renderHeroVisual(
    isAbstain,
    kpiRes.card,
    segRes.segments,
    segRes.bridge,
    drvRes.title,
    drvRes.drivers,
    neededData,
  );

  const unknownsHtml = unknowns.length ? `<details class="ceo-disclosure">
    <summary>
      <span class="ceo-disclosure-title"><span class="ceo-disclosure-glyph" aria-hidden="true">▸</span>${uiCopy.unknowns}</span>
    </summary>
    <div class="ceo-disclosure-body">
      ${unknowns.length > 1
        ? `<ul class="ceo-unknowns-list">${unknowns.map(u => `<li>${escape(u)}</li>`).join('')}</ul>`
        : `<p>${escape(unknowns[0])}</p>`}
    </div>
  </details>` : '';

  const scenarioHtml = !isAbstain && audit.mix ? `<details class="ceo-disclosure ceo-disclosure--scenario" data-pdf-exclude>
    <summary>
      <span class="ceo-disclosure-title"><span class="ceo-disclosure-glyph" aria-hidden="true">▸</span>Ssenari (Nə olardı?)</span>
    </summary>
    <div class="ceo-disclosure-body">
      ${mixControl('verdict', audit.mix, weight)}
    </div>
  </details>` : '';

  return `<article class="ceo-sheet" data-incident-title="${escape(incident.title)}" data-demo="${isDemo ? 'true' : 'false'}">
    <header class="ceo-sheet-head">
      <div class="ceo-sheet-meta">
        <span class="ceo-sheet-area">${escape(areaLabel)}</span>
        ${entityTag(incident.target.entity)}
        ${docCode ? `<span class="ceo-sheet-docid">${escape(docCode)}</span>` : ''}
        ${isDemo ? '<span class="ceo-demo-badge" data-demo-label>DEMO · SİNTETİK</span>' : ''}
      </div>
      <span class="status-stamp ${stamp.cssClass}" role="status"><span aria-hidden="true">${stamp.glyph}</span>${stamp.text}</span>
    </header>

    <h1 id="verdict-title" class="ceo-headline" tabindex="-1">${escape(headlineText)}</h1>
    ${plainLine ? `<p class="ceo-plain-line" style="margin:6px 0 14px;font-size:1.02rem;line-height:1.45;color:var(--ink-secondary)">${escape(plainLine)}</p>` : ''}

    ${heroHtml}

    ${isAbstain ? renderRuledOutBlock(ruledOut, true) : ''}

    ${renderDecisions(rawSteps, isAbstain)}

    <div class="ceo-exports" data-pdf-exclude>
      <button type="button" class="primary-button ceo-btn-pdf" data-action="pdf">
        ${downloadArrowSvg()}<span>PDF yüklə</span>
      </button>
      <button type="button" class="overview-button ceo-btn-html" data-action="export">
        <span>HTML · texniki komanda</span>
      </button>
    </div>
    <p class="export-status" role="status" data-pdf-exclude></p>

    <div class="ceo-disclosures">
      <details class="ceo-disclosure">
        <summary>
          <span class="ceo-disclosure-title"><span class="ceo-disclosure-glyph" aria-hidden="true">▸</span>Niyə belə düşünürük</span>
        </summary>
        <div class="ceo-disclosure-body">
          ${whyBlocks.join('')}
        </div>
      </details>

      ${!isAbstain ? renderRuledOutBlock(ruledOut, false) : ''}

      ${unknownsHtml}

      ${scenarioHtml}

      <button type="button" class="ceo-disclosure-btn" data-action="evidence" aria-expanded="false" data-pdf-exclude>
        <span class="ceo-disclosure-title">Elmi sübutlar${verifiedCount ? ` (${verifiedCount})` : ''}</span>
        <span class="mono" aria-hidden="true">↗</span>
      </button>
    </div>

    <footer class="ceo-print-footer">
      <span>Atribusiya səbəbiyyət deyil · ${az.plantName}</span>
      ${isDemo ? '<span>Demo · sintetik məlumat</span>' : ''}
    </footer>

    <nav class="ceo-mobile-bar" aria-label="Əsas əməliyyatlar" data-pdf-exclude>
      <button type="button" class="overview-button" data-action="reset">${symbol('back')}<span>Geri</span></button>
      <button type="button" class="primary-button" data-action="pdf">${downloadArrowSvg()}<span>PDF yüklə</span></button>
      <button type="button" class="overview-button" data-action="export"><span>HTML</span></button>
    </nav>
  </article>`;
}
