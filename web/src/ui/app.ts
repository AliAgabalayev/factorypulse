import { AuditEvents, type AgentEvent, type EntityRef } from '../agent/events';
import { AuditPlayer } from '../agent/player';
import { auditCache } from '../api/cache';
import { api, ApiError, type AuditMode, type AuditRun, type Evidence, type IncidentKey, type RecordedRun } from '../api/client';
import {
  chartData, comparisonData, localizedReport, modeLabel, numeric, overviewData, projectionData, reportEvidenceIds,
  type AuditResult, type BriefingData, type BriefingIncident, type IncidentId, type MixProjection,
} from '../api/adapters';
import { uiCopy } from '../content/incidents';
import { az } from '../i18n/az';
import { loadPlant } from '../plant/data';
import { icon, shareComparison, symbol, updateMix } from './charts';
import { escape } from './html';
import { entityName, entityTag, namedEntity } from './names';
import { resultSheet } from './result';
import { downloadReport } from './report';
import { briefingSheet, highlightBriefingMap, mountBriefingMap } from './briefing';
import { evidenceSheet } from './evidence';
import { mountCompactStage } from './mobile'; // [frontend-mobile]

type PhaseEvent = Extract<AgentEvent, { kind: 'phase' }>;
type Finding = Extract<AgentEvent, { kind: 'finding' }>;
type Hypothesis = Extract<AgentEvent, { kind: 'hypothesis' }>;
type Focus = Extract<AgentEvent, { kind: 'focus' }>;
type View = { screen: 'briefing' } | { screen: 'investigating' | 'result'; id: IncidentId };
type Tool = Extract<AgentEvent, { kind: 'tool_call' }>;
type Observation = Extract<AgentEvent, { kind: 'observation' }> & { rows?: number };
type LogEntry = { tool?: Tool; observation?: Observation };
type Completed = {
  run: AuditRun;
  data: AuditResult;
  focus?: Focus;
  finding?: Finding;
  phase: PhaseEvent;
  log: LogEntry[];
  weight: number;
  projection?: MixProjection;
};

// Keep the existing entry-point signature while the app connects its scene to the live event bus.
interface Controls {
  play: (id: IncidentKey) => void;
  pause: () => void;
  resume: () => void;
  finish: () => void;
  reset: () => void;
  overview: () => void;
  restore: (events: readonly AgentEvent[]) => void;
}

const offlineNotice = 'OFFLAYN · Backend ilə bağlantı qurulmadı.';
const idlePhase: PhaseEvent = { t: 0, kind: 'phase', phase: 'idle', label: az.phase.idle };

const assets = import.meta.env.BASE_URL;
const phases = ['scan', 'investigate', 'decompose', 'verdict'];
const statusIcon: Record<Hypothesis['status'], string> = { open: 'open', ruled_out: 'ruled_out', supported: 'supported', abstain: 'abstain' };

function clock(seconds: number) {
  return `${String(Math.floor(seconds / 60)).padStart(2, '0')}:${String(Math.floor(seconds % 60)).padStart(2, '0')}`;
}

const sourceLabels: Record<string, string> = {
  'production_runs.csv': 'istehsal qeydləri',
  'downtime_events.csv': 'dayanma qeydləri',
  'quality_rejects.csv': 'keyfiyyət yoxlamaları',
  'production_orders.csv': 'sifariş qeydləri',
  'maintenance_work_orders.csv': 'təmir iş əmrləri',
  'material_receipts.csv': 'material qəbulu qeydləri',
};

function evidenceLink(id: string) {
  return `<button class="trace-link" type="button" data-action="trace" data-id="${escape(id)}" title="${az.evidenceMore}">${az.evidenceMore}</button>`;
}

function toolIcon(tool: Tool) {
  if (tool.args.method) return 'decompose';
  if (tool.args.groupBy) return 'drilldown';
  if (tool.tool === az.log.compare || tool.tool === az.log.availability) return 'compare_periods';
  return tool.source ? 'query_table' : 'verify';
}

