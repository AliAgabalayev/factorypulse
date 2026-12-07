import { glossary } from '../content/glossary';
import { uiCopy } from '../content/incidents';
import { az } from '../i18n/az';
import { entityIds, formatReportNumber, number, percentage, signed, type AuditResult, type BriefingIncident } from '../api/adapters';
import type { CeoReportExtension } from './ceo-report';
import { evidenceTable } from './evidence';
import { escape } from './html';
import { entityTag, namedEntity } from './names';

type ReportWithCeo = AuditResult['report'] & CeoReportExtension & {
  unknowns: string | string[];
};

const styles = `
  :root { color-scheme: light; --rule-hairline: #d3cec4; color: #181b1e; background: #ece9e2; font: 16px/1.42 system-ui, sans-serif; }
  * { box-sizing: border-box; }
  body { margin: 0; padding: 28px 18px; }
  main { width: min(100%, 930px); margin: auto; padding: clamp(18px, 5vw, 48px); background: #f6f4ef; border: 1px solid var(--rule-hairline); }
  header { border-bottom: 2px solid #181b1e; padding-bottom: 17px; }
  .title-block { display: grid; grid-template-columns: 1fr auto; border: 1px solid #181b1e; margin-bottom: 10px; }
  .title-block-main { padding: 10px 12px; border-right: 1px solid #181b1e; }
  .brand { font: bold .75rem ui-monospace, monospace; letter-spacing: .07em; text-transform: uppercase; color: #474e56; }
  .report-problem { color: #474e56; }
  .report-problem strong { margin-right: 5px; }
  .title-block-meta { display: grid; align-content: space-between; padding: 10px; gap: 8px; font-size: .82rem; }
  .demo { display: inline-block; font-size: .78rem; color: #6e4115; padding: 4px 7px; border: 1px dashed #a6631b; background: #f6ede0; }
  h1 { font: 600 clamp(1.6rem, 3.3vw, 2.3rem)/1.14 Georgia, serif; margin: 5px 0 0; }
  h2 { font-size: 1.14rem; margin: 0 0 7px; }
  h3 { font-size: 1.05rem; margin: 0 0 7px; }
  p, ul, ol { margin: 0; }
  p + p { margin-top: 7px; }
  ul { padding-left: 18px; }
  li + li { margin-top: 4px; }
  section { padding-top: 14px; margin-top: 15px; border-top: 1px solid var(--rule-hairline); }
  .report-summary { margin-top: 0; border-top: 0; }
  .report-summary h1 { margin-bottom: 10px; }
  .report-meta, footer { color: #474e56; font-size: .83rem; }
  .summary-band { border-left: 3px solid #181b1e; padding: 8px 11px; background: #e7e4dc; }
  .summary-band.abstain { border: 1px dashed #a6631b; background: #f6ede0; }
  .verdict { font-weight: 650; }
  code, .num { font: .88em ui-monospace, monospace; font-variant-numeric: tabular-nums; }
  .entity-id { display: inline-block; border: 1px solid var(--rule-hairline); padding: 0 3px; color: #474e56; white-space: nowrap; }
  .provenance { overflow-x: auto; }
  table { border-collapse: collapse; width: 100%; margin-top: 7px; text-align: left; font-size: .85rem; }
  th, td { border-bottom: 1px solid var(--rule-hairline); padding: 6px 8px; vertical-align: top; }
  th { background: #e7e4dc; }
  th[scope=row] { background: transparent; font-weight: 600; }
  td code { overflow-wrap: anywhere; }
  .provenance td:first-child { width: 22%; }
  .exact { margin-top: 8px; }
  .glossary-notes { display: grid; grid-template-columns: 1fr; margin: 0; gap: 4px; }
  .definition { display: grid; grid-template-columns: minmax(160px, 36%) 1fr; gap: 10px; border-bottom: 1px solid var(--rule-hairline); padding: 6px 0; }
  .definition dt { font-weight: 650; } .definition dd { margin: 0; color: #474e56; }
  @media (max-width: 585px) {
    .title-block, .definition { grid-template-columns: 1fr; }
    .title-block-main { border-right: 0; border-bottom: 1px solid #181b1e; }
  }
  footer { margin-top: 18px; padding-top: 9px; border-top: 2px solid #181b1e; }
  @page { size: A4 portrait; margin: 14mm 15mm; }
  @media print {
    :root { color: #151515; background: white; font-size: 10pt; }
    body, main { padding: 0; margin: 0; width: 100%; border: 0; background: white; }
    h1 { font-size: 24pt; } h1, h2, h3 { break-after: avoid; }
    table { font-size: 9pt; } thead { display: table-header-group; }
    tr, li, .definition, .title-block, .summary-band { break-inside: avoid; }
    .report-meta, footer { font-size: 9pt; }
    .demo { color: #151515; background: white; border-color: #555; }
    .provenance { overflow: visible; }
  }
`;

