import '../styles/mobile.css';
import type { AgentEvent } from '../agent/events';
import { escape } from './html';

const COMPACT_MEDIA = '(max-width: 760px)';

const PROGRESS_STEPS = [
  { active: 'Göstərici dəyişikliyi yoxlanılır', done: 'Göstərici dəyişikliyi təsdiqləndi' },
  { active: 'Mümkün səbəblər araşdırılır', done: 'Mümkün səbəblər yoxlandı' },
  { active: 'Faktlar və paylar tutuşdurulur', done: 'Faktlar tutuşduruldu' },
  { active: 'Qərar hesabatı hazırlanır', done: 'Qərar hesabatı hazırdır' },
] as const;

const trackedRoots = new Set<HTMLElement>();
const activeProgressCleanups = new WeakMap<HTMLElement, () => void>();
let compactMedia: MediaQueryList | undefined;
let mapDelegationBound = false;

export function isCompactViewport(): boolean {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return false;
  return window.matchMedia(COMPACT_MEDIA).matches;
}

function syncCompactClasses(): boolean {
  const compact = isCompactViewport();
  if (typeof document !== 'undefined') {
    document.documentElement.classList.toggle('compact', compact);
    document.body?.classList.toggle('compact', compact);
  }
  for (const root of trackedRoots) {
    if (!root.isConnected) {
      trackedRoots.delete(root);
      continue;
    }
    root.classList.toggle('compact', compact);
  }
  return compact;
}

function toggleBriefingMap(title: HTMLElement) {
  if (!isCompactViewport()) return;
  const map = title.closest<HTMLElement>('.briefing-map');
  if (!map) return;
  const expanded = map.classList.toggle('is-expanded');
  title.setAttribute('aria-expanded', String(expanded));
}

function bindBriefingMapToggle() {
  if (mapDelegationBound || typeof document === 'undefined') return;
  mapDelegationBound = true;
  document.addEventListener('click', event => {
    if (!(event.target instanceof Element)) return;
    const title = event.target.closest<HTMLElement>('.briefing-map-title');
    if (title) toggleBriefingMap(title);
  });
  document.addEventListener('keydown', event => {
    if (event.key !== 'Enter' && event.key !== ' ') return;
    if (!(event.target instanceof Element)) return;
    const title = event.target.closest<HTMLElement>('.briefing-map-title');
    if (!title) return;
    if (!isCompactViewport()) return;
    event.preventDefault();
    toggleBriefingMap(title);
  });
}

export function applyCompactMode(root?: HTMLElement): boolean {
  if (root) trackedRoots.add(root);
  if (!compactMedia && typeof window !== 'undefined' && typeof window.matchMedia === 'function') {
    compactMedia = window.matchMedia(COMPACT_MEDIA);
    compactMedia.addEventListener('change', () => {
      syncCompactClasses();
    });
  }
  bindBriefingMapToggle();
  return syncCompactClasses();
}

export function mountCompactProgress(
  host: HTMLElement,
  subscribe: (fn: (e: AgentEvent) => void) => () => void,
): () => void {
  let activeIndex = 0;
  let allDone = false;
  let checkCount = 0;
  let abstain = false;

  const render = () => {
    const completedCount = allDone ? PROGRESS_STEPS.length : activeIndex;
    const headerTitle = allDone ? 'Audit tamamlandı' : 'Araşdırma gedir';
    const progressMeta = `${Math.min(PROGRESS_STEPS.length, completedCount + (allDone ? 0 : 1))} / ${PROGRESS_STEPS.length}`;
    const noteText = allDone
      ? (abstain ? 'Hesabat hazırdır · əlavə məlumat lazımdır' : 'Hesabat hazırdır')
      : checkCount > 0
        ? `${checkCount} yoxlama aparıldı`
        : 'Məlumatlar yoxlanır…';

    const items = PROGRESS_STEPS.map((step, index) => {
      const done = allDone || index < activeIndex;
      const current = !allDone && index === activeIndex;
      const stateClass = done ? 'is-complete' : current ? 'is-current' : 'is-pending';
      const mark = done ? '✓' : current ? '●' : '○';
      const label = done ? step.done : step.active;
      return `<li class="compact-step ${stateClass}"${current ? ' aria-current="step"' : ''}>
        <span class="compact-step-mark" aria-hidden="true">${mark}</span>
        <span class="compact-step-label">${escape(label)}</span>
      </li>`;
    }).join('');

    host.innerHTML = `<div class="compact-progress" role="region" aria-label="Araşdırma gedişi">
      <div class="compact-progress-head">
        <span class="compact-progress-title">${escape(headerTitle)}</span>
        <span class="compact-progress-meta mono" aria-live="polite">${escape(progressMeta)}</span>
      </div>
      <ol class="compact-progress-steps">${items}</ol>
      <p class="compact-progress-note" aria-live="polite">${escape(noteText)}</p>
    </div>`;
  };

  const onEvent = (event: AgentEvent) => {
    switch (event.kind) {
      case 'phase':
        if (event.phase === 'idle' || event.phase === 'scan') {
          activeIndex = 0;
          allDone = false;
          checkCount = 0;
          abstain = false;
        } else if (event.phase === 'investigate') {
          activeIndex = Math.max(activeIndex, 1);
        } else if (event.phase === 'decompose') {
          activeIndex = Math.max(activeIndex, 2);
        } else if (event.phase === 'verdict') {
          activeIndex = PROGRESS_STEPS.length - 1;
          allDone = true;
        }
        render();
        break;
      case 'tool_call':
        checkCount += 1;
        if (event.args.method || event.args.groupBy) {
          activeIndex = Math.max(activeIndex, 2);
        } else if (checkCount >= 2) {
          activeIndex = Math.max(activeIndex, 1);
        }
        render();
        break;
      case 'finding':
        activeIndex = PROGRESS_STEPS.length - 1;
        if (event.severity === 'abstain') abstain = true;
        render();
        break;
    }
  };

  render();
  const unsubscribe = subscribe(onEvent);

  return () => {
    unsubscribe();
    host.replaceChildren();
  };
}

export function mountCompactStage(
  workspace: HTMLElement,
  subscribe: (fn: (e: AgentEvent) => void) => () => void,
): boolean {
  applyCompactMode(workspace);
  activeProgressCleanups.get(workspace)?.();
  activeProgressCleanups.delete(workspace);

  const existingHost = workspace.querySelector<HTMLElement>('.compact-progress-host');
  if (!isCompactViewport()) {
    existingHost?.remove();
    return false;
  }

  let host = existingHost;
  if (!host) {
    host = document.createElement('section');
    host.className = 'compact-progress-host';
    host.setAttribute('aria-label', 'Araşdırma gedişi');
    const dossier = workspace.querySelector('.dossier');
    workspace.insertBefore(host, dossier);
  }

  const cleanup = mountCompactProgress(host, subscribe);
  activeProgressCleanups.set(workspace, cleanup);
  return true;
}

if (typeof document !== 'undefined') {
  applyCompactMode(document.documentElement);
}
