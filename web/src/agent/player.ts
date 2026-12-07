import { api, ApiError, type AuditMode, type AuditReport, type AuditRun, type AuditSelection, type RecordedRun, type WireEvent } from '../api/client';
import { auditEvent, replayTimestamp } from '../api/adapters';
import type { AgentEvent, AuditEvents } from './events';

interface RunListeners {
  started: (run: AuditRun) => void;
  completed: (recording: RecordedRun) => void;
  failed: (error: unknown) => void;
}

export class AuditPlayer {
  private controller?: AbortController;
  private pending: (() => void)[] = [];
  private paused = false;
  private skipping = false;
  private advance?: () => void;

  constructor(private readonly events: AuditEvents) {}

  play(script: readonly AgentEvent[]) {
    this.begin(async signal => {
      let oldTime = 0;
      for (const event of script) {
        if (!(await this.wait((event.t - oldTime) * 1000, signal))) return;
        oldTime = event.t;
        this.dispatch(() => this.events.publish(event));
      }
    }, () => undefined);
  }

  start(selection: AuditSelection, mode: AuditMode, listeners: RunListeners, saved?: RecordedRun) {
    this.begin(signal => saved
      ? this.playRecording(saved, listeners, signal)
      : this.playStream(selection, mode, listeners, signal), listeners.failed);
  }

  pause() {
    if (!this.skipping) this.paused = true;
  }

  resume() {
    this.paused = false;
    for (const publish of this.pending.splice(0)) publish();
  }

  finish() {
    this.skipping = true;
    this.resume();
    this.advance?.();
  }

  stop() {
    this.controller?.abort();
    this.controller = undefined;
    this.pending = [];
    this.paused = this.skipping = false;
  }

  private begin(run: (signal: AbortSignal) => Promise<void>, onError: (error: unknown) => void) {
    this.stop();
    const controller = new AbortController();
    this.controller = controller;
    void run(controller.signal).catch(error => {
      if (!controller.signal.aborted) this.dispatch(() => onError(error));
    });
  }

  private dispatch(publish: () => void) {
    if (this.paused) this.pending.push(publish);
    else publish();
  }

  private async playStream(selection: AuditSelection, mode: AuditMode, listeners: RunListeners, signal: AbortSignal) {
    const start = await api.startAudit(selection, mode, signal);
    if (signal.aborted) return;
    const run: AuditRun = {
      id: start.audit_id,
      mode,
      timestamp: replayTimestamp(start, mode === 'replay'),
    };
    listeners.started({ ...run });
    const started = performance.now();
    const events: WireEvent[] = [];
    let report: AuditReport | undefined;
    let streamError: unknown;

    try {
      for await (const wire of api.events(run.id, signal)) {
        if (signal.aborted) return;
        const timestamp = replayTimestamp(wire, mode === 'replay');
        if (wire.replay || timestamp && timestamp !== run.timestamp) {
          const changed = run.mode !== 'replay' && wire.replay || timestamp && timestamp !== run.timestamp;
          if (wire.replay) run.mode = 'replay';
          if (timestamp) run.timestamp = timestamp;
          if (changed) listeners.started({ ...run });
        }
        if (wire.kind === 'error') throw new ApiError(wire.message ?? wire.error ?? 'Audit dayandırıldı.', 0, wire.code);
        const timed = { ...wire, t: wire.t ?? performance.now() - started };
        events.push(timed);
        if (wire.kind === 'report') {
          report = wire.report;
          continue;
        }
        const event = auditEvent(timed, 0);
        if (event) this.dispatch(() => this.events.publish(event));
      }
    } catch (error) {
      streamError = error;
    }

    if (signal.aborted) return;
    try {
      const status = await api.audit(run.id, signal);
      if (signal.aborted) return;
      run.timestamp ??= replayTimestamp(status, mode === 'replay');
      if (status.status !== 'complete') {
        const error = typeof status.error === 'string' ? { message: status.error } : status.error;
        throw new ApiError(error?.message ?? 'Audit tamamlanmadı.', 503, error?.code ?? 'audit_failed');
      }
      report ??= status.report ?? undefined;
    } catch (error) {
      throw streamError ?? error;
    }
    if (!report) throw new ApiError('Audit axını hesabat gəlməzdən əvvəl bağlandı.');

    run.mode = report.replay ? 'replay' : run.mode;
    if (run.mode === 'live') run.timestamp ??= new Date().toISOString();
    const result = { run, events, report };
    this.dispatch(() => listeners.completed(result));
  }

  private async playRecording(saved: RecordedRun, listeners: RunListeners, signal: AbortSignal) {
    const run = { ...saved.run, mode: 'replay' as const, offline: true };
    listeners.started(run);
    let elapsed = 0;
    for (const wire of saved.events) {
      const at = wire.t ?? elapsed;
      if (!(await this.wait(Math.max(0, at - elapsed), signal))) return;
      elapsed = at;
      const event = auditEvent(wire, 0);
      if (event) this.dispatch(() => this.events.publish(event));
    }
    if (!signal.aborted) this.dispatch(() => listeners.completed({ ...saved, run, report: { ...saved.report, replay: true } }));
  }

  private wait(delay: number, signal: AbortSignal) {
    if (signal.aborted || this.skipping || delay <= 0) return Promise.resolve(!signal.aborted);
    return new Promise<boolean>(resolve => {
      const finish = () => {
        clearTimeout(timer);
        signal.removeEventListener('abort', finish);
        this.advance = undefined;
        resolve(!signal.aborted);
      };
      const timer = setTimeout(finish, delay);
      this.advance = finish;
      signal.addEventListener('abort', finish, { once: true });
    });
  }
}
