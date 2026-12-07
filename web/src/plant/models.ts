import * as T from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';

export const steel = {
  cream: 0xd4d4c9, slate: 0x385c59, pale: 0x77928a, base: 0x354542,
  dark: 0x1d2c2b, metal: 0xa7aaa0, amber: 0xc79d43, orange: 0xa7462b,
};

export const paint = (color: number, roughness = 0.72, metalness = 0.08) =>
  new T.MeshStandardMaterial({ color, roughness, metalness });

export function chamfer(width: number, height: number, depth: number, r = 0.12) {
  const half = width / 2;
  const shape = new T.Shape();
  shape.moveTo(-half + r, 0);
  shape.lineTo(half - r, 0);
  shape.lineTo(half, r);
  shape.lineTo(half, height - 2 * r);
  shape.lineTo(half - 2 * r, height);
  shape.lineTo(-half + r, height);
  shape.lineTo(-half, height - r);
  shape.lineTo(-half, r);
  shape.closePath();
  return new T.ExtrudeGeometry(shape, {
    depth: Math.max(0.01, depth - 0.035), bevelEnabled: true, bevelThickness: 0.0175,
    bevelSize: 0.0175, bevelSegments: 2, steps: 1,
  }).translate(0, 0, -depth / 2 + 0.0175);
}

export function mesh(parent: T.Group | T.Scene, geometry: T.BufferGeometry, material: T.Material, x: number, y: number, z: number) {
  const item = new T.Mesh(geometry, material);
  item.position.set(x, y, z);
  item.castShadow = true;
  item.receiveShadow = true;
  parent.add(item);
  return item;
}

export function block(
  parent: T.Group | T.Scene, width: number, height: number, depth: number,
  x: number, y: number, z: number, color: number | T.Material, radius = 0.08,
) {
  return mesh(parent, chamfer(width, height, depth, Math.min(radius, height / 4, width / 4)),
    typeof color === 'number' ? paint(color) : color, x, y, z);
}

function round(parent: T.Group, top: number, bottom: number, length: number, x: number, y: number, z: number, material: T.Material) {
  return mesh(parent, new T.CylinderGeometry(top, bottom, length, 16), material, x, y, z);
}

function indicator(group: T.Group, x: number, y: number, z: number) {
  const metal = paint(steel.dark);
  round(group, 0.035, 0.045, 0.28, x, y + 0.14, z, metal);
  const material = new T.MeshStandardMaterial({ color: 0xcda852, emissive: 0xc29d47, emissiveIntensity: 0.18, roughness: 0.47 });
  const bulb = round(group, 0.075, 0.075, 0.13, x, y + 0.31, z, material);
  bulb.userData.indicator = true;
}

function pallet(group: T.Group, x: number, y: number, z: number, color = steel.amber) {
  for (let slat = -2; slat <= 2; slat++) block(group, 1.24, 0.055, 0.12, x, y + 0.095, z + slat * 0.17, 0x8c7656);
  for (const support of [-0.5, 0, 0.5]) block(group, 0.12, 0.1, 0.87, x + support, y, z, 0x74624a);
  if (color) {
    block(group, 1.04, 0.36, 0.72, x, y + 0.15, z, color);
    for (const band of [-0.3, 0.3]) block(group, 0.04, 0.372, 0.738, x + band, y + 0.15, z, steel.dark);
  }
}

function cnc(group: T.Group) {
  block(group, 3.6, 0.34, 2.32, 0, 0, 0, steel.base);
  block(group, 3.32, 2.47, 2.12, 0, 0.34, 0, steel.cream, 0.24);
  block(group, 0.67, 1.88, 0.13, -1.22, 0.58, 1.08, steel.slate);
  block(group, 1.64, 1.7, 0.16, -0.13, 0.59, 1.1, steel.pale, 0.14);
  block(group, 1.23, 1.13, 0.051, -0.2, 0.96, 1.198, steel.dark, 0.12);
  block(group, 0.06, 0.57, 0.10, 0.44, 0.96, 1.23, steel.metal);
  block(group, 0.61, 0.76, 0.24, 1.17, 1.15, 1.13, steel.dark, 0.05);
  block(group, 0.37, 0.31, 0.025, 1.17, 1.48, 1.265, 0x718b7c);
  for (let i = 0; i < 4; i++) block(group, 0.061, 0.055, 0.027, 0.999 + i * 0.103, 1.34, 1.265, steel.metal);
  block(group, 0.57, 0.29, 0.11, 1.17, 0.72, 1.11, steel.orange);
  indicator(group, 1.16, 2.79, -0.55);
}

