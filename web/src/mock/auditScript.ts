import { incidentFocus, type IncidentCopy } from '../content/incidents';
import type { AgentEvent, EntityRef } from '../agent/events';
import { az } from '../i18n/az';
import { change, fixture, hpx, machineRateChanges, number, percentage, scrap, secondary, signed } from './fixture';

type Phase = Extract<AgentEvent, { kind: 'phase' }>['phase'];
type Status = Extract<AgentEvent, { kind: 'hypothesis' }>['status'];
const line = (id: string): EntityRef => ({ type: 'line', id });
const machine = (id: string): EntityRef => ({ type: 'machine', id });
export type IncidentId = IncidentCopy['id'];
const focusRefs = (id: IncidentId): EntityRef[] => incidentFocus[id].map((entity, index) => {
  if (index === 0) return line(entity);
  return /^M\d+$/u.test(entity) ? machine(entity) : { type: 'buffer', id: entity };
});
const L1 = [line(incidentFocus.mix[0])];
const M101 = [machine('M101')];
const M102 = [machine('M102')];
const M202 = [machine('M202')];
const M302 = [machine('M302')];
const m102 = secondary.F2_M102_availability;
const m302 = secondary.F5_M302_performance;
const availabilityChange = `${az.log.availability} · ${percentage(m102.baseline, 1)} → ${percentage(m102.current, 1)}`;
const speedChange = `${az.caseF5} · ${percentage(m302.baseline)} → ${percentage(m302.current)}`;

const phase = (t: number, next: Phase): AgentEvent => ({ t, kind: 'phase', phase: next, label: az.phase[next] });
const focus = (t: number, entities: EntityRef[], camera: 'plant' | 'line' | 'machine', reason: string): AgentEvent =>
  ({ t, kind: 'focus', entities, camera, reason });
const tool = (t: number, label: keyof typeof az.log, args: Record<string, unknown>, source?: string, rows?: number): AgentEvent =>
  ({ t, kind: 'tool_call', tool: az.log[label] as string, args, source, rows });
const observation = (t: number, text: string, entities: EntityRef[], evidenceId: string): AgentEvent =>
  ({ t, kind: 'observation', text, entities, evidenceId });
const hypothesis = (t: number, id: string, text: string, status: Status): AgentEvent =>
  ({ t, kind: 'hypothesis', id, text, status });
const finding = (t: number, id: string, severity: 'hero' | 'secondary' | 'abstain', evidenceIds: string[]): AgentEvent =>
  ({ t, kind: 'finding', id, severity, evidenceIds });

export const idle = phase(0, 'idle');

// MOCK events. Row counts describe source-file inputs in this scripted demonstration.
const hero: AgentEvent[] = [
  phase(0, 'scan'),
  focus(0, focusRefs('mix'), 'line', az.log.throughput),
  tool(1, 'throughput', { lineId: 'L1' }, 'production_runs.csv', 1264),
  observation(5, `Saatlıq məhsul ${number(fixture.kpi.baseline, 2)}-dən ${number(fixture.kpi.current, 2)}-ə düşüb (${percentage(change, 1)}).`, L1, 'E01'),
  phase(9, 'investigate'),
  hypothesis(9, 'availability', az.log.availabilityHyp, 'open'),
  focus(9, L1, 'line', az.log.availability),
  tool(11, 'availability', { machineIds: ['M101', 'M102'] }, 'production_runs.csv', 1264),
  observation(16, az.log.availabilityResult, [...M101, ...M102], 'E02'),
  hypothesis(17, 'availability', az.log.availabilityHyp, 'ruled_out'),
  focus(19, M102, 'machine', az.log.downtime),
  tool(20, 'downtime', { machineIds: ['M101', 'M102'] }, 'downtime_events.csv', 2632),
  observation(25, az.log.downtimeResult, M102, 'E03'),
  focus(28, L1, 'line', az.log.scrap),
  hypothesis(28, 'scrap', az.log.scrapHyp, 'open'),
  tool(29, 'scrap', { lineId: 'L1' }, 'quality_rejects.csv', 1531),
  observation(34, az.log.scrapResult(percentage(scrap.baseline_pct / 100, 2), percentage(scrap.current_pct / 100, 2)), L1, 'E04'),
  hypothesis(35, 'scrap', az.log.scrapHyp, 'ruled_out'),
  phase(38, 'decompose'),
  hypothesis(39, 'mix', az.log.mixHyp, 'open'),
  focus(39, [...L1, { type: 'sku', id: 'VB-HPX' }], 'line', az.log.mix),
  tool(40, 'mix', { lineId: 'L1', groupBy: 'sku_id' }, 'production_runs.csv', 1264),
  observation(46, az.log.mixResult(percentage(hpx.baselineShare), percentage(hpx.currentShare)), L1, 'E05'),
  tool(48, 'orders', { sku: 'VB-HPX' }, 'production_orders.csv', 136),
  observation(52, az.log.ordersResult, L1, 'E06'),
  tool(54, 'effect', { lineId: 'L1', method: 'Kitagawa' }, 'production_runs.csv', 1264),
  observation(57, az.log.effectResult(signed(fixture.effects.rate, 2), signed(fixture.effects.mix, 2)), L1, 'E07'),
  hypothesis(58, 'mix', az.log.mixHyp, 'supported'),
  finding(59.5, 'F1', 'hero', ['E01', 'E04', 'E05', 'E06', 'E07']),
  {
    t: 60, kind: 'phase', phase: 'verdict', label: az.phase.verdict,
    machineValues: Object.fromEntries(Object.entries(machineRateChanges).map(([id, change]) => [id, `${signed(change * 100)}%`])),
  },
];

