import { readFile, mkdir, writeFile } from 'node:fs/promises';

const source = new URL('../../data/synthetic/kaspia_v1/', import.meta.url);
const output = new URL('../public/data/', import.meta.url);

// Handles quoted fields, embedded commas, newlines, doubled quotes, and UTF-8 BOM.
function parseCsv(text) {
  const records = [];
  let row = [];
  let cell = '';
  let quoted = false;
  const input = text.replace(/^\uFEFF/, '').replace(/\r\n/g, '\n');
  for (let i = 0; i < input.length; i++) {
    const char = input[i];
    if (char === '"') {
      if (quoted && input[i + 1] === '"') {
        cell += '"';
        i++;
      } else {
        quoted = !quoted;
      }
    } else if (!quoted && (char === ',' || char === '\n')) {
      row.push(cell.trim());
      cell = '';
      if (char === '\n') {
        if (row.some(Boolean)) records.push(row);
        row = [];
      }
    } else {
      cell += char;
    }
  }
  row.push(cell.trim());
  if (row.some(Boolean)) records.push(row);
  const [headers = [], ...rows] = records;
  return rows.map(record => Object.fromEntries(headers.map((key, i) => [key, record[i] ?? ''])));
}

async function readTable(name) {
  try {
    return parseCsv(await readFile(new URL(name, source), 'utf8'));
  } catch (error) {
    if (error.code !== 'ENOENT') throw error;
    console.warn(`Missing ${name}; continuing with available plant entities.`);
    return [];
  }
}

const [machineRows, productRows, routingRows] = await Promise.all([
  readTable('machines.csv'),
  readTable('products.csv'),
  readTable('routings.csv'),
]);
const first = (row, ...keys) => keys.map(key => row[key]).find(Boolean) || '';
const machines = new Map();
const lines = new Map();
const skus = new Map();

function addLine(id, name) {
  if (id && (!lines.has(id) || name)) lines.set(id, { id, name: name || id });
}

for (const row of machineRows) {
  const id = first(row, 'machine_id', 'machineId', 'id');
  const lineId = first(row, 'line_id', 'lineId');
  if (!id) continue;
  addLine(lineId, first(row, 'line_name', 'lineName'));
  machines.set(id, {
    id, lineId, kind: first(row, 'machine_type', 'kind', 'type') || 'machine',
    upstreamId: first(row, 'upstream_machine_id', 'upstreamId') || null,
  });
}
for (const row of productRows) {
  const id = first(row, 'sku_id', 'skuId', 'sku', 'id');
  const lineId = first(row, 'line_id', 'lineId');
  if (!id) continue;
  addLine(lineId, '');
  skus.set(id, { id, lineId, description: first(row, 'description', 'name'), family: first(row, 'product_family', 'family') });
}
const routings = routingRows.flatMap(row => {
  const machineId = first(row, 'machine_id', 'machineId');
  const skuId = first(row, 'sku_id', 'skuId', 'sku');
  if (!machines.has(machineId) || !skus.has(skuId)) return [];
  const cycle = first(row, 'ideal_cycle_min', 'idealCycleMin');
  return [{ machineId, skuId, idealCycleMin: cycle && Number.isFinite(Number(cycle)) ? Number(cycle) : null }];
});

const orderedLines = [...lines.values()].sort((a, b) => a.id.localeCompare(b.id, 'en', { numeric: true }));
const zones = [
  { id: 'raw-stock', kind: 'raw_stock', position: 'start' },
  { id: 'wip-rack', kind: 'wip_rack', position: 'between', lineId: 'L2', afterMachine: 'M201', beforeMachine: 'M202' },
  { id: 'cure-rack', kind: 'cure_rack', position: 'between', lineId: 'L3', afterMachine: 'M301', beforeMachine: 'M302' },
  { id: 'seal-kit-store', kind: 'seal_kit_store', position: 'side', lineId: 'L2', beforeMachine: 'M201' },
  { id: 'shipping', kind: 'shipping_dock', position: 'end' },
].filter(zone => (!zone.lineId || lines.has(zone.lineId)) &&
  (!zone.afterMachine || machines.has(zone.afterMachine)) && (!zone.beforeMachine || machines.has(zone.beforeMachine)));

const flowEdges = [];
const path = ['raw-stock', ...orderedLines.map(line => line.id), 'shipping'];
for (let i = 1; i < path.length; i++) flowEdges.push({ from: path[i - 1], to: path[i], kind: 'main' });
for (const machine of machines.values()) {
  if (!machines.has(machine.upstreamId)) continue;
  const buffer = zones.find(zone => zone.afterMachine === machine.upstreamId && zone.beforeMachine === machine.id);
  if (buffer) {
    flowEdges.push({ from: machine.upstreamId, to: buffer.id, kind: 'internal' }, { from: buffer.id, to: machine.id, kind: 'internal' });
  } else {
    flowEdges.push({ from: machine.upstreamId, to: machine.id, kind: 'internal' });
  }
}
for (const zone of zones.filter(zone => zone.position === 'side')) {
  flowEdges.push({ from: zone.id, to: zone.beforeMachine, kind: 'feed' });
}

const plant = {
  lines: orderedLines,
  machines: [...machines.values()],
  skus: [...skus.values()],
  routings,
  zones,
  flowEdges,
};
await mkdir(output, { recursive: true });
await writeFile(new URL('plant.json', output), JSON.stringify(plant, null, 2) + '\n');
console.log(`Plant topology: ${plant.lines.length} lines, ${plant.machines.length} machines, ${plant.skus.length} SKUs.`);
