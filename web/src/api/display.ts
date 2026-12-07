import { glossary, humanLabel } from '../content/glossary';

export const NEUTRAL_RETRY_TEXT = 'Auditor bir addımı yenidən yoxladı';

export const observationStepLabels: Readonly<Record<string, string>> = {
  scan_anomalies: 'Zavod skan edildi',
  plant_overview: 'Zavod icmalı alındı',
  compare_kpi: 'KPI müqayisə edildi',
  kitagawa_decompose: 'Mix/sürət dekompozisiyası aparıldı',
  lmdi_oee: 'OEE faktorlara ayrıldı',
  downtime_breakdown: 'Dayanma səbəbləri analiz edildi',
  daily_series: 'Gündəlik trend yoxlanıldı',
  scrap_crosstab: 'Brak lot/növbə/operator üzrə bölündü',
  material_trace: 'Material lotu izlənildi',
  logs_search: 'Jurnal qeydləri axtarıldı',
  correlate_check: 'Əlaqəli siqnallar yoxlanıldı',
  whatif: 'Ssenari hesablandı',
};

const fallbackKpiLabels: Readonly<Record<string, { label: string; short: string }>> = {
  good_per_planned_hour: { label: 'Planlı saata düşən yararlı məhsul', short: 'Planlı saatda məhsul' },
  downtime_minutes: { label: 'Dayanma dəqiqələri', short: 'Dayanma (dəq)' },
  downtime_minutes_per_planned_hour: { label: 'Planlı saata düşən dayanma dəqiqələri', short: 'Dayanma / planlı saat' },
  downtime_incidents: { label: 'Dayanmaların sayı', short: 'Dayanma sayı' },
  quality: { label: 'Yararlı məhsul payı', short: 'Keyfiyyət' },
  q_std: { label: 'Yararlı məhsul payı', short: 'Keyfiyyət' },
  quality_std: { label: 'Normativ vaxta görə yararlı məhsul payı', short: 'Standart keyfiyyət' },
  oee: { label: 'Avadanlığın ümumi səmərəliliyi', short: 'Ümumi səmərəlilik' },
  short_stops_per_run_hour: { label: 'İş saatına düşən qısa dayanmalar', short: 'Qısa dayanmalar' },
};

export interface DebugLogEntry {
  t: number;
  text: string;
  tool?: string;
  debug?: boolean;
}

const MAX_DEBUG_LOG = 200;
const debugLog: DebugLogEntry[] = [];

export function getDebugLog(): DebugLogEntry[] {
  return [...debugLog];
}

export function clearDebugLog(): void {
  debugLog.length = 0;
}

export function recordDebugEntry(entry: DebugLogEntry): void {
  debugLog.push(entry);
  if (debugLog.length > MAX_DEBUG_LOG) debugLog.splice(0, debugLog.length - MAX_DEBUG_LOG);
  console.debug('[FactoryPulse debug]', entry.text, {
    t: entry.t,
    ...(entry.tool ? { tool: entry.tool } : {}),
    ...(entry.debug ? { debug: true } : {}),
  });
}

let lastToolName: string | undefined;
let lastWasDebugError = false;

export function resetEventAdapterState(): void {
  lastToolName = undefined;
  lastWasDebugError = false;
}

export function setLastToolName(tool: string | undefined): void {
  lastToolName = tool;
  lastWasDebugError = false;
}

export function getLastToolName(): string | undefined {
  return lastToolName;
}

export function markDebugError(): boolean {
  const alreadyCollapsed = lastWasDebugError;
  lastWasDebugError = true;
  return !alreadyCollapsed;
}

export function clearDebugErrorFlag(): void {
  lastWasDebugError = false;
}

const AZERBAIJANI_LETTER = /[əƏıİöÖüÜşŞçÇğĞ]/u;
const ASCII_SENTENCE = /^[\x09\x0A\x0D\x20-\x7E\u00B1\u00B7\u2013\u2014\u2018\u2019\u201C\u201D\u2026\u2192\u2212]+$/u;

export function isEnglishAscii(text: string): boolean {
  const trimmed = text.trim();
  if (!trimmed || AZERBAIJANI_LETTER.test(trimmed)) return false;
  return /[A-Za-z]/.test(trimmed) && ASCII_SENTENCE.test(trimmed);
}

export function isToolErrorObservation(event: { text?: unknown; text_az?: unknown; debug?: unknown }): boolean {
  if (event.debug === true) return true;
  const text = typeof event.text === 'string' ? event.text.trimStart() : '';
  if (text.startsWith('Tool error:')) return true;
  const textAz = typeof event.text_az === 'string' ? event.text_az.trimStart() : '';
  return textAz.startsWith('Tool error:');
}

export function inferToolFromEvidenceId(evidenceId?: string): string | undefined {
  if (!evidenceId) return undefined;
  const match = /^E-([a-z0-9_]+)-/i.exec(evidenceId);
  return match?.[1];
}

export function entityLabel(id: string, form: 'label' | 'short' = 'label'): string {
  if (id === 'plant' || id === 'PLANT') return form === 'short' ? 'Zavod' : 'Zavod üzrə';
  const normalized = id === 'raw' ? 'raw-stock' : id;
  return humanLabel(normalized, form) || id;
}

export function kpiLabel(kpi: string, form: 'label' | 'short' = 'label'): string {
  const entry = glossary[kpi];
  if (entry) return entry[form];
  const fallback = fallbackKpiLabels[kpi];
  if (fallback) return fallback[form];
  return kpi;
}

export interface LabelWithTag {
  label: string;
  id: string;
  tag?: string;
  note?: string;
}

export function entityDisplay(id: string, form: 'label' | 'short' = 'label'): LabelWithTag {
  const label = entityLabel(id, form);
  const normalized = id === 'raw' ? 'raw-stock' : id;
  const isPlant = id === 'plant' || id === 'PLANT';
  return {
    label,
    id,
    tag: !isPlant && label !== id ? id : undefined,
    note: glossary[normalized]?.note,
  };
}

export function kpiDisplay(kpi: string, form: 'label' | 'short' = 'label'): LabelWithTag & { short: string } {
  const label = kpiLabel(kpi, form);
  const short = kpiLabel(kpi, 'short');
  return {
    label,
    short,
    id: kpi,
    tag: label !== kpi ? kpi : undefined,
    note: glossary[kpi]?.note,
  };
}

function escapeHtml(text: string): string {
  return text
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#39;');
}

export function entityBadgeHtml(id: string, form: 'label' | 'short' = 'label', showTag = true): string {
  const { label, tag } = entityDisplay(id, form);
  return `<span class="entity-name">${escapeHtml(label)}${showTag && tag ? ` <code class="entity-id">${escapeHtml(tag)}</code>` : ''}</span>`;
}

export function kpiBadgeHtml(kpi: string, form: 'label' | 'short' = 'label', showTag = false): string {
  const { label, tag } = kpiDisplay(kpi, form);
  return `<span class="entity-name">${escapeHtml(label)}${showTag && tag ? ` <code class="entity-id">${escapeHtml(tag)}</code>` : ''}</span>`;
}