function rack(group: T.Group, kind: string) {
  const frame = paint(kind === 'cure_rack' ? steel.dark : steel.slate);
  const shelf = paint(steel.metal, 0.68, 0.36);
  for (const x of [-0.91, 0.91]) {
    for (const z of [-0.41, 0.41]) {
      block(group, 0.10, 1.91, 0.10, x, 0, z, frame);
      block(group, 0.24, 0.085, 0.24, x, 0, z, steel.base);
    }
    for (const y of [0.23, 0.96, 1.76]) block(group, 0.1, 0.095, 0.89, x, y, 0, frame);
  }
  for (const y of [0.24, 0.97, 1.76]) {
    block(group, 1.9, 0.08, 0.85, 0, y, 0, shelf, 0.023);
    for (const x of [-0.49, 0.44]) {
      if (kind === 'cure_rack') round(group, 0.23, 0.22, 0.22, x, y + 0.18, 0, paint(steel.pale));
      else block(group, 0.58, 0.25, 0.53, x, y + 0.09, 0, kind === 'seal_kit_store' ? steel.cream : steel.amber);
    }
  }
}

function assembly(group: T.Group) {
  const frame = paint(steel.slate);
  block(group, 2.8, 0.25, 2.1, 0, 0, 0, steel.base);
  for (const x of [-1.15, 1.15]) for (const z of [-0.74, 0.75]) block(group, 0.16, 2.43, 0.16, x, 0.25, z, frame);
  block(group, 2.53, 0.19, 1.67, 0, 1.02, 0, steel.metal);
  block(group, 2.55, 0.175, 1.69, 0, 2.55, 0, steel.slate);
  const press = paint(steel.cream);
  round(group, 0.23, 0.26, 0.45, -0.36, 1.43, 0, press);
  round(group, 0.16, 0.12, 0.64, -0.36, 2.1, 0, paint(steel.dark));
  block(group, 0.67, 0.51, 0.14, 0.84, 1.57, 0.8, steel.dark);
  block(group, 0.47, 0.27, 0.03, 0.84, 1.72, 0.89, steel.pale);
  for (let i = 0; i < 4; i++) block(group, 0.13, 1.24, 0.13, -1.15, 1.17, -0.68 + i * 0.44, steel.amber);
  indicator(group, 1.0, 2.72, -0.5);
}

function hydro(group: T.Group) {
  const frame = paint(steel.slate);
  block(group, 3.05, 0.31, 2.01, 0, 0, 0, steel.base);
  for (const x of [-1.3, 1.3]) for (const z of [-0.71, 0.71]) block(group, 0.14, 1.65, 0.14, x, 0.3, z, frame);
  block(group, 2.75, 0.18, 1.52, 0, 0.98, 0, steel.metal);
  const press = round(group, 0.51, 0.51, 1.72, -0.23, 1.53, 0, paint(steel.cream, 0.53, 0.3));
  press.rotation.z = Math.PI / 2;
  for (const x of [-1.0, 0.58]) {
    const flange = round(group, 0.61, 0.61, 0.18, x, 1.53, 0, paint(steel.slate));
    flange.rotation.z = Math.PI / 2;
  }
  block(group, 0.57, 0.91, 0.61, 1.03, 1.05, 0.35, steel.dark);
  block(group, 0.39, 0.24, 0.026, 1.03, 1.62, 0.68, steel.pale);
  indicator(group, 1.03, 1.97, 0.35);
}

function powder(group: T.Group) {
  block(group, 4.2, 0.25, 2.04, 0, 0, 0, steel.base);
  block(group, 3.92, 2.32, 1.92, 0, 0.24, 0, steel.cream, 0.28);
  block(group, 4.06, 0.23, 1.91, 0, 2.29, 0, steel.slate);
  block(group, 1.99, 1.52, 0.1, 0.1, 0.47, 0.98, steel.slate, 0.24);
  block(group, 1.58, 1.17, 0.06, 0.1, 0.58, 1.03, steel.dark, 0.21);
  for (const x of [-0.39, 0.11, 0.61]) round(group, 0.14, 0.14, 0.48, x, 1.13, 1.08, paint(steel.pale));
  for (const x of [-0.96, 0.9]) round(group, 0.28, 0.32, 0.47, x, 2.76, -0.24, paint(steel.metal));
  block(group, 0.55, 0.76, 0.13, 1.55, 1.04, 1.01, steel.dark);
  block(group, 0.33, 0.24, 0.036, 1.55, 1.46, 1.09, steel.pale);
  indicator(group, 1.58, 2.55, -0.62);
}

