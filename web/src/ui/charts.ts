import { az } from '../i18n/az';
import {
  number, percentage, signed, type ChartData, type KitagawaData, type MixProjection,
} from '../api/adapters';
import { escape } from './html';
import { entityName, namedEntity } from './names';

const slopeDescription = 'Hər məhsul daha sürətli emal olunur. Sex üzrə saatlıq məhsul azalır.';

export function icon(name: string, className = '') {
  return `<img class="icon ${className}" src="${import.meta.env.BASE_URL}icons/${escape(name)}.svg" alt="" aria-hidden="true" width="18" height="18">`;
}

export function symbol(name: 'play' | 'pause' | 'skip' | 'close' | 'expand' | 'plus' | 'minus' | 'reset' | 'back') {
  const paths = {
    back: '<path d="M16 10H4M9 5l-5 5 5 5"/>',
    play: '<path d="M6 3.5v13l10-6.5L6 3.5Z"/>',
    pause: '<path d="M7 4v12m6-12v12"/>',
    skip: '<path d="M3 4v12l10-6L3 4Zm13 0v12"/>',
    close: '<path d="m5 5 10 10M15 5 5 15"/>',
    expand: '<path d="M3.5 7V3.5H7m6 0h3.5V7m0 6v3.5H13m-6 0H3.5V13"/>',
    plus: '<path d="M10 4v12M4 10h12"/>',
    minus: '<path d="M4 10h12"/>',
    reset: '<path d="M4 10a6 6 0 1 1 2 4.5M4 10V4m0 6h6"/>',
  };
  return `<svg class="symbol" viewBox="0 0 20 20" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round" aria-hidden="true">${paths[name]}</svg>`;
}

function bridge(title: string, unit: string, baseline: number, current: number,
  effects: { name: string; value: number }[], display: (value: number, effect?: boolean) => string, favorableUp = true) {
  const steps = [{ name: az.baseline, from: 0, to: baseline, style: 'total', text: display(baseline) }];
  for (const effect of effects) {
    const from = steps.at(-1)!.to;
    const style = (effect.value >= 0) === favorableUp ? 'favored' : 'adverse';
    steps.push({ name: effect.name, from, to: from + effect.value, style,
      text: `${effect.value > 0 ? '+' : ''}${display(effect.value, true)}` });
  }
  steps.push({ name: az.current, from: 0, to: current, style: 'total', text: display(current) });
  const values = steps.flatMap(step => [step.from, step.to]);
  const min = Math.min(0, ...values);
  const max = Math.max(...values);
  const range = max - min || 1;
  const y = (v: number) => 177 - (v - min) / range * 132;
  const spacing = 426 / steps.length;
  const x = (i: number) => 48 + (i + 0.5) * spacing;
  const bar = Math.min(66, spacing * 0.65);
  const grid = Array.from({ length: 5 }, (_, i) => min + range * i / 4).map(value =>
    `<path class="chart-rule" d="M46 ${y(value)}H476"/><text class="tick" x="37" y="${y(value) + 4}" text-anchor="end">${display(value)}</text>`);
  const marks = steps.map((step, i) => {
    const top = y(Math.max(step.from, step.to));
    const bottom = y(Math.min(step.from, step.to));
    const connector = i < steps.length - 1
      ? `<path class="connector" d="M${x(i) + bar / 2} ${y(step.to)}H${x(i + 1) - bar / 2}"/>` : '';
    return `${connector}<rect class="plot-bar ${step.style}" x="${x(i) - bar / 2}" y="${top}" width="${bar}" height="${Math.max(bottom - top, 2)}"/>
      <text class="value ${step.style}" x="${x(i)}" y="${top - 9}" text-anchor="middle">${step.text}</text>
      <text class="tick chart-category" x="${x(i)}" y="200" text-anchor="middle">${step.name}</text>`;
  });
  return `<svg class="chart" role="img" aria-label="${escape(title + ': ' + steps.map(step => step.name + ' ' + step.text).join(', '))}" viewBox="0 0 490 215">
    <text class="tick" x="46" y="17">${escape(unit)}</text>
    ${grid.join('')}<path class="chart-axis" d="M46 37V177H476"/>${marks.join('')}
  </svg>`;
}

