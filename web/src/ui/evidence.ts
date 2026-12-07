import {
  entityIds, evidenceFormula, evidencePeriod, toolLabels, type AuditResult, type BriefingIncident,
} from '../api/adapters';
import type { Evidence } from '../api/client';
import { az } from '../i18n/az';
import { chartSection, icon, mixControl, symbol } from './charts';
import { escape } from './html';
import { entityTag, namedEntity } from './names';

interface EvidenceTrace {
  id: string;
  text?: string;
  item?: Evidence;
  missing?: boolean;
}

export function evidenceTable(items: readonly Evidence[]) {
  if (!items.length) return '';
  const columns = az.column;
  return `<section class="evidence-section">
    <h3>${az.sourceTable}</h3>
    <div class="provenance" tabindex="0">
      <table>
        <thead><tr><th scope="col">${columns.source}</th><th scope="col">${columns.period}</th>
          <th scope="col">${columns.metric}</th><th scope="col">${columns.segment}</th>
          <th scope="col">${columns.formula}</th><th scope="col">Ölçülər</th></tr></thead>
        <tbody>${items.map(item => `<tr id="claim-${escape(item.evidence_id)}">
          <td>${item.source.files.map(file => `<code>${escape(file)}</code>`).join('<br>')}
            <br><b>${new Intl.NumberFormat('az').format(item.source.rows)} ${az.rowCount}</b>
            ${entityTag(item.evidence_id)}</td>
          <td>${escape(evidencePeriod(item) || '—')}</td>
          <td>${escape(toolLabels[item.tool] ?? item.tool)}</td>
          <td>${entityIds(item).map(entity => namedEntity(entity, 'short')).join('<br>') || '—'}</td>
          <td>${escape(evidenceFormula(item) ?? '—')}</td>
          <td><details class="copy-more"><summary>Nəticəyə bax</summary>
            <pre style="max-width:24rem;white-space:pre-wrap;overflow-wrap:anywhere">${escape(JSON.stringify(item.result, null, 2))}</pre>
          </details></td>
        </tr>`).join('')}</tbody>
      </table>
    </div>
  </section>`;
}

export function evidenceSheet(incident: BriefingIncident, audit: AuditResult | undefined, weight: number, trace?: EvidenceTrace) {
  const evidence = trace ? trace.item ? [trace.item] : [] : [...(audit?.evidence.values() ?? [])];
  const verification = audit?.report.verification;
  const unavailable = trace ? trace.missing ? [trace.id] : [] : audit?.unavailable ?? [];
  const loading = trace ? !trace.item && !trace.missing : audit?.loading;
  return `<div class="sheet-header"><span class="eyebrow">${icon('evidence')} ${az.evidence}</span>
      <button class="icon-button" data-action="close-evidence" aria-label="${az.close}">${symbol('close')}</button></div>
    <div class="sheet-content">
      <p class="result-location">${escape(incident.where)} ${entityTag(incident.target.entity)}</p>
      <h2 id="evidence-title">${trace ? az.evidenceMore : 'Nəticə necə yoxlanıldı?'}</h2>
      ${trace?.text ? `<p>${escape(trace.text)}</p>` : ''}
      ${loading ? '<p class="quiet-note" role="status">Sübutlar yüklənir…</p>' : ''}
      ${!trace && audit ? audit.charts.map(chart => `${chartSection(chart)}
        <p><button class="trace-link" data-action="trace" data-id="${escape(chart.evidence.evidence_id)}">${az.evidenceMore}</button></p>`).join('') : ''}
      ${!trace && audit?.mix ? mixControl('evidence', audit.mix, weight) : ''}
      ${!trace && audit && !loading && audit.charts.length < audit.report.charts.length
        ? '<p class="quiet-note">Bəzi qrafiklər üçün məlumat əlçatan deyil.</p>' : ''}
      ${evidenceTable(evidence)}
      ${unavailable.length ? `<p class="quiet-note">Əlçatan olmayan sübutlar · ${unavailable.map(entityTag).join(' ')}</p>` : ''}
      ${!trace && verification ? `<section class="evidence-section"><h3>Hesabatın yoxlanması</h3>
        <p>${verification.claims_checked} sübut istinadı · ${verification.digits_checked} rəqəm yoxlanıb</p>
        ${verification.failed.length ? `<p>${verification.failed.length} yoxlama qeydi</p>` : ''}
      </section>` : ''}
      <p class="caveat">${icon('caveat')} ${az.caveat}</p>
    </div>`;
}