function pack(group: T.Group) {
  for (const x of [-1.18, 1.17]) for (const z of [-0.51, 0.51]) block(group, 0.14, 1.04, 0.13, x, 0, z, steel.slate);
  block(group, 2.6, 0.19, 1.23, 0, 0.97, 0, steel.dark);
  for (let i = 0; i < 13; i++) {
    const roller = round(group, 0.058, 0.058, 1.04, -1.15 + i * 0.191, 1.17, 0, paint(steel.metal, 0.56, 0.32));
    roller.rotation.x = Math.PI / 2;
  }
  for (const x of [-0.52, 0.52]) block(group, 0.14, 1.35, 0.14, x, 1.02, -0.51, steel.slate);
  block(group, 1.22, 0.23, 0.37, 0, 2.18, -0.41, steel.slate);
  pallet(group, 0.34, 1.2, 0.02);
  indicator(group, 0.52, 2.41, -0.41);
}

function staging(group: T.Group, kind: string) {
  const shipping = kind === 'shipping_dock';
  block(group, 3.88, 0.16, 3.02, 0, 0, 0, steel.base, 0.04);
  for (const x of [-1, 0.61]) for (const z of [-0.69, 0.62]) {
    pallet(group, x, 0.17, z, shipping ? steel.cream : steel.pale);
    if (shipping && z < 0) pallet(group, x, 0.68, z, steel.amber);
    if (!shipping) {
      for (let i = -1; i <= 1; i++) {
        const billet = round(group, 0.14, 0.14, 0.88, x + i * 0.32, 0.79, z, paint(steel.metal, 0.53, 0.34));
        billet.rotation.x = Math.PI / 2;
      }
    }
  }
}

export function fallbackModel(kind: string): T.Group {
  const group = new T.Group();
  switch (kind) {
    case 'assembly_cell': assembly(group); break;
    case 'hydro_test_rig': hydro(group); break;
    case 'powder_coat_line': powder(group); break;
    case 'pack_station': pack(group); break;
    case 'wip_rack': case 'cure_rack': case 'seal_kit_store': rack(group, kind); break;
    case 'raw_stock': case 'shipping_dock': staging(group, kind); break;
    case 'pallet': pallet(group, 0, 0, 0, 0); break;
    default: cnc(group);
  }
  return group;
}

export interface AssetSpec {
  file: string;
  footprint?: [number, number];
  height?: number;
  anchor?: string;
  y_up?: boolean;
}
type Manifest = { assets?: Record<string, AssetSpec> };
const localBase = `${import.meta.env.BASE_URL}assets/`;
export const modelWidths: Record<string, number> = {
  cnc_centre: 4.84,
  assembly_cell: 2.85,
  hydro_test_rig: 2.72,
  powder_coat_line: 8.95,
  pack_station: 5.3,
};

export class PlantAssets {
  private loader = new GLTFLoader();
  private loaded = new Map<string, Promise<T.Group>>();
  private signatures = new Map<string, string>();
  private busy = false;

  async refresh(apply: (kind: string, model: T.Group, spec: AssetSpec) => void, needed: ReadonlySet<string>) {
    if (this.busy) return;
    this.busy = true;
    try {
      const response = await fetch(localBase + 'manifest.json', { cache: 'no-store' });
      if (!response.ok || !response.headers.get('content-type')?.includes('json')) return;
      const manifest = await response.json() as Manifest;
      await Promise.all(Object.entries(manifest.assets ?? {}).map(async ([kind, spec]) => {
        if (!needed.has(kind) || !spec || typeof spec.file !== 'string' || !/^[\w./-]+\.glb$/i.test(spec.file) ||
            spec.file.startsWith('/') || spec.file.includes('..')) return;
        const signature = JSON.stringify(spec);
        if (this.signatures.get(kind) === signature) return;
        let pending = this.loaded.get(signature);
        if (!pending) {
          pending = this.loader.loadAsync(localBase + spec.file).then(glb => {
            if (new T.Box3().setFromObject(glb.scene).isEmpty()) throw new Error('Empty model');
            return glb.scene;
          });
          this.loaded.set(signature, pending);
        }
        try {
          const model = await pending;
          apply(kind, model, spec);
          this.signatures.set(kind, signature);
        } catch {
          this.loaded.delete(signature);
        }
      }));
    } catch {
      // Before the manifest and GLBs arrive, the modeled placeholders stay visible.
    } finally {
      this.busy = false;
    }
  }
}