export function waterfall(data: KitagawaData) {
  const { kpi, effects } = data;
  const rate = kpi.unit === 'pay';
  return bridge(az.waterfall, kpi.unit, kpi.baseline, kpi.current, [
    { name: az.rateEffect, value: effects.rate }, { name: az.mixEffect, value: effects.mix },
  ], (value, effect) => rate ? effect ? number(value * 100, 2) + ' f.b.' : percentage(value, 2) : number(value, 2), !rate);
}

export function reconciliation(data: KitagawaData) {
  const rate = data.kpi.unit === 'pay';
  const format = (value: number) => rate ? percentage(value, 4) : number(value, 4);
  const term = (value: number) => `${value < 0 ? '−' : '+'} ${format(Math.abs(value))}`;
  return `${format(data.kpi.baseline)} ${term(data.effects.rate)} ${term(data.effects.mix)} ≈ ${format(data.kpi.current)}`;
}

export function slopegraph(data: KitagawaData) {
  const lines = data.segments.map(segment => ({
    id: segment.sku, label: entityName(segment.sku, 'short'), before: segment.baselineRate, after: segment.currentRate, aggregate: false,
  }));
  lines.push({ id: 'L1', label: 'Sex üzrə saatlıq məhsul', before: data.kpi.baseline, after: data.kpi.current, aggregate: true });
  const max = Math.max(1, Math.ceil(Math.max(...lines.flatMap(item => [item.before, item.after])) / 5) * 5);
  const y = (v: number) => 210 - (v / max) * 174;
  const labels = lines.map(line => ({ line, y: y(line.after) })).sort((a, b) => a.y - b.y);
  const gap = Math.min(44, 172 / Math.max(1, labels.length - 1));
  for (let i = 1; i < labels.length; i++) labels[i].y = Math.max(labels[i].y, labels[i - 1].y + gap);
  labels[labels.length - 1].y = Math.min(210, labels[labels.length - 1].y);
  for (let i = labels.length - 2; i >= 0; i--) labels[i].y = Math.min(labels[i].y, labels[i + 1].y - gap);
  const axis = Array.from({ length: 7 }, (_, i) => max * i / 6).map(value => {
    const yy = y(value);
    return `<path class="chart-rule" d="M52 ${yy}H338"/><text class="tick" x="42" y="${yy + 4}" text-anchor="end">${number(value, 0)}</text>`;
  });
  const marks = labels.map(({ line, y: labelY }) => {
    const style = line.after >= line.before ? 'favored' : 'adverse';
    const difference = line.before ? line.after / line.before - 1 : undefined;
    const currentY = y(line.after);
    return `<g class="slope-line ${style}">
      <path d="M159 ${y(line.before)}L338 ${currentY}"/>
      <circle cx="159" cy="${y(line.before)}" r="4"/><circle cx="338" cy="${currentY}" r="4"/>
      <text class="tick" x="149" y="${y(line.before) + 4}" text-anchor="end">${number(line.before, 2)}</text>
      <path class="label-leader" d="M342 ${currentY}L354 ${labelY}"/>
      <text class="value" x="358" y="${labelY + 1}">${escape(line.label)}</text>
      <text class="tick" x="358" y="${labelY + 20}">${number(line.after, 2)}${difference == null ? '' : ` · ${signed(difference * 100)}%`}${line.label !== line.id ? ` <tspan class="chart-id" dx="5">${escape(line.id)}</tspan>` : ''}</text>
    </g>`;
  });
  return `<svg class="chart" role="img" aria-label="${slopeDescription}" viewBox="0 0 516 268">
    <text class="tick" x="52" y="16">${az.runUnit}</text>
    ${axis.join('')}<path class="chart-axis" d="M52 32V210H338"/>
    <path class="connector" d="M159 29V210m179-181v181"/>
    ${marks.join('')}
    <text class="tick" x="159" y="246" text-anchor="middle">${az.baselinePeriod}</text>
    <text class="tick" x="338" y="246" text-anchor="middle">${az.currentPeriod}</text>
  </svg>`;
}