function table(columns: string[], rows: { label: string; values: string[] }[]) {
  return `<table><thead><tr>${columns.map(column => `<th scope="col">${escape(column)}</th>`).join('')}</tr></thead>
    <tbody>${rows.map(row => `<tr><th scope="row">${row.label}</th>${row.values.map(value => `<td class="num">${escape(value)}</td>`).join('')}</tr>`).join('')}</tbody></table>`;
}

function findings(audit: AuditResult) {
  return audit.charts.map(chart => {
    const { evidence } = chart;
    if (chart.kind === 'kitagawa_waterfall') {
      const { kpi, effects, segments } = chart.data;
      const format = kpi.unit === 'pay' ? percentage : number;
      const columns = ['Ölçü', kpi.unit];
      const rows = [
        { label: az.baseline, values: [format(kpi.baseline, 4)] },
        { label: az.rateEffect, values: [format(effects.rate, 4)] },
        { label: az.mixEffect, values: [format(effects.mix, 4)] },
        { label: az.current, values: [format(kpi.current, 4)] },
      ];
      return `<section><h2>Sürət və çeşid bölgüsü ${entityTag('Kitagawa')} ${entityTag(evidence.evidence_id)}</h2>
        ${table(columns, rows)}${table(['Məhsul', 'Əvvəl', 'İndi', 'Pay'], segments.map(segment => ({
          label: namedEntity(segment.sku), values: [format(segment.baselineRate, 2), format(segment.currentRate, 2),
            `${percentage(segment.baselineShare)} → ${percentage(segment.currentShare)}`],
        })))}</section>`;
    }
    if (chart.kind === 'lmdi_bridge') {
      const { baseline, current, availability, performance, quality } = chart.data;
      return `<section><h2>Avadanlıq səmərəliliyinin bölgüsü ${entityTag('LMDI')} ${entityTag(evidence.evidence_id)}</h2>
        ${table(['Ölçü', 'Dəyər'], [
          { label: az.baseline, values: [percentage(baseline, 2)] },
          { label: 'İşlək vaxt təsiri', values: [signed(availability * 100, 2) + ' faiz bəndi'] },
          { label: 'Sürət təsiri', values: [signed(performance * 100, 2) + ' faiz bəndi'] },
          { label: 'Keyfiyyət təsiri', values: [signed(quality * 100, 2) + ' faiz bəndi'] },
          { label: az.current, values: [percentage(current, 2)] },
        ])}</section>`;
    }
    return '';
  }).join('');
}