export class AuditApp {
  readonly sceneHost: HTMLElement;
  private root: HTMLElement;
  private rail: HTMLElement;
  private drawer: HTMLElement;
  private phase: PhaseEvent['phase'] = 'idle';
  private phaseEvent = idlePhase;
  private lastFinding?: Finding;
  private hypotheses = new Map<string, Hypothesis>();
  private log: LogEntry[] = [];
  private focusText = az.plantView;
  private currentFocus: EntityRef[] = [];
  private stage: HTMLElement;
  private briefing: HTMLElement;
  private view: View = { screen: 'briefing' };
  private completed = new Map<IncidentId, Completed>();
  private lastFocus?: Focus;
  private paused = false;
  private drawerReturn?: HTMLElement;
  private drawerRequest?: AbortController;
  private data?: BriefingData;
  private offline = false;
  private overviewLoading = false;
  private overviewRetry?: number;
  private selectedMode: AuditMode = 'live';
  private run?: AuditRun;
  private player: AuditPlayer;
  private sceneLoad?: Promise<void>;
  private mixRequest?: AbortController;
  private mixTimer?: number;
  private mixPending = false;
  private mixError?: string;

  constructor(element: HTMLElement, private readonly events: AuditEvents, _legacyControls?: Controls) {
    this.player = new AuditPlayer(events);
    element.innerHTML = `
      <header class="masthead">
        <div class="mast-brand">
          <button class="brand" data-action="reset" aria-label="${az.appName}">
            <img src="${assets}brand/wordmark.svg" alt="" width="160" height="27">
            <strong>${az.appName}</strong>
          </button>
          <span class="plant-name">${az.plantName}</span>
          <button class="mobile-back text-button" data-action="reset">${symbol('back')}${uiCopy.back}</button>
        </div>
        <div class="mast-status">
          <span class="demo-tag" data-audit-mode></span>
          <span class="stream-status" id="stream-status" role="status"></span>
        </div>
      </header>
      <div class="workspace" data-phase="idle">
        <section class="briefing"></section>
        <section class="plant-stage" hidden aria-label="${az.plantPlan}">
          <div class="stage-canvas" id="plant-scene"><p class="scene-loading">${az.sceneLoading}</p></div>
          <div class="stage-inset" aria-hidden="true"></div>
          <button class="stage-back overview-button" data-action="reset">${symbol('back')}${uiCopy.back}</button>
          <div class="scene-mix" hidden>
            <div class="scene-mix-heading">${az.skuShares}</div>
            <div class="scene-share-comparison"></div>
          </div>
          <footer class="stage-footer">
            <div class="focus-caption">
              <span class="floor-icon">${icon('plant')}</span>
              <div><p class="eyebrow" id="scene-label">${az.plantPlan}</p><p id="scene-caption" aria-live="polite">${az.materialFlow}</p></div>
            </div>
            <button class="overview-button" data-action="overview">${symbol('expand')}${az.fullPlant}</button>
          </footer>
        </section>
        <aside class="dossier" hidden></aside>
        <section class="evidence-drawer" role="dialog" aria-modal="false" aria-labelledby="evidence-title" hidden></section>
      </div>`;
    this.root = element.querySelector<HTMLElement>('.workspace')!;
    this.briefing = element.querySelector<HTMLElement>('.briefing')!;
    this.stage = element.querySelector<HTMLElement>('.plant-stage')!;
    this.rail = element.querySelector<HTMLElement>('.dossier')!;
    this.drawer = element.querySelector<HTMLElement>('.evidence-drawer')!;
    this.sceneHost = element.querySelector<HTMLElement>('#plant-scene')!;
    const brandImage = element.querySelector<HTMLImageElement>('.brand img')!;
    brandImage.addEventListener('load', () => brandImage.parentElement?.classList.add('has-logo'));
    if (brandImage.complete && brandImage.naturalWidth) brandImage.parentElement?.classList.add('has-logo');
    element.addEventListener('error', event => {
      if (event.target instanceof HTMLImageElement) event.target.hidden = true;
    }, true);
    element.addEventListener('click', this.click);
    element.addEventListener('input', this.input);
    element.addEventListener('keydown', event => {
      if (event.key === 'Escape' && !this.drawer.hidden) this.closeDrawer();
    });
    events.subscribe(this.onEvent);
    this.renderPhase(idlePhase);
    this.renderMode();
    void this.loadOverview();
  }