function skuClass(sku: string) {
  return sku === 'VB-STD' ? 'std' : sku === 'VB-MED' ? 'med' : sku === 'VB-HPX' ? 'hpx' : 'other';
}

export function shareBar(shares: readonly { sku: string; share: number }[]) {
  return `<div class="share-bar">${shares.map(item =>
    `<span class="${skuClass(item.sku)}" style="--share:${Math.max(0, item.share * 100)}%" title="${escape(entityName(item.sku))} · ${percentage(item.share)}">${percentage(item.share)}</span>`).join('')}</div>`;
}

export function shareComparison(data: KitagawaData, scenario?: MixProjection['shares']) {
  const legend = data.segments.map(item =>
    `<span><i class="${skuClass(item.sku)}"></i>${namedEntity(item.sku, 'short')}</span>`).join('');
  return `<div class="share-comparison">
    <div><span title="${az.baselinePeriod}">${az.baseline}</span>${shareBar(data.segments.map(segment => ({ sku: segment.sku, share: segment.baselineShare })))}</div>
    <div><span title="${az.currentPeriod}">${az.current}</span>${shareBar(data.segments.map(segment => ({ sku: segment.sku, share: segment.currentShare })))}</div>
    ${scenario?.length ? `<div><span>${az.scenario}</span>${shareBar(scenario)}</div>` : ''}
    <p class="sku-legend">${legend}</p>
  </div>`;
}

export function paradox(data: KitagawaData) {
  const hpx = data.segments.find(segment => segment.sku === 'VB-HPX');
  const change = data.kpi.baseline ? data.kpi.current / data.kpi.baseline - 1 : 0;
  const mark = (direction: 'up' | 'down') => {
    const track = direction === 'up' ? 'M2 12 41 3' : 'M2 3 41 12';
    const ends = direction === 'up' ? '<circle cx="2" cy="12" r="1.8"/><circle cx="41" cy="3" r="1.8"/>'
      : '<circle cx="2" cy="3" r="1.8"/><circle cx="41" cy="12" r="1.8"/>';
    return `<svg class="paradox-mark" viewBox="0 0 44 15" aria-hidden="true"><path d="${track}"/>${ends}</svg>`;
  };
  const list = data.segments.map(segment =>
    `<div>${namedEntity(segment.sku, 'short', false)}<span class="paradox-values">${number(segment.baselineRate, 2)} → ${number(segment.currentRate, 2)}</span>
       ${mark(segment.currentRate >= segment.baselineRate ? 'up' : 'down')}<b>${segment.baselineRate ? `${signed((segment.currentRate / segment.baselineRate - 1) * 100)}%` : '—'}</b></div>`);
  return `<section class="paradox" aria-label="${slopeDescription}">
    <div class="paradox-skus"><h3>${data.segments.every(segment => segment.currentRate > segment.baselineRate) ? 'Hər məhsul daha sürətli emal olunur' : az.slope}</h3>${list.join('')}</div>
    <div class="paradox-total"><h3>Emal sexində saatlıq məhsul</h3>
      <div class="paradox-drop">${mark(change <= 0 ? 'down' : 'up')}<b>${percentage(change, 1)}</b></div>
      <span>${number(data.kpi.baseline, 2)} → ${number(data.kpi.current, 2)} <small>${az.runUnit}</small></span>
    </div>
    ${hpx && hpx.currentShare > hpx.baselineShare ? `<p class="paradox-bridge">${az.mixBridge(percentage(hpx.baselineShare), percentage(hpx.currentShare))}</p>` : ''}
  </section>`;
}