export function renderReport(incident: BriefingIncident, auditId: string, audit: AuditResult,
  mode: string, baselinePeriod?: string, currentPeriod?: string) {
  const report = audit.report as unknown as ReportWithCeo;
  const { entity, line } = incident.target;
  const entities = [...new Set([line, entity])];
  const terms = [...new Set([...entities, ...[...audit.evidence.values()].flatMap(entityIds)])];
  const citations = (ids: string[]) => ids.map(entityTag).join(' ');
  const abstain = report.verdict_badge?.level === 'müəyyən edilmədi' || report.possible_cause.confidence === 'insufficient';
  const numbers = Object.entries(report.numbers);
  const unknownsList = Array.isArray(report.unknowns)
    ? report.unknowns.filter(Boolean)
    : report.unknowns ? [report.unknowns] : [];
  const headline = report.headline?.trim() || report.what_happened.text;

  return `<!doctype html>
<html lang="az">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>FactoryPulse · ${escape(incident.title)}</title>
<style>${styles}</style>
</head>
<body><main>
<header>
  <div class="title-block">
    <div class="title-block-main"><p class="brand">${az.plantName} · FactoryPulse</p><h1>${escape(incident.title)}</h1></div>
    <div class="title-block-meta"><span>Audit <code>${escape(auditId)}</code></span>
      <span class="demo">${escape(mode)}</span></div>
  </div>
  <p class="report-meta">${entities.map(id => namedEntity(id)).join(' · ')}</p>
  <p class="report-meta">${escape(currentPeriod)} · Müqayisə dövrü ${escape(baselinePeriod)}</p>
</header>
<section><h2>Nəticə</h2><div class="summary-band"><p class="verdict">${escape(headline)}</p>
  ${headline !== report.what_happened.text && report.what_happened.text ? `<p>${escape(report.what_happened.text)}</p>` : ''}
  ${citations(report.what_happened.claims)}</div></section>
<section><h2>Mümkün səbəb</h2><div class="summary-band${abstain ? ' abstain' : ''}">
  ${abstain ? '<p class="verdict">Səbəb müəyyən edilmədi</p>' : ''}
  ${report.business ? `<p>${escape(report.business)}</p>` : ''}
  ${report.possible_cause.text && report.possible_cause.text !== report.business ? `<p>${escape(report.possible_cause.text)}</p>` : ''}
  ${report.impact?.text ? `<p>${escape(report.impact.text)}${report.impact.evidence_id ? ' ' + entityTag(report.impact.evidence_id) : ''}</p>` : ''}
  ${citations(report.possible_cause.claims)}</div></section>
${report.ruled_out?.length ? `<section><h2>Nə yoxlanıldı və istisna edildi</h2><ul>${report.ruled_out.map(item =>
  `<li><strong>${escape(item.hypothesis)}</strong>${item.why ? ` — ${escape(item.why)}` : ''}</li>`).join('')}</ul></section>` : ''}
${abstain && report.needed_data?.length ? `<section><h2>Lazım olan məlumatlar</h2><ul>${report.needed_data.map(item =>
  `<li>${escape(item)}</li>`).join('')}</ul></section>` : ''}
<section><h2>${uiCopy.nextSteps}</h2>
  <table><thead><tr><th scope="col">Addım</th><th scope="col">Məsul</th><th scope="col">Əsas</th></tr></thead>
  <tbody>${report.next_steps.map(step => `<tr><td>${escape(step.action)}</td><td>${escape(step.owner)}</td>
    <td>${escape(step.why)} ${citations(step.claims)}</td></tr>`).join('')}</tbody></table>
</section>
${numbers.length ? `<section><h2>Yoxlanmış göstəricilər</h2>${table(['Ölçü', 'Dəyər', 'Sübut', 'Yol'],
  numbers.map(([name, item]) => ({ label: escape(name.replaceAll('_', ' ')),
    values: [formatReportNumber(item), item.evidence_id, item.pointer] })))}</section>` : ''}
${findings(audit)}
${evidenceTable([...audit.evidence.values()])}
${audit.unavailable.length ? `<p>Əlçatan olmayan sübutlar · ${citations(audit.unavailable)}</p>` : ''}
<section><h2>Adlar və kodlar</h2><dl class="glossary-notes">${terms.map(id =>
  `<div class="definition"><dt>${namedEntity(id)}</dt><dd>${escape(glossary[id]?.note ?? '')}</dd></div>`).join('')}</dl></section>
<section><h2>${uiCopy.unknowns}</h2>${unknownsList.length > 1
  ? `<ul>${unknownsList.map(item => `<li>${escape(item)}</li>`).join('')}</ul>`
  : `<p>${escape(unknownsList[0] ?? '')}</p>`}<p>${az.caveat}</p></section>
<footer>Mənbə · zavodun sintetik istehsal qeydləri</footer>
</main></body></html>`;
}

export function downloadReport(incident: BriefingIncident, auditId: string, audit: AuditResult,
  mode: string, baselinePeriod?: string, currentPeriod?: string) {
  const blob = new Blob([renderReport(incident, auditId, audit, mode, baselinePeriod, currentPeriod)], { type: 'text/html;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = `factorypulse_${incident.id.replace(/[^a-z0-9_-]/gi, '_')}.html`;
  document.body.append(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