  private onEvent = (event: AgentEvent) => {
    if (this.view.screen === 'briefing' && event.kind !== 'phase') return;
    if (this.view.screen === 'result' && event.kind !== 'phase' && event.kind !== 'focus') return;
    switch (event.kind) {
      case 'phase':
        this.renderPhase(event);
        break;
      case 'focus':
        this.focusText = event.reason;
        this.currentFocus = event.entities;
        if (this.view.screen === 'investigating' && event.camera !== 'plant') this.lastFocus = event;
        this.renderFocus();
        break;
      case 'hypothesis':
        this.hypotheses.set(event.id, event);
        this.renderHypotheses();
        break;
      case 'tool_call':
        this.log.push({ tool: event });
        this.renderLog();
        break;
      case 'observation': {
        const recent = this.log.at(-1);
        if (recent && !recent.observation) {
          recent.observation = event;
          const rows = (event as Observation).rows;
          if (rows != null && recent.tool && recent.tool.rows == null) recent.tool.rows = rows;
        } else this.log.push({ observation: event });
        this.renderLog();
        break;
      }
      case 'finding':
        if (this.lastFinding?.severity !== 'abstain' || event.severity === 'abstain') this.lastFinding = event;
        break;
    }
  };

  private renderPhase(event: PhaseEvent) {
    const previous = this.phase;
    this.phase = event.phase;
    this.phaseEvent = event;
    this.root.dataset.phase = event.phase;
    const streamStatus = this.root.closest('#app')!.querySelector<HTMLElement>('#stream-status')!;
    streamStatus.textContent = event.label;
    streamStatus.hidden = event.phase === 'idle';
    if (event.phase === 'idle') {
      this.closeDrawer(false);
      this.view = { screen: 'briefing' };
      this.root.dataset.screen = this.view.screen;
      this.rail.hidden = true;
      this.stage.hidden = true;
      this.briefing.hidden = false;
      this.renderBriefing();
      return;
    }
    if (this.view.screen !== 'investigating') return;
    if ((previous === 'idle' || previous === 'verdict') && event.phase !== 'verdict') this.renderInvestigation();
    this.updateSteps();
    this.renderFocus();
  }

  private renderFocus() {
    const title = this.root.querySelector<HTMLElement>('#scene-label')!;
    const caption = this.root.querySelector<HTMLElement>('#scene-caption')!;
    const mix = this.root.querySelector<HTMLElement>('.scene-mix')!;
    const entityIds = this.currentFocus.filter(ref => ref.type !== 'plant' && ref.type !== 'sku').map(ref => ref.id);
    title.innerHTML = entityIds.length && this.phase !== 'idle'
      ? entityIds.map(id => namedEntity(id)).join(' · ') : az.plantPlan;
    caption.textContent = this.phase === 'idle' ? az.materialFlow : this.focusText;
    const selectedMix = this.activeResult()?.data.mix;
    mix.hidden = !selectedMix || !entityIds.includes(selectedMix.line);
  }

  private async loadOverview(retryNow = false) {
    if (this.overviewLoading) return;
    this.overviewLoading = true;
    window.clearTimeout(this.overviewRetry);
    if (this.view.screen === 'briefing' && (retryNow || !this.data)) this.renderBriefing();
    try {
      const response = await api.overview();
      this.data = overviewData(response);
      auditCache.saveOverview(response);
      this.offline = false;
    } catch {
      const saved = auditCache.overview();
      if (!this.data && saved) this.data = overviewData(saved);
      this.offline = true;
      this.overviewRetry = window.setTimeout(() => void this.loadOverview(), 5_000);
    } finally {
      this.overviewLoading = false;
      this.renderMode();
      if (this.view.screen === 'briefing') this.renderBriefing();
    }
  }

  private renderMode() {
    const badge = this.root.closest('#app')!.querySelector<HTMLElement>('[data-audit-mode]')!;
    badge.textContent = this.run ? modeLabel(this.run.mode, this.run.timestamp)
      : this.offline ? 'OFFLAYN' : this.data ? 'SİNTETİK MƏLUMAT' : 'Backend yoxlanılır…';
    badge.dataset.mode = this.run?.mode ?? (this.offline ? 'offline' : this.data ? 'replay' : 'loading');
    badge.title = this.offline || this.run?.offline ? offlineNotice : '';
    badge.style.textTransform = 'none';
  }

