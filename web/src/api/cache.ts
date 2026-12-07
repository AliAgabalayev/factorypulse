import type { Evidence, OverviewResponse, RecordedRun } from './client';

const prefix = 'factorypulse:verified-audit:v1:';
const session = new Map<string, unknown>();

function read<T>(key: string) {
  try {
    return (session.get(key) ?? JSON.parse(localStorage.getItem(prefix + key) ?? 'null')) as T | null;
  } catch {
    return null;
  }
}

function write(key: string, value: unknown) {
  session.set(key, value);
  try {
    localStorage.setItem(prefix + key, JSON.stringify(value));
  } catch {
    // The verified run remains available for this page if local storage is full or disabled.
  }
}

interface SavedAudit {
  recording: RecordedRun;
  evidence: Evidence[];
}

export const auditCache = {
  overview: () => read<OverviewResponse>('overview'),
  saveOverview: (overview: OverviewResponse) => write('overview', overview),
  run: (id: string) => read<SavedAudit>('run:' + id),
  saveRun: (id: string, recording: RecordedRun, evidence: Iterable<Evidence>) =>
    write('run:' + id, { recording, evidence: [...evidence] }),
};
