import type { AgentEvent, EntityRef } from '../agent/events';
import { resetEventAdapterState } from './display';

export type AuditMode = 'live' | 'replay';
export type IncidentKey = 'mix' | 'cooling' | 'leak' | 'packing';
export type AuditSelection = { incident_key: IncidentKey } | { candidate_id: string };
export type Data = Record<string, unknown>;

export interface Evidence<Result extends Data = Data> {
  evidence_id: string;
  tool: string;
  args: Data;
  source: { files: string[]; rows: number; filters: Data };
  result: Result;
  entities: EntityRef[];
}

export interface Candidate {
  candidate_id: string;
  incident_key: IncidentKey | null;
  entity: EntityRef;
  kpi: string;
  baseline: number;
  current: number;
  delta: number;
  threshold: number;
  severity: number | null;
  evidence_id: string;
}

interface OverviewMetric {
  baseline: { value: number | null };
  current: { value: number | null };
  delta: number | null;
}

export interface OverviewResponse {
  overview: Evidence<{
    entities: { entity: EntityRef; kpis: Record<string, OverviewMetric> }[];
    windows: { baseline: [string, string]; current: [string, string] };
    synthetic: boolean;
  }>;
  scan: Evidence<{ candidates: Candidate[] }>;
  cards: Candidate[];
}

type Hypothesis = Omit<Extract<AgentEvent, { kind: 'hypothesis' }>, 't' | 'kind'>;
type ChartType = 'kitagawa_waterfall' | 'lmdi_bridge' | 'daily_series' | 'crosstab_heatmap' | 'bar';
type Claim = { text: string; claims: string[] };

export interface CeoVerdictBadge {
  level: 'təsdiqləndi' | 'qismən' | 'müəyyən edilmədi' | (string & {});
  plain: string;
}

export interface CeoKpiCard {
  label: string;
  entity_label: string;
  baseline: number;
  current: number;
  delta: number;
  unit: string;
  evidence_id: string;
  better_when: 'higher' | 'lower';
  period_labels: { baseline: string; current: string };
}

export interface CeoSegment {
  label: string;
  baseline: number;
  current: number;
  delta_pct: number;
  evidence_id: string;
}

export interface CeoDriver {
  label: string;
  contribution: number;
  unit: string;
  direction: 'adverse' | 'favourable';
  evidence_id: string;
}

export interface CeoRuledOut {
  hypothesis: string;
  why: string;
}

export interface CeoImpact {
  text: string;
  value: number;
  unit: string;
  evidence_id: string;
}

export interface CeoReportFields {
  headline?: string;
  verdict_badge?: CeoVerdictBadge;
  kpi_card?: CeoKpiCard;
  segments?: CeoSegment[];
  segments_total?: CeoSegment;
  drivers?: CeoDriver[];
  ruled_out?: CeoRuledOut[];
  impact?: CeoImpact | null;
  business?: string | null;
  needed_data?: string[];
  method?: { tool: string; plain: string }[];
}

export interface AuditReport extends CeoReportFields {
  what_happened: Claim;
  possible_cause: Claim & { confidence: 'supported' | 'partial' | 'insufficient' };
  next_steps: { action: string; owner: string; why: string; claims: string[] }[];
  /** Legacy string or v3 string[] list (passed through untouched by localizedReport). */
  unknowns: string;
  hypotheses: Hypothesis[];
  charts: { type: ChartType; evidence_id: string }[];
  numbers: Record<string, { value: number; unit: string; evidence_id: string; pointer: string }>;
  verification: { claims_checked: number; digits_checked: number; failed: { field: string; reason: string }[] };
  model: string;
  cost_usd: number;
  tool_calls: number;
  replay: boolean;
}

export type CeoAuditReport = Omit<AuditReport, 'unknowns'> & {
  unknowns?: string | string[];
};

export interface RunMetadata {
  replay?: boolean;
  replay_timestamp?: string;
  replay_ts?: string;
  recorded_at?: string;
  source_timestamp?: string;
  timestamp?: string;
  started_at?: string;
  created_at?: string;
  ts?: string;
}

type WireLocaleFields = {
  text_az?: string;
  label_az?: string;
  reason_az?: string;
  debug?: boolean;
};

type WireAgentEvent<Event> = Event extends AgentEvent
  ? Omit<Event, 't'> & RunMetadata & WireLocaleFields & Data & { t?: number }
  : never;
export type WireEvent =
  | WireAgentEvent<AgentEvent>
  | (RunMetadata & { t?: number; kind: 'report'; report: AuditReport })
  | (RunMetadata & { t?: number; kind: 'error'; message?: string; error?: string; code?: string });

export interface AuditStart extends RunMetadata { audit_id: string }
export interface AuditStatus extends AuditStart {
  status: string;
  report?: AuditReport | null;
  error?: string | null | { message?: string; code?: string };
}