  private renderBriefing() {
    const focusedId = this.briefing.contains(document.activeElement)
      ? (document.activeElement as HTMLElement)?.dataset.id : undefined;
    const notice = this.offline ? offlineNotice : !this.data ? 'Zavodun göstəriciləri yüklənir…' : undefined;
    const incidents = this.data?.incidents ?? [];
    this.briefing.innerHTML = briefingSheet(this.data, id => this.completed.has(id),
      id => !this.offline || this.completed.has(id) || !!auditCache.run(id), notice, this.offline);
    if (focusedId) this.briefing.querySelector<HTMLElement>(`[data-id="${CSS.escape(focusedId)}"]`)?.focus({ preventScroll: true });
    void mountBriefingMap(this.briefing, incidents, id => this.openCase(id));
    for (const card of this.briefing.querySelectorAll<HTMLElement>('.incident-card')) {
      const id = card.dataset.incident;
      const highlight = () => highlightBriefingMap(this.briefing, incidents.find(incident => incident.id === id));
      const clear = () => {
        const activeId = this.briefing.querySelector<HTMLElement>('.incident-card:hover, .incident-card:focus-within')?.dataset.incident;
        highlightBriefingMap(this.briefing, incidents.find(incident => incident.id === activeId));
      };
      card.addEventListener('pointerenter', highlight);
      card.addEventListener('pointerleave', clear);
      card.addEventListener('focusin', highlight);
      card.addEventListener('focusout', () => queueMicrotask(clear));
    }
  }

  private openCase(id: IncidentId) {
    if (this.view.screen !== 'briefing') return;
    const incident = this.data?.incidents.find(item => item.id === id);
    if (!incident) return;
    const completed = this.completed.get(id);
    if (this.offline && !completed && !auditCache.run(id)) return;
    this.briefing.hidden = true;
    this.stage.hidden = false;
    this.rail.hidden = false;
    if (!mountCompactStage(this.root, fn => this.events.subscribe(fn))) this.sceneLoad ??= this.mountScene(); // [frontend-mobile]

    if (!completed) {
      this.startCase(incident, this.offline || new URLSearchParams(location.search).get('mode') !== 'live' ? 'replay' : 'live'); // [frontend-replay-default]
      return;
    }
    this.view = { screen: 'result', id };
    this.root.dataset.screen = this.view.screen;
    this.run = completed.run;
    this.log = completed.log;
    this.lastFinding = completed.finding;
    this.lastFocus = completed.focus;
    this.currentFocus = completed.focus?.entities ?? [];
    this.focusText = completed.focus?.reason ?? az.plantView;
    this.events.publish(completed.phase);
    if (completed.focus) this.events.publish(completed.focus);
    if (completed.finding) this.events.publish(completed.finding);
    this.renderMode();
    this.renderVerdict();
    this.renderFocus();
    if (completed.data.mix && !completed.projection && !completed.run.offline) this.requestMix(completed, completed.weight);
  }

  private startCase(incident: BriefingIncident, mode: AuditMode) {
    this.view = { screen: 'investigating', id: incident.id };
    this.root.dataset.screen = this.view.screen;
    this.paused = false;
    this.hypotheses.clear();
    this.log = [];
    this.lastFinding = this.lastFocus = undefined;
    this.currentFocus = [];
    this.focusText = az.plantView;
    this.run = undefined;
    this.selectedMode = mode;
    this.closeDrawer(false);
    this.renderMode();
    this.phase = 'scan';
    this.renderInvestigation();
    this.events.publish({ t: 0, kind: 'phase', phase: 'scan', label: 'Audit açılır…' });
    this.rail.querySelector<HTMLElement>('h2')?.focus({ preventScroll: true });
    const cached = mode === 'replay' ? auditCache.run(incident.id) : null;
    const start = (useCache: boolean) => this.player.start(incident.selection, mode, {
      started: run => {
        this.run = run;
        this.renderMode();
      },
      completed: recording => void this.complete(incident, recording, useCache ? cached?.evidence : undefined),
      failed: error => {
        if (cached && !useCache) start(true);
        else this.renderAuditError(error);
      },
    }, useCache ? cached?.recording : undefined);
    start(!!cached && this.offline);
  }

  private activeIncident() {
    if (this.view.screen === 'briefing') return;
    const id = this.view.id;
    return this.data?.incidents.find(incident => incident.id === id);
  }

  private activeResult() {
    return this.view.screen === 'result' ? this.completed.get(this.view.id) : undefined;
  }

