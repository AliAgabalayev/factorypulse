import '@fontsource-variable/source-sans-3';
import './styles/app.css';
import { AuditEvents, type AgentEvent, type EntityRef } from './agent/events';
import { AuditPlayer } from './agent/player';
import { az } from './i18n/az';
import { auditScripts, idle } from './mock/auditScript';
import { loadPlant } from './plant/data';
import { AuditApp } from './ui/app';
import { entityName } from './ui/names';

const events = new AuditEvents();
const sceneEvents = new AuditEvents();
const player = new AuditPlayer(events);
const root = document.querySelector<HTMLElement>('#app')!;
let phase = idle;
let lastFocus: Extract<AgentEvent, { kind: 'focus' }> | undefined;
let lastFinding: Extract<AgentEvent, { kind: 'finding' }> | undefined;
let sceneReady = false;
let sceneLoad: Promise<void> | undefined;

events.subscribe(event => {
  if (event.kind === 'phase') {
    phase = event;
    if (event.phase === 'idle') lastFocus = lastFinding = undefined;
  }
  if (event.kind === 'focus') lastFocus = event;
  if (event.kind === 'finding') lastFinding = event;
  if (sceneReady) sceneEvents.publish(event);
});

const app = new AuditApp(root, events, {
  play: id => {
    player.play(auditScripts[id]);
    sceneLoad ??= mountScene();
  },
  restore: history => history.forEach(event => events.publish(event)),
  pause: () => player.pause(),
  resume: () => player.resume(),
  finish: () => player.finish(),
  reset: () => {
    player.stop();
    events.publish(idle);
  },
  overview: () => events.publish({
    t: 0, kind: 'focus', entities: [{ type: 'plant', id: 'plant' }], camera: 'plant', reason: az.plantView,
  }),
});

async function mountScene() {
  const plant = await loadPlant();
  if (!plant.lines.length && !plant.zones.length) {
    app.sceneHost.querySelector('p')!.textContent = az.noPlantData;
    return;
  }
  const pick = (ref: EntityRef) => {
    if (phase.kind !== 'phase' || phase.phase !== 'verdict') return;
    events.publish({
      t: 0, kind: 'focus', entities: [ref], camera: ref.type === 'line' ? 'line' : 'machine',
      reason: entityName(ref.id),
    });
  };
  try {
    const { fallbackDiagram, PlantScene } = await import('./plant/scene');
    try {
      new PlantScene(app.sceneHost, plant, sceneEvents, pick);
    } catch (error) {
      console.info('FactoryPulse is using the plant schematic.', error);
      fallbackDiagram(app.sceneHost, plant, sceneEvents, pick);
    }
    sceneReady = true;
    sceneEvents.publish(phase);
    if (lastFocus) sceneEvents.publish(lastFocus);
    if (lastFinding) sceneEvents.publish(lastFinding);
  } catch (error) {
    console.info('FactoryPulse could not load the plant view.', error);
    const note = document.createElement('p');
    note.className = 'scene-loading';
    note.textContent = az.sceneUnavailable;
    app.sceneHost.replaceChildren(note);
  }
}
