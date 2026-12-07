export interface Line { id: string; name: string }
export interface Machine { id: string; lineId: string; kind: string; upstreamId: string | null }
export interface Sku { id: string; lineId: string }
export interface Routing { machineId: string; skuId: string; idealCycleMin: number | null }
export interface Zone {
  id: string;
  kind: string;
  position: 'start' | 'end' | 'between' | 'side';
  lineId?: string;
  afterMachine?: string;
  beforeMachine?: string;
}
export interface FlowEdge { from: string; to: string; kind: 'main' | 'internal' | 'feed' }
export interface PlantData {
  lines: Line[];
  machines: Machine[];
  skus: Sku[];
  routings: Routing[];
  zones: Zone[];
  flowEdges: FlowEdge[];
}

type Row = Record<string, unknown>;
const rows = (value: unknown): Row[] => Array.isArray(value)
  ? value.filter((row): row is Row => !!row && typeof row === 'object') : [];
const str = (row: Row, ...keys: string[]) => {
  for (const key of keys) {
    const value = row[key];
    if (typeof value === 'string' && value.trim()) return value.trim();
  }
  return '';
};
const unique = <T extends { id: string }>(entities: T[]) =>
  [...new Map(entities.filter(item => item.id).map(item => [item.id, item])).values()];

export function normalizePlant(input: unknown): PlantData {
  const raw = (input && typeof input === 'object' ? input : {}) as Row;
  const lines = unique(rows(raw.lines).map(line => ({
    id: str(line, 'id', 'line_id'), name: str(line, 'name', 'line_name'),
  })));
  const machines = unique(rows(raw.machines).map(machine => ({
    id: str(machine, 'id', 'machine_id'),
    lineId: str(machine, 'lineId', 'line_id'),
    kind: str(machine, 'kind', 'machine_type') || 'machine',
    upstreamId: str(machine, 'upstreamId', 'upstream_machine_id') || null,
  })));
  const skus = unique(rows(raw.skus ?? raw.products).map(sku => ({
    id: str(sku, 'id', 'sku_id'), lineId: str(sku, 'lineId', 'line_id'),
  })));
  const lineIds = new Set(lines.map(line => line.id));
  for (const entity of [...machines, ...skus]) {
    if (!entity.lineId || lineIds.has(entity.lineId)) continue;
    lines.push({ id: entity.lineId, name: entity.lineId });
    lineIds.add(entity.lineId);
  }
  if (machines.some(machine => !machine.lineId)) {
    const lineId = lines.find(line => line.id === 'UNASSIGNED')?.id ?? 'UNASSIGNED';
    if (!lineIds.has(lineId)) lines.push({ id: lineId, name: '' });
    for (const machine of machines) if (!machine.lineId) machine.lineId = lineId;
  }
  const routings = rows(raw.routings).flatMap(row => {
    const machineId = str(row, 'machineId', 'machine_id');
    const skuId = str(row, 'skuId', 'sku_id');
    if (!machineId || !skuId) return [];
    const cycle = row.idealCycleMin ?? row.ideal_cycle_min;
    const idealCycleMin = cycle != null && cycle !== '' && Number.isFinite(Number(cycle)) ? Number(cycle) : null;
    return [{ machineId, skuId, idealCycleMin }];
  });
  const zones = unique(rows(raw.zones).map(zone => {
    const position = str(zone, 'position');
    return {
      id: str(zone, 'id', 'zone_id'), kind: str(zone, 'kind', 'type'),
      position: (position === 'start' || position === 'end' || position === 'between' ? position : 'side') as Zone['position'],
      lineId: str(zone, 'lineId', 'line_id') || undefined,
      afterMachine: str(zone, 'afterMachine', 'after_machine') || undefined,
      beforeMachine: str(zone, 'beforeMachine', 'before_machine') || undefined,
    };
  }));
  const flowEdges = rows(raw.flowEdges ?? raw.flow_edges).flatMap(edge => {
    const from = str(edge, 'from');
    const to = str(edge, 'to');
    const kind = str(edge, 'kind');
    if (!from || !to) return [];
    return [{ from, to, kind: (kind === 'internal' || kind === 'feed' ? kind : 'main') as FlowEdge['kind'] }];
  });

  const byId = new Map(lines.map(line => [line.id, line]));
  const after = new Map(flowEdges.filter(edge => edge.kind === 'main').map(edge => [edge.from, edge.to]));
  const head = zones.find(zone => zone.position === 'start')?.id;
  const visited = new Set<string>();
  const ordered: Line[] = [];
  for (let id = head && after.get(head); id && !visited.has(id); id = after.get(id)) {
    visited.add(id);
    const line = byId.get(id);
    if (line) ordered.push(line);
  }
  return { lines: [...ordered, ...lines.filter(line => !visited.has(line.id))], machines, skus, routings, zones, flowEdges };
}

export async function loadPlant(): Promise<PlantData> {
  try {
    const response = await fetch(`${import.meta.env.BASE_URL}data/plant.json`);
    if (response.ok && response.headers.get('content-type')?.includes('json')) return normalizePlant(await response.json());
  } catch {
    // The audit and evidence drawer remain available when plant data is absent.
  }
  return normalizePlant(null);
}