  private async mountScene() {
    const plant = await loadPlant();
    if (!plant.lines.length && !plant.zones.length) {
      this.sceneHost.querySelector('p')!.textContent = az.noPlantData;
      return;
    }
    const pick = (ref: EntityRef) => {
      if (this.view.screen !== 'result') return;
      this.events.publish({
        t: 0, kind: 'focus', entities: [ref], camera: ref.type === 'line' ? 'line' : 'machine', reason: entityName(ref.id),
      });
    };
    const sceneEvents = new AuditEvents();
    try {
      const { fallbackDiagram, PlantScene } = await import('../plant/scene');
      try {
        new PlantScene(this.sceneHost, plant, sceneEvents, pick);
      } catch {
        fallbackDiagram(this.sceneHost, plant, sceneEvents, pick);
      }
      this.events.subscribe(event => sceneEvents.publish(event));
      sceneEvents.publish(this.phaseEvent);
      if (this.lastFocus) sceneEvents.publish(this.lastFocus);
      if (this.lastFinding) sceneEvents.publish(this.lastFinding);
    } catch {
      const note = document.createElement('p');
      note.className = 'scene-loading';
      note.textContent = az.sceneUnavailable;
      this.sceneHost.replaceChildren(note);
    }
  }

  private renderAuditError(error: unknown) {
    const incident = this.activeIncident();
    if (!incident || this.view.screen !== 'investigating') return;
    const code = error instanceof ApiError ? error.code?.toLowerCase() ?? '' : '';
    const status = error instanceof ApiError ? error.status : 0;
    const detail = error instanceof Error ? error.message : '';
    const budget = status === 402 || /budget|quota|credit/i.test(`${code} ${detail}`);
    const missingReplay = this.selectedMode === 'replay' && status === 404;
    const disconnected = !code && (status === 0 || status === 502 || status === 504);
    const heading = budget ? 'Canlı audit büdcəsi bitib.'
      : missingReplay ? 'Bu məsələ üzrə saxlanmış audit yoxdur.'
        : disconnected ? 'Audit bağlantısı kəsildi.' : 'Audit tamamlanmadı.';
    const replay = this.selectedMode === 'live' && (!this.offline || auditCache.run(incident.id));
    this.rail.querySelector('.player-controls')?.remove();
    this.run = undefined;
    this.renderMode();
    this.rail.querySelector('.investigation-header')?.insertAdjacentHTML('beforeend', `
      <p class="result-caveat" role="status"><strong>${heading}</strong>
        ${disconnected ? '<span>Serverlə əlaqəni yoxlayın və yenidən cəhd edin.</span>' : ''}</p>
      <div class="player-controls">
        ${replay ? '<button class="primary-button" data-action="retry-replay">Demo təkrarına bax</button>' : ''}
        <button class="overview-button" data-action="retry-live">Canlı auditi yenidən yoxla</button>
      </div>`);
    if (disconnected) void this.loadOverview();
    const statusElement = this.root.closest('#app')!.querySelector<HTMLElement>('#stream-status')!;
    statusElement.textContent = heading;
  }