export function mixControl(id: string, data: KitagawaData, weight: number) {
  const product = data.segments.find(segment => segment.sku === 'VB-HPX') ?? data.segments[0];
  if (!product) return '';
  return `<section class="mix-control" data-mix data-sku="${escape(product.sku)}">
    <div class="mix-heading"><h3>${az.whatIf}</h3><span class="model-estimate">Simulyasiya</span></div>
    <div class="mix-input">
      <label for="mix-${id}">${namedEntity(product.sku, 'short')}</label>
      <input type="range" id="mix-${id}" data-action="mix" min="0" max="1" step="0.01" value="${weight}">
      <output for="mix-${id}" data-mix-share>—</output>
    </div>
    <div class="mix-endpoints"><span>${az.current} · ${percentage(product.currentShare)}</span><span>${az.baseline} · ${percentage(product.baselineShare)}</span></div>
    <div class="mix-measure" aria-live="polite">
      <span>${az.projection}</span><b data-mix-rate>—</b>
      <small>${az.runUnit}</small><strong data-mix-delta></strong>
    </div>
    <p class="quiet-note" data-mix-status role="status" hidden></p>
    <div class="mix-foot"><small>${az.whatIfDescription}</small><button class="text-button" data-action="mix-preset">${weight >= 0.999 ? az.currentMix : az.resetMix}</button></div>
  </section>`;
}

export function updateMix(root: ParentNode, data: KitagawaData, weight: number, projection?: MixProjection, loading = false, error?: string) {
  for (const section of root.querySelectorAll<HTMLElement>('[data-mix]')) {
    const input = section.querySelector<HTMLInputElement>('input')!;
    const preset = section.querySelector<HTMLButtonElement>('[data-action=mix-preset]')!;
    const share = projection?.shares.find(item => item.sku === section.dataset.sku)?.share;
    input.value = String(weight);
    input.setAttribute('aria-valuetext', share == null ? percentage(weight, 0) : percentage(share));
    input.disabled = preset.disabled = !!error && error.startsWith('Simulyasiya üçün');
    section.querySelector('[data-mix-share]')!.textContent = share == null ? '—' : percentage(share);
    section.querySelector('[data-mix-rate]')!.textContent = projection ? number(projection.rate, 2) : '—';
    const comparison = section.querySelector('[data-mix-delta]')!;
    comparison.textContent = projection?.delta == null ? '' : signed(projection.delta, 2);
    comparison.className = projection?.delta != null && projection.delta < 0 ? 'adverse' : 'favored';
    comparison.setAttribute('title', 'Cari göstəriciyə görə fərq');
    preset.textContent = weight >= 0.999 ? az.currentMix : az.resetMix;
    const status = section.querySelector<HTMLElement>('[data-mix-status]')!;
    status.textContent = error ?? (loading ? 'Hesablanır…' : '');
    status.hidden = !status.textContent;
  }
  for (const node of root.querySelectorAll('[data-mix-shares]')) {
    node.innerHTML = shareComparison(data, weight > 0 ? projection?.shares : undefined);
  }
}

function dailySeries(data: Extract<ChartData, { kind: 'daily_series' }>['data']) {
  const { points, label, percent } = data;
  const values = points.flatMap(point => point.value == null ? [] : [point.value]);
  const min = Math.min(...values);
  const range = Math.max(...values) - min || 1;
  const start = Date.parse(points[0].date);
  const duration = Date.parse(points.at(-1)!.date) - start || 1;
  const format = percent ? percentage : number;
  const x = (date: string) => 53 + (Date.parse(date) - start) / duration * 403;
  const y = (value: number) => 174 - (value - min) / range * 118;
  const path = points.map((point, i) => point.value == null ? '' :
    `${i === 0 || points[i - 1].value == null ? 'M' : 'L'}${x(point.date)},${y(point.value)}`).join(' ');
  const grid = Array.from({ length: 5 }, (_, index) => min + range * index / 4).map(value => `
    <path class="chart-rule" d="M53 ${y(value)}H456"/>
    <text class="tick" x="46" y="${y(value) + 4}" text-anchor="end">${format(value, 1)}</text>`).join('');
  return `<svg class="chart" role="img" aria-label="${escape(label)}" viewBox="0 0 490 208">
    <text class="tick" x="53" y="20">${escape(label)}</text>
    ${grid}<path class="chart-axis" d="M53 44V174H456"/>
    <path d="${path}" fill="none" stroke="var(--steel-mid, #526d79)" stroke-width="2"/>
    ${points.map(point => point.value == null ? '' : `<circle cx="${x(point.date)}" cy="${y(point.value)}" r="2"
      fill="var(--steel-mid, #526d79)"><title>${escape(point.date)} · ${format(point.value, 2)}</title></circle>`).join('')}
    <text class="tick" x="53" y="196">${escape(points[0].date)}</text>
    <text class="tick" text-anchor="end" x="456" y="196">${escape(points.at(-1)!.date)}</text>
  </svg>`;
}