export const incidentTargets: Record<IncidentId, { line: string; entity: string }> = {
  mix: { line: incidentFocus.mix[0], entity: incidentFocus.mix[0] },
  cooling: { line: incidentFocus.cooling[0], entity: incidentFocus.cooling[1] },
  leak: { line: incidentFocus.leak[0], entity: incidentFocus.leak[1] },
  packing: { line: incidentFocus.packing[0], entity: incidentFocus.packing[1] },
};
export const auditScripts: Record<IncidentId, readonly AgentEvent[]> = {
  mix: hero,
  cooling: [
    phase(0, 'scan'), focus(0, focusRefs('cooling'), 'machine', az.log.availability),
    tool(1, 'compare', { machineId: 'M102' }, 'production_runs.csv', 1264),
    observation(5, availabilityChange, M102, 'E20'),
    phase(8, 'investigate'), hypothesis(8, 'coolant', az.log.f2Hyp, 'open'),
    tool(9, 'downtime', { machineId: 'M102' }, 'downtime_events.csv', 2632),
    observation(11, az.log.f2Downtime, M102, 'E22'),
    tool(13, 'ordersF2', { machineId: 'M102' }, 'maintenance_work_orders.csv', 86),
    observation(17, az.log.f2Result, M102, 'E21'), focus(17, M102, 'machine', availabilityChange),
    hypothesis(20, 'coolant', az.log.f2Hyp, 'supported'),
    finding(30, 'F2', 'secondary', ['E20', 'E22', 'E21']), phase(30, 'verdict'),
  ],
  leak: [
    phase(0, 'scan'), focus(0, focusRefs('leak'), 'machine', az.log.scrap),
    tool(1, 'shifts', { machineId: 'M202' }, 'quality_rejects.csv', 1531),
    observation(5, az.log.f4ShiftResult, M202, 'E41'),
    phase(8, 'investigate'), hypothesis(8, 'shift', az.log.f4Hyp, 'open'),
    hypothesis(11, 'lot', az.log.f4LotHyp, 'open'),
    phase(14, 'decompose'),
    tool(14, 'lots', { machineId: 'M202', groupBy: 'lot_id' }, 'material_receipts.csv', 63),
    observation(22, az.log.f4LotResult, M202, 'E42'),
    hypothesis(24, 'shift', az.log.f4Hyp, 'ruled_out'), hypothesis(24, 'lot', az.log.f4LotHyp, 'supported'),
    focus(27, M202, 'machine', az.log.lots),
    finding(35, 'F4', 'secondary', ['E41', 'E42']), phase(35, 'verdict'),
  ],
  packing: [
    phase(0, 'scan'), focus(0, focusRefs('packing'), 'machine', az.caseF5),
    tool(1, 'compare', { machineId: 'M302' }, 'production_runs.csv', 1264),
    observation(5, speedChange, M302, 'E50'),
    phase(8, 'investigate'), hypothesis(8, 'speed', az.log.f5Hyp, 'open'),
    tool(10, 'plc', { machineId: 'M302' }),
    observation(17, az.log.f5Result, M302, 'E51'),
    focus(17, M302, 'machine', speedChange),
    hypothesis(19, 'speed', az.log.f5Hyp, 'abstain'),
    finding(20, 'F5', 'abstain', ['E50', 'E51']), phase(20, 'verdict'),
  ],
};