  private async complete(incident: BriefingIncident, recording: RecordedRun, saved?: Evidence[]) {
    if (this.view.screen !== 'investigating' || this.view.id !== incident.id) return;
    const { run } = recording;
    const report = localizedReport(recording.report, incident);
    const phase: PhaseEvent = { ...this.phaseEvent, phase: 'verdict', label: az.phase.verdict };
    const result: Completed = {
      run, phase, focus: this.lastFocus, finding: this.lastFinding, log: [...this.log],
      data: { report, charts: [], evidence: new Map(), unavailable: [], loading: true },
      weight: 0,
    };
    this.completed.set(incident.id, result);
    this.view = { screen: 'result', id: incident.id };
    this.root.dataset.screen = this.view.screen;
    this.run = run;
    this.renderMode();
    this.events.publish(phase);
    this.closeDrawer(false);
    this.renderVerdict();
    this.renderFocus();

    const ids = new Set([...reportEvidenceIds(report), ...(this.lastFinding?.evidenceIds ?? []),
      ...this.log.flatMap(entry => entry.observation?.evidenceId ? [entry.observation.evidenceId] : [])]);
    const localEvidence = new Map(saved?.map(item => [item.evidence_id, item]));
    await Promise.all([...ids].map(async id => {
      try {
        const evidence = localEvidence.get(id) ?? (!run.offline ? await api.evidence(id) : undefined);
        if (!evidence) throw new Error('Evidence missing from recording');
        result.data.evidence.set(id, evidence);
      } catch {
        result.data.unavailable.push(id);
      }
    }));
    result.data.charts = report.charts.flatMap(chart => {
      const evidence = result.data.evidence.get(chart.evidence_id);
      const adapted = evidence && chartData(chart, evidence);
      return adapted ? [adapted] : [];
    });
    for (const chart of result.data.charts) {
      if (chart.kind === 'kitagawa_waterfall' && chart.data.kpi.unit === az.runUnit) {
        result.data.mix = chart.data;
        break;
      }
    }
    result.data.comparison = [...result.data.evidence.values()].map(item => comparisonData(item, incident)).find(Boolean);
    result.data.loading = false;
    if (!run.offline && run.timestamp && recording.events.at(-1)?.kind === 'report') {
      auditCache.saveRun(incident.id, recording, result.data.evidence.values());
    }
    if (this.activeResult() !== result) return;
    const evidenceTrigger = this.drawerReturn?.dataset.action === 'evidence';
    const verdictFocused = this.rail.contains(document.activeElement);
    this.closeDrawer(false);
    this.renderVerdict(verdictFocused);
    this.renderFocus();
    if (evidenceTrigger) this.openDrawer(this.rail.querySelector<HTMLElement>('[data-action=evidence]')!);
    if (result.data.mix && !run.offline) this.requestMix(result, result.weight);
  }

  private renderInvestigation() {
    const incident = this.activeIncident()!;
    this.rail.className = 'dossier dossier--running';
    this.rail.innerHTML = `
      <div class="rail-header investigation-header">
        <h2 tabindex="-1">${escape(incident.title)}</h2>
        <p class="result-location">${escape(incident.where)} ${entityTag(incident.target.entity)}</p>
        <div class="player-controls">
          <button class="overview-button pause-button" data-action="pause" title="${az.pause}">${symbol('pause')}${az.pause}</button>
          <button class="primary-button skip-button" data-action="skip">${uiCopy.skip}${symbol('skip')}</button>
        </div>
      </div>
      <ol class="phase-steps" aria-label="${az.activeCase}">${az.phaseShort.map((label, index) =>
        `<li data-index="${index}"><i></i><span>${label}</span></li>`).join('')}</ol>
      <section class="hypothesis-board">
        <h3 class="eyebrow">${az.hypotheses}</h3>
        <ul class="hypotheses" aria-live="polite"></ul>
      </section>
      <div class="log-title eyebrow">${icon('query_table')} ${az.checks}</div>
      <ol class="field-log" aria-live="polite"></ol>
      <p class="demo-note log-demo-note">${this.offline ? offlineNotice : 'Mənbə · zavodun sintetik istehsal qeydləri'}</p>`;
    this.renderLog();
    this.renderHypotheses();
  }

  private updateSteps() {
    const index = phases.indexOf(this.phase);
    for (const item of this.rail.querySelectorAll<HTMLElement>('.phase-steps li')) {
      const step = Number(item.dataset.index);
      item.classList.toggle('is-current', step === index);
      item.classList.toggle('is-complete', step < index);
      if (step === index) item.setAttribute('aria-current', 'step');
      else item.removeAttribute('aria-current');
    }
  }

  private renderHypotheses() {
    const list = this.rail.querySelector('.hypotheses');
    if (!list || this.phase === 'idle' || this.phase === 'verdict') return;
    list.innerHTML = this.hypotheses.size
      ? [...this.hypotheses.values()].map(item => `<li class="hypothesis ${item.status}">
          ${icon(statusIcon[item.status])}<span>${escape(item.text)}</span><b>${az.status[item.status]}</b></li>`).join('')
      : `<li class="quiet-note">${az.noHypotheses}</li>`;
  }

