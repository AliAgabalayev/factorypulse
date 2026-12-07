import type { BriefingData, BriefingIncident, IncidentId } from '../api/adapters';
import { uiCopy } from '../content/incidents';
import { icon } from './charts';
import { escape } from './html';
import { entityName, entityTag, namedEntity } from './names';

export function briefingSheet(
  data: BriefingData | undefined, isCompleted: (id: IncidentId) => boolean,
  isAvailable: (id: IncidentId) => boolean, notice?: string, offline = false,
) {
  const renderCard = (incident: BriefingIncident) => {
    const { target } = incident;
    const complete = isCompleted(incident.id);
    const available = isAvailable(incident.id);
    const label = complete ? uiCopy.openResult : offline && available ? 'Demo təkrarına bax' : uiCopy.investigate;
    const impactIcon = { yüksək: 'impact_high', orta: 'impact_med', aşağı: 'impact_low' }[incident.impact];
    return `<li class="incident-card level-${incident.impact}" data-incident="${escape(incident.id)}">
      <div class="incident-copy">
        <h3>${escape(incident.title)}</h3>
        <p class="incident-location">${escape(incident.where)} ${entityTag(target.entity)}</p>
        ${incident.comparison ? `<p class="incident-impact num">${escape(incident.comparison)}</p>` : ''}
        ${incident.whyItMatters ? `<p class="incident-impact">${escape(incident.whyItMatters)}</p>` : ''}
        ${incident.teaser ? `<p class="incident-teaser">${escape(incident.teaser)}</p>` : ''}
      </div>
      <div class="incident-controls">
        <p class="incident-badges">
          ${incident.key ? `<span class="impact-chip impact-${incident.impact}">${icon(impactIcon)}${escape(incident.impact)} təsir</span>` : ''}
          ${complete ? `<span class="status-chip">${uiCopy.investigated}</span>` : ''}
        </p>
        <button class="${complete ? 'overview-button result-link' : incident.key === 'mix' ? 'primary-button' : 'overview-button'}"
          data-action="play" data-id="${escape(incident.id)}" aria-label="${label} · ${escape(incident.title)}"
          ${available ? '' : 'disabled'}>
          ${label} <span aria-hidden="true">→</span>
        </button>
      </div>
    </li>`;
  };
  const namedOrder = ['mix', 'cooling', 'leak', 'packing'];
  const incidents = data?.incidents ?? [];
  const featured = namedOrder.flatMap(key => incidents.filter(incident => incident.key === key));
  const other = incidents.filter(incident => !incident.key);
  const primary = featured.length ? featured : other;
  return `<header class="briefing-summary">
    ${data ? `<p class="briefing-date"><span>${escape(data.currentPeriod)}</span>
      <span>Müqayisə dövrü · ${escape(data.baselinePeriod)}</span><span>Sintetik istehsal qeydləri</span></p>` : ''}
    <h1 tabindex="-1">${escape(data?.headline ?? 'Zavodun istehsal göstəriciləri')}</h1>
    ${notice ? `<p class="demo-note" role="status">${escape(notice)}
      ${offline ? '<button class="text-button" data-action="retry-overview">Yenidən yoxla</button>' : ''}</p>` : ''}
    ${data?.kpis.length ? `<dl class="briefing-kpis">${data.kpis.map(kpi => `<div>
      <dt>${escape(kpi.label)}</dt>
      <dd><strong class="num">${escape(kpi.before)} <span>→</span> ${escape(kpi.now)}</strong>
      <small class="kpi-verdict">${escape(kpi.verdict)}</small></dd>
    </div>`).join('')}</dl>` : ''}
  </header>
  <div class="briefing-body">
    <section aria-labelledby="incidents-title">
      <h2 id="incidents-title">${uiCopy.briefingSection}</h2>
      ${primary.length ? `<ol class="incidents">${primary.map(renderCard).join('')}</ol>`
        : data ? `<p>${uiCopy.emptyIncidents}</p>` : ''}
      ${featured.length && other.length ? `<details class="copy-more"><summary>Digər göstəricilər (${other.length})</summary>
        <ol class="incidents">${other.map(renderCard).join('')}</ol></details>` : ''}
    </section>
    <aside class="briefing-map" aria-labelledby="map-title">
      <div class="briefing-map-title">${icon('plant')}<h2 id="map-title">Zavodun xəritəsi</h2></div>
      <div class="map-plate" data-plant-map>${fallbackMap()}</div>
      <p class="map-instruction">Məsələnin üzərinə gəlib xəritədə yerini görün. Xəritədən də araşdırmanı aça bilərsiniz.</p>
      <div class="map-legend">${['L1', 'L2', 'L3'].map(id => `<span data-map-legend="${id}">${namedEntity(id)}</span>`).join('')}</div>
    </aside>
  </div>`;
}