function crosstab(data: Extract<ChartData, { kind: 'crosstab_heatmap' | 'bar' }>['data']) {
  const [rowAxis, colAxis] = data.dimensions;
  const rows = [...new Set(data.groups.map(group => group.keys[0]))];
  const columns = colAxis ? [...new Set(data.groups.map(group => group.keys[1]))] : ['Qüsur payı'];
  const max = Math.max(...data.groups.map(group => group.rate)) || 1;
  const byKey = new Map(data.groups.map(group => [group.keys.join('|'), group]));
  const label = { material_lot_id: 'Material partiyası', shift: 'Növbə', operator_id: 'Operator' };
  return `<div class="provenance" tabindex="0"><table>
    <thead><tr><th scope="col">${escape(label[rowAxis as keyof typeof label] ?? rowAxis ?? 'Qrup')}</th>
      ${columns.map(column => `<th scope="col">${escape(column)}</th>`).join('')}</tr></thead>
    <tbody>${rows.map(row => `<tr><th scope="row">${escape(row)}</th>${columns.map(col => {
      const group = byKey.get(colAxis ? [row, col].join('|') : row);
      if (!group) return '<td>—</td>';
      return `<td class="num" style="background:rgba(171,55,42,${0.25 * group.rate / max})"
        title="${group.count == null ? '' : `${group.count} ədəd`}">${percentage(group.rate, 2)}</td>`;
    }).join('')}</tr>`).join('')}</tbody>
  </table></div>`;
}

export function chartSection(chart: ChartData) {
  switch (chart.kind) {
    case 'kitagawa_waterfall':
      return `<section class="evidence-section">
        <h3>${az.waterfall} <span class="entity-id">Kitagawa</span></h3>
        ${waterfall(chart.data)}<p class="reconciliation mono">${reconciliation(chart.data)}</p>
        ${chart.data.kpi.unit !== az.runUnit ? '' : `<div class="evidence-heading"><h3>${az.slope}</h3>
          ${chart.data.simpson ? `<span class="verdict-stamp" title="${az.simpson}">${az.mixStamp}</span>` : ''}</div>
          ${slopegraph(chart.data)}<h3>${az.skuShares}</h3>
          <div data-mix-shares>${shareComparison(chart.data)}</div>`}
      </section>`;
    case 'lmdi_bridge': {
      const { baseline, current, availability, performance, quality } = chart.data;
      return `<section class="evidence-section"><h3>Avadanlıq səmərəliliyinin bölgüsü <span class="entity-id">LMDI</span></h3>
        ${bridge('OEE', '%', baseline, current, [
          { name: 'İşlək vaxt', value: availability }, { name: 'Sürət', value: performance },
          { name: 'Keyfiyyət', value: quality },
        ], (value, effect) => effect ? number(value * 100, 2) + ' f.b.' : percentage(value, 2))}</section>`;
    }
    case 'daily_series':
      return `<section class="evidence-section"><h3>Gündəlik göstəricilər</h3>${dailySeries(chart.data)}</section>`;
    case 'crosstab_heatmap':
      return `<section class="evidence-section"><h3>Qüsur payının qruplar üzrə bölgüsü</h3>${crosstab(chart.data)}</section>`;
    case 'bar': {
      const max = Math.max(...chart.data.groups.map(group => Math.abs(group.rate))) || 1;
      return `<section class="evidence-section"><h3>${escape(chart.data.label)}</h3>${chart.data.groups.slice(0, 12).map(group => {
        const label = group.keys.join(' · ');
        return `<div class="comparison-row"><span>${escape(label)}</span>
          <meter aria-label="${escape(label)}" min="0" max="${max}" value="${Math.abs(group.rate)}"></meter>
          <strong class="num">${chart.data.percent ? percentage(group.rate, 2) : number(group.rate, 3)}</strong></div>`;
      }).join('')}</section>`;
    }
  }
}