  private logEntry({ tool, observation }: LogEntry) {
    const elapsed = observation && !tool ? observation.t : tool?.t ?? 0;
    return `<li class="log-entry${observation ? ' has-result' : ''}">
      <time datetime="PT${elapsed}S">${clock(elapsed)}</time>
      <div>
        ${tool ? `<h4>${icon(toolIcon(tool))}${escape(tool.tool)}</h4>
          ` : ''}
        ${observation ? `<p class="log-result">${escape(observation.text)}</p>` : ''}
        ${tool?.source || tool?.rows != null || observation?.evidenceId ? `<div class="log-source">
          ${tool?.source ? `<span>Mənbə: ${escape(sourceLabels[tool.source] ?? tool.source)}</span>` : ''}
          ${tool?.rows != null ? `<span>${new Intl.NumberFormat('az').format(tool.rows)} ${az.rowCount}</span>` : ''}
          ${observation?.evidenceId ? evidenceLink(observation.evidenceId) : ''}
        </div>` : ''}
      </div>
    </li>`;
  }

  private renderLog() {
    const list = this.rail.querySelector<HTMLOListElement>('.field-log');
    if (!list || this.phase === 'idle' || this.phase === 'verdict') return;
    const nearBottom = list.scrollHeight - list.clientHeight - list.scrollTop < 56;
    const focused = list.contains(document.activeElement) ? (document.activeElement as HTMLElement)?.dataset.id : undefined;
    list.innerHTML = this.log.length ? this.log.map(entry => this.logEntry(entry)).join('') : `<li class="quiet-note">${az.noChecks}</li>`;
    if (nearBottom) list.scrollTop = list.scrollHeight;
    if (focused) list.querySelector<HTMLElement>(`[data-id="${CSS.escape(focused)}"]`)?.focus({ preventScroll: true });
  }

  private renderVerdict(focus = true) {
    const incident = this.activeIncident()!;
    const result = this.activeResult()!;
    this.rail.className = 'dossier dossier--verdict';
    this.rail.innerHTML = resultSheet(incident, result.data, result.weight);
    this.syncMix();
    if (focus) this.rail.querySelector<HTMLElement>('#verdict-title')?.focus({ preventScroll: true });
  }

  private openDrawer(source: HTMLElement, id?: string) {
    const incident = this.activeIncident();
    if (!incident) return;
    this.drawerRequest?.abort();
    this.drawerReturn = source;
    this.drawer.hidden = false;
    this.rail.inert = true;
    source.setAttribute('aria-expanded', 'true');
    const result = this.activeResult();
    const entry = id ? this.log.find(item => item.observation?.evidenceId === id) : undefined;
    const text = entry?.observation?.text;
    const render = (item?: Evidence, missing?: boolean) => {
      this.drawer.innerHTML = evidenceSheet(incident, result?.data, result?.weight ?? 0,
        id ? { id, text, item, missing } : undefined);
      if (!id && this.log.length) {
        this.drawer.querySelector('.sheet-content')?.insertAdjacentHTML('beforeend',
          `<details class="evidence-section"><summary>Araşdırma jurnalı</summary>
            <ol class="field-log">${this.log.map(entry => this.logEntry(entry)).join('')}</ol></details>`);
      }
      this.syncMix();
      this.drawer.querySelector<HTMLButtonElement>('[data-action=close-evidence]')?.focus();
    };
    const known = id ? result?.data.evidence.get(id) : undefined;
    render(known, result?.run.offline && !known);
    if (!id || known || result?.run.offline) return;
    const controller = new AbortController();
    this.drawerRequest = controller;
    void api.evidence(id, controller.signal)
      .then(item => { if (!controller.signal.aborted) render(item); })
      .catch(() => { if (!controller.signal.aborted) render(undefined, true); });
  }

  private closeDrawer(returnFocus = true) {
    this.drawerRequest?.abort();
    if (this.drawer.hidden) return;
    this.drawer.hidden = true;
    this.rail.inert = false;
    this.drawerReturn?.setAttribute('aria-expanded', 'false');
    if (returnFocus) {
      const trigger = this.drawerReturn;
      const id = trigger?.dataset.id;
      if (trigger?.isConnected) trigger.focus();
      else if (id) this.rail.querySelector<HTMLElement>(`[data-id="${CSS.escape(id)}"]`)?.focus();
    }
    this.drawerReturn = undefined;
  }