export interface AuditRun {
  id: string;
  mode: AuditMode;
  timestamp?: string;
  offline?: boolean;
}

export interface RecordedRun {
  run: AuditRun;
  events: WireEvent[];
  report: AuditReport;
}

export interface SeriesQuery {
  entity_type: 'plant' | 'line' | 'machine';
  entity_id: string;
  kpi: string;
  reason_code?: string;
}

export type WhatIfQuery =
  | { scenario: 'restore_mix'; line_id: string; weight: number }
  | { scenario: 'restore_availability'; machine_id: string }
  | { scenario: 'remove_lot'; machine_id: string; lot: string };

export class ApiError extends Error {
  constructor(message: string, readonly status = 0, readonly code?: string) {
    super(message);
    this.name = 'ApiError';
  }
}

async function responseFor(path: string, init?: RequestInit) {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, init);
  } catch (error) {
    if (init?.signal?.aborted) throw error;
    throw new ApiError('Backend ilə bağlantı qurulmadı.');
  }
  if (response.ok) return response;
  const payload = await response.json().catch(() => null);
  const detail = payload?.detail ?? payload?.error ?? payload;
  const message = typeof detail === 'string' ? detail : detail?.message;
  throw new ApiError(message ?? `Server sorğunu tamamlamadı (HTTP ${response.status}).`, response.status, detail?.code);
}

async function json<T>(path: string, signal?: AbortSignal, init?: RequestInit): Promise<T> {
  const controller = new AbortController();
  const abort = () => controller.abort(signal?.reason);
  if (signal?.aborted) abort();
  else signal?.addEventListener('abort', abort, { once: true });
  const timeout = setTimeout(() => controller.abort(), 10_000);
  try {
    const response = await responseFor(path, { ...init, signal: controller.signal });
    return await response.json() as T;
  } catch (error) {
    if (controller.signal.aborted && !signal?.aborted) throw new ApiError('Server vaxtında cavab vermədi.');
    throw error;
  } finally {
    clearTimeout(timeout);
    signal?.removeEventListener('abort', abort);
  }
}

function query(params: object) {
  return new URLSearchParams(Object.entries(params)
    .filter(([, value]) => value != null)
    .map(([key, value]) => [key, String(value)])).toString();
}

export const api = {
  overview: (signal?: AbortSignal) => json<OverviewResponse>('/overview', signal),
  startAudit: (selection: AuditSelection, mode: AuditMode, signal?: AbortSignal) =>
    json<AuditStart>('/audits', signal, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ...selection, mode }),
    }),
  audit: (id: string, signal?: AbortSignal) => json<AuditStatus>(`/audits/${encodeURIComponent(id)}`, signal),
  evidence: (id: string, signal?: AbortSignal) => json<Evidence>(`/evidence/${encodeURIComponent(id)}`, signal),
  whatif: (scenario: WhatIfQuery, signal?: AbortSignal) => json<Evidence>(`/whatif?${query(scenario)}`, signal),
  series: (params: SeriesQuery, signal?: AbortSignal) => json<Evidence>(`/series?${query(params)}`, signal),
  events: auditEvents,
};

async function* auditEvents(id: string, signal: AbortSignal): AsyncGenerator<WireEvent> {
  resetEventAdapterState();
  const response = await responseFor(`/audits/${encodeURIComponent(id)}/events`, {
    signal, headers: { Accept: 'text/event-stream' }, cache: 'no-store',
  });
  if (!response.body || !response.headers.get('content-type')?.includes('text/event-stream')) {
    throw new ApiError('Audit axını açılmadı.');
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let eventName = '';
  let data: string[] = [];
  const lineEvent = (line: string): WireEvent | undefined => {
    if (line === '') {
      const serialized = data.join('\n');
      const kind = eventName;
      eventName = '';
      data = [];
      if (!serialized || serialized === '[DONE]') return;
      const payload = JSON.parse(serialized);
      if (payload && typeof payload === 'object') return { ...(kind ? { kind } : {}), ...payload } as WireEvent;
      return;
    }
    const separator = line.indexOf(':');
    const field = separator < 0 ? line : line.slice(0, separator);
    const value = separator < 0 ? '' : line.slice(separator + 1).replace(/^ /u, '');
    if (field === 'event') eventName = value;
    if (field === 'data') data.push(value);
  };

  try {
    while (!signal.aborted) {
      const next = await reader.read();
      buffer += next.done ? decoder.decode() + '\n\n' : decoder.decode(next.value, { stream: true });
      let separator = buffer.indexOf('\n');
      while (separator !== -1) {
        const event = lineEvent(buffer.slice(0, separator).replace(/\r$/u, ''));
        buffer = buffer.slice(separator + 1);
        if (event) yield event;
        separator = buffer.indexOf('\n');
      }
      if (next.done) break;
    }
  } finally {
    await reader.cancel().catch(() => undefined);
    reader.releaseLock();
  }
}