function fallbackMap() {
  const shortMachineLabels: Record<string, string> = { M202: 'Sınaq', M301: 'Boya' };
  const rooms = [
    { id: 'raw', x: 18, width: 56 }, { id: 'L1', x: 84, width: 126, machines: ['M101', 'M102'] },
    { id: 'L2', x: 220, width: 126, machines: ['M201', 'M202'] },
    { id: 'L3', x: 356, width: 126, machines: ['M301', 'M302'] }, { id: 'shipping', x: 492, width: 66 },
  ];
  return `<svg viewBox="0 0 578 242" role="img" aria-label="Zavodda xammaldan göndərişə qədər istehsal axını">
    <path d="M18 185h536m-12-8 12 8-12 8" stroke="#77796f" fill="none"/>
    <text x="18" y="221">Material axını</text>
    ${rooms.map(({ id, x, width, machines }) => `<g id="${id}" class="map-room">
      <rect x="${x}" y="43" width="${width}" height="117" rx="1"/>
      <text x="${x + width / 2}" y="77" text-anchor="middle">${escape(entityName(id, 'short'))}</text>
      ${machines ? machines.map((machine, index) => `<g id="${machine}" class="map-machine">
          <rect x="${x + 13 + index * 55}" y="113" width="45" height="30"/>
          <text x="${x + 35 + index * 55}" y="132" text-anchor="middle" class="map-machine-name">${escape(shortMachineLabels[machine] ?? entityName(machine, 'short'))}</text>
        </g>`).join('') : ''}
    </g>`).join('')}
  </svg>`;
}

let mapAsset: Promise<SVGSVGElement | undefined> | undefined;

async function loadMap() {
  try {
    const response = await fetch(`${import.meta.env.BASE_URL}illustrations/plant_map.svg`);
    if (!response.ok) return;
    const svg = new DOMParser().parseFromString(await response.text(), 'image/svg+xml').documentElement;
    if (svg instanceof SVGSVGElement) return svg;
  } catch {
    // The inline map remains available if the custom illustration is absent.
  }
}

export async function mountBriefingMap(root: HTMLElement, incidents: BriefingIncident[], openIncident: (id: IncidentId) => void) {
  const plate = root.querySelector<HTMLElement>('[data-plant-map]')!;
  const svg = await (mapAsset ??= loadMap());
  if (!plate.isConnected) return;
  if (svg) plate.replaceChildren(svg.cloneNode(true));
  plate.querySelector('svg')?.setAttribute('role', 'group');

  for (const incident of [...incidents.filter(item => item.key), ...incidents.filter(item => !item.key)]) {
    const node = plate.querySelector<SVGElement>(`#${CSS.escape(incident.target.entity)}`);
    const button = root.querySelector<HTMLButtonElement>(`button[data-id="${CSS.escape(incident.id)}"]`);
    if (!node || !button || button.disabled || node.dataset.mapIncident) continue;
    node.dataset.mapIncident = incident.id;
    node.setAttribute('role', 'button');
    node.setAttribute('aria-label', button.getAttribute('aria-label') ?? incident.title);
    node.setAttribute('tabindex', '0');
  }

  const mapNode = (target: EventTarget | null) => target instanceof Element
    ? target.closest<SVGElement>('[data-map-incident]') : null;
  const linkCard = (target: EventTarget | null) => {
    const id = mapNode(target)?.dataset.mapIncident as IncidentId | undefined;
    highlightBriefingMap(root, incidents.find(incident => incident.id === id));
    for (const card of root.querySelectorAll<HTMLElement>('.incident-card')) {
      card.classList.toggle('is-map-linked', card.dataset.incident === id);
    }
  };
  plate.addEventListener('pointerover', event => linkCard(event.target));
  plate.addEventListener('pointerout', event => linkCard(event.relatedTarget ?? document.activeElement));
  plate.addEventListener('focusin', event => linkCard(event.target));
  plate.addEventListener('focusout', event => linkCard(event.relatedTarget));
  plate.addEventListener('click', event => {
    const id = mapNode(event.target)?.dataset.mapIncident as IncidentId | undefined;
    if (id) openIncident(id);
  });
  plate.addEventListener('keydown', event => {
    const id = mapNode(event.target)?.dataset.mapIncident as IncidentId | undefined;
    if (!id || (event.key !== 'Enter' && event.key !== ' ')) return;
    event.preventDefault();
    openIncident(id);
  });

  highlightBriefingMap(root, incidents.find(incident => incident.id === plate.dataset.active));
}

export function highlightBriefingMap(root: HTMLElement, incident?: BriefingIncident) {
  const plate = root.querySelector<HTMLElement>('[data-plant-map]');
  if (!plate) return;
  plate.dataset.active = incident?.id ?? '';
  const target = incident?.target;
  for (const node of plate.querySelectorAll('[id]')) {
    const zone = node.id === target?.line;
    const machine = target?.entity !== target?.line && node.id === target?.entity;
    node.classList.toggle('map-active-zone', zone);
    node.classList.toggle('map-active-machine', machine);
    node.classList.toggle('hl', zone || machine);
    node.classList.toggle('hl-abstain', (zone || machine) && incident?.key === 'packing');
  }
  for (const legend of root.querySelectorAll<HTMLElement>('[data-map-legend]')) {
    legend.classList.toggle('map-legend-active', legend.dataset.mapLegend === target?.line);
  }
}