  private requestMix(result: Completed, weight: number, debounce = 0) {
    if (!result.data.mix || result.run.offline) return;
    this.mixRequest?.abort();
    window.clearTimeout(this.mixTimer);
    this.mixPending = true;
    this.mixError = undefined;
    result.weight = Math.min(1, Math.max(0, weight));
    result.projection = undefined;
    this.syncMix();
    const controller = new AbortController();
    this.mixRequest = controller;
    this.mixTimer = window.setTimeout(async () => {
      try {
        const evidence = await api.whatif({ scenario: 'restore_mix', line_id: result.data.mix!.line, weight: result.weight }, controller.signal);
        if (controller.signal.aborted || this.activeResult() !== result) return;
        result.projection = projectionData(evidence);
        if (!result.projection) this.mixError = 'Proqnoz məlumatı qaytarılmadı.';
        else result.data.evidence.set(evidence.evidence_id, evidence);
      } catch {
        if (!controller.signal.aborted) this.mixError = 'Proqnoz hazırda əlçatan deyil.';
      } finally {
        if (!controller.signal.aborted && this.activeResult() === result) {
          this.mixPending = false;
          this.syncMix();
        }
      }
    }, debounce);
  }

  private syncMix() {
    const result = this.activeResult();
    const mix = result?.data.mix;
    if (!mix || !result) return;
    updateMix(this.root, mix, result.weight, result.projection, this.mixPending,
      result.run.offline ? 'Simulyasiya üçün backend bağlantısı lazımdır.' : this.mixError);
    this.root.querySelector('.scene-share-comparison')!.innerHTML = shareComparison(mix, result.weight > 0 ? result.projection?.shares : undefined);
  }

  private reset() {
    this.player.stop();
    this.mixRequest?.abort();
    window.clearTimeout(this.mixTimer);
    this.mixPending = false;
    this.mixError = undefined;
    this.run = undefined;
    this.renderMode();
    this.events.publish(idlePhase);
  }

  private click = (event: MouseEvent) => {
    if (!(event.target instanceof Element)) return;
    const button = event.target.closest<HTMLButtonElement>('button[data-action]');
    if (!button) return;
    switch (button.dataset.action) {
      case 'play':
        if (button.dataset.id) this.openCase(button.dataset.id);
        break;
      case 'retry-overview':
        void this.loadOverview(true);
        break;
      case 'retry-live':
      case 'retry-replay': {
        const incident = this.activeIncident();
        if (incident) this.startCase(incident, button.dataset.action === 'retry-live' ? 'live' : 'replay');
        break;
      }
      case 'pause':
        this.paused = !this.paused;
        if (this.paused) this.player.pause();
        else this.player.resume();
        button.title = this.paused ? az.resume : az.pause;
        button.innerHTML = symbol(this.paused ? 'play' : 'pause') + button.title;
        break;
      case 'skip':
        this.player.finish();
        button.disabled = true;
        button.textContent = 'Hesabat hazırlanır…';
        this.rail.querySelector<HTMLButtonElement>('[data-action=pause]')?.setAttribute('disabled', '');
        break;
      case 'reset': {
        const previous = this.view;
        this.reset();
        if (previous.screen !== 'briefing') this.briefing.querySelector<HTMLElement>(`[data-id="${CSS.escape(previous.id)}"]`)?.focus();
        break;
      }
      case 'overview':
        this.events.publish({ t: 0, kind: 'focus', entities: [{ type: 'plant', id: 'plant' }],
          camera: 'plant', reason: az.plantView });
        break;
      case 'export': {
        const incident = this.activeIncident();
        const result = this.activeResult();
        if (incident && result) {
          downloadReport(incident, result.run.id, result.data, modeLabel(result.run.mode, result.run.timestamp),
            this.data?.baselinePeriod, this.data?.currentPeriod);
          this.rail.querySelector<HTMLElement>('.export-status')!.textContent = uiCopy.exportDone;
        }
        break;
      }
      case 'evidence':
        this.openDrawer(button);
        break;
      case 'trace':
        this.openDrawer(this.drawer.contains(button) ? this.drawerReturn ?? button : button, button.dataset.id);
        break;
      case 'close-evidence':
        this.closeDrawer();
        break;
      case 'mix-preset': {
        const result = this.activeResult();
        if (result) this.requestMix(result, result.weight >= 0.999 ? 0 : 1);
        break;
      }
    }
  };

  private input = (event: Event) => {
    if (!(event.target instanceof HTMLInputElement) || event.target.dataset.action !== 'mix') return;
    const result = this.activeResult();
    const weight = numeric(event.target.valueAsNumber);
    if (result && weight != null) this.requestMix(result, weight, 150);
  };
}
