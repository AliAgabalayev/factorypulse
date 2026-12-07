import { az } from '../i18n/az';

interface Segment {
  sku: string;
  ideal_cycle_min?: number;
  baselineShare: number;
  currentShare: number;
  baselineRate: number;
  currentRate: number;
}

interface KitagawaFixture {
  meta: { mock: true };
  kpi: { name?: string; label_az?: string; unit: string; baseline: number; current: number };
  segments: Segment[];
  effects: {
    rate: number;
    mix: number;
    interaction?: number;
    display_4dp?: { baseline: number; rate: number; mix: number; current: number };
  };
  scrap?: { baseline_pct: number; current_pct: number };
  secondary?: {
    F2_M102_availability: { baseline: number; current: number };
    F4_M202: { lot_reject_pct: number; other_lots_reject_pct: number };
    F5_M302_performance: { baseline: number; current: number };
  };
}

// MOCK fallback for a checkout that predates the worker's fixture.
const fallback: KitagawaFixture = {
  meta: { mock: true },
  kpi: { name: az.evidenceRows.rate, unit: az.runUnit, baseline: 18.6255, current: 15.890484 },
  segments: [
    { sku: 'VB-STD', ideal_cycle_min: 2, baselineShare: 0.5, currentShare: 0.37, baselineRate: 27, currentRate: 27.945 },
    { sku: 'VB-MED', baselineShare: 0.3, currentShare: 0.24, baselineRate: 13.425, currentRate: 13.8949 },
    { sku: 'VB-HPX', ideal_cycle_min: 10, baselineShare: 0.2, currentShare: 0.39, baselineRate: 5.49, currentRate: 5.6822 },
  ],
  effects: { rate: 0.594647, mix: -3.329663 },
};
const modules = import.meta.glob('./kitagawa.mock.json', { eager: true, import: 'default' });
const candidate = modules['./kitagawa.mock.json'] as KitagawaFixture | undefined;
export const fixture = candidate?.meta?.mock && candidate.segments?.length ? candidate : fallback;
export const hpx = fixture.segments.find(segment => segment.sku === 'VB-HPX') ?? fallback.segments[2];
export const change = fixture.kpi.current / fixture.kpi.baseline - 1;
export const skuChange = hpx.currentRate / hpx.baselineRate - 1;
// Scripted machine-level readouts for the synthetic L1 verdict.
export const machineRateChanges = { M101: 0.035, M102: 0.035 };
export const scrap = fixture.scrap ?? { baseline_pct: 1.5267, current_pct: 1.9245 };
export const secondary = fixture.secondary ?? {
  F2_M102_availability: { baseline: 0.915, current: 0.78 },
  F4_M202: { lot_reject_pct: 9.5, other_lots_reject_pct: 1.8 },
  F5_M302_performance: { baseline: 0.88, current: 0.83 },
};

export function number(value: number, digits = 1) {
  return value.toFixed(digits).replace('-', '−').replace('.', ',');
}

export function signed(value: number, digits = 1) {
  return (value > 0 ? '+' : '') + number(value, digits);
}

export function percentage(fraction: number, digits = 0) {
  return number(fraction * 100, digits) + '%';
}

export function projectMix(baselineWeight: number) {
  const weight = Math.min(1, Math.max(0, baselineWeight));
  const segments = fixture.segments.map(segment => ({
    sku: segment.sku,
    share: segment.currentShare + (segment.baselineShare - segment.currentShare) * weight,
    rate: segment.currentRate,
  }));
  return { segments, rate: segments.reduce((sum, segment) => sum + segment.share * segment.rate, 0) };
}
