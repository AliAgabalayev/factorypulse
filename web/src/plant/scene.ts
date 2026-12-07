import * as T from 'three';
import { HDRLoader } from 'three/addons/loaders/HDRLoader.js';
import type { AgentEvent, AuditEvents, EntityRef } from '../agent/events';
import { az } from '../i18n/az';
import { entityName } from '../ui/names';
import type { Machine, PlantData, Zone } from './data';
import { block, fallbackModel, mesh, modelWidths, paint, PlantAssets, steel, type AssetSpec } from './models';

type CameraMode = NonNullable<Extract<AgentEvent, { kind: 'focus' }>['camera']>;
interface Entry {
  ref: EntityRef;
  lineId?: string;
  kind?: string;
  group: T.Group;
  model?: T.Group;
  marker?: T.Group;
  plate?: T.Mesh<T.PlaneGeometry, T.MeshStandardMaterial>;
  label?: HTMLButtonElement;
  title: string;
  height: number;
  glb?: boolean;
  slotWidth?: number;
}
interface Bay { x: number; width: number; machines: Machine[]; offsets: number[] }

const signal = new T.Color(0xc93b2b);
const idleContext = new T.Color(0xc8c1b4);
const floorColor = 0xddd9d0;
const vector = new T.Vector3();
const base = import.meta.env.BASE_URL;
const refKey = (ref: EntityRef) => `${ref.type}:${ref.id}`;
const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)').matches;
const markerMaterial = new T.MeshBasicMaterial({ color: signal, toneMapped: false });
const neutralMarker = new T.MeshBasicMaterial({ color: 0x181b1e, toneMapped: false });
const abstainMarker = new T.MeshBasicMaterial({ color: 0xa6631b, toneMapped: false });
const laneZ = 5.8;

export class PlantScene {
  private scene = new T.Scene();
  private renderer: T.WebGLRenderer;
  private camera = new T.PerspectiveCamera(28, 1, 0.1, 180);
  private target = new T.Vector3();
  private targetHint = new T.Vector3();
  private offset = new T.Vector3(0.32, 0.78, 1).normalize();
  private desiredOffset = this.offset.clone();
  private view = 20;
  private viewHint = 20;
  private mode: CameraMode = 'plant';
  private groundMaterial = paint(floorColor, 0.93, 0);
  private registry = new Map<string, Entry[]>();
  private entries: Entry[] = [];
  private selections = new Set<Entry>();
  private bays = new Map<string, Bay>();
  private linked = new Map<string, Entry>();
  private assets = new PlantAssets();
  private labels: HTMLDivElement;
  private raycaster = new T.Raycaster();
  private mover = new T.Group();
  private architecture = new T.Group();
  private guardrails = new T.Group();
  private belts: { holder: T.Group; fallback: T.Group; model?: T.Group; size: number }[] = [];
  private stencils = new Map<string, T.Mesh>();
  private plates = new Map<string, T.Texture>();
  private steelRoughness?: T.Texture;
  private steelGrime?: T.Texture;
  private packages: T.Group[] = [];
  private conveyorPositions: [number, number, number, number][] = [];
  private halfWidth = 15;
  private depth = 17.2;
  private diagramAspect = 1;
  private lastTime = 0;
  private width = 0;
  private height = 0;
  private light = new T.DirectionalLight(0xfff9ee, 2.2);
  private phase: Extract<AgentEvent, { kind: 'phase' }>['phase'] = 'idle';
  private machineValues: Extract<AgentEvent, { kind: 'phase' }>['machineValues'];
  private isAbstaining = false;
  private confirmedMachine: Entry | undefined;
  private drag: { x: number; y: number; moved: boolean } | undefined;
  private ignorePickUntil = 0;
  private lastRenderCost = 0;

  constructor(
    private readonly host: HTMLElement,
    private readonly plant: PlantData,
    events: AuditEvents,
    private readonly onPick: (ref: EntityRef) => void,
  ) {
    this.renderer = new T.WebGLRenderer({ antialias: true, alpha: true });
    this.renderer.setPixelRatio(Math.min(devicePixelRatio, 1.6));
    this.renderer.shadowMap.enabled = true;
    this.renderer.shadowMap.type = T.PCFShadowMap;
    this.renderer.shadowMap.autoUpdate = false;
    this.renderer.toneMapping = T.ACESFilmicToneMapping;
    this.renderer.toneMappingExposure = 1.09;
    this.renderer.domElement.setAttribute('aria-hidden', 'true');
    this.labels = document.createElement('div');
    this.labels.className = 'plant-labels';
    host.replaceChildren(this.renderer.domElement, this.labels);

    this.build();
    this.scene.add(new T.HemisphereLight(0xfaf8f2, 0xc4beb2, 1.26));
    const fill = new T.DirectionalLight(0xdce5ee, 0.55);
    fill.position.set(16, 14, -12);
    this.scene.add(fill);
    this.light.position.set(-17, 34, 25);
    this.light.castShadow = true;
    this.light.shadow.mapSize.set(1536, 1536);
    const shadow = this.light.shadow.camera;
    Object.assign(shadow, { left: -this.halfWidth - 7, right: this.halfWidth + 7, top: 24, bottom: -24, near: 1, far: 105 });
    shadow.updateProjectionMatrix();
    this.light.shadow.bias = -0.00032;
    this.light.shadow.normalBias = 0.035;
    this.light.shadow.radius = 3;
    this.scene.add(this.light, this.light.target, this.mover, this.architecture, this.guardrails);
    this.renderer.shadowMap.needsUpdate = true;

    this.host.addEventListener('click', this.pick);
    this.host.addEventListener('pointerdown', this.startOrbit);
    this.host.addEventListener('pointermove', this.moveOrbit);
    this.host.addEventListener('pointerup', this.endOrbit);
    this.host.addEventListener('pointercancel', this.endOrbit);
    events.subscribe(this.onEvent);
    new ResizeObserver(() => this.resize()).observe(this.host);
    this.resize();
    this.resetCamera();
    this.target.copy(this.targetHint);
    this.view = this.viewHint;
    if (this.width && this.height) this.render(performance.now());
    requestAnimationFrame(this.frame);
    void this.refreshAssets();
    void this.applyTextures();
    window.setInterval(() => void this.refreshAssets(), 5000);
    window.setInterval(() => void this.applyTextures(), 6000);
  }

  private build() {
    const layouts = this.plant.lines.map(line => {
      const machines = this.orderMachines(this.plant.machines.filter(machine => machine.lineId === line.id));
      const offsets: number[] = [];
      let used = 0;
      for (const [i, machine] of machines.entries()) {
        const width = modelWidths[machine.kind] ?? 4.2;
        offsets.push(used + width / 2);
        const next = machines[i + 1];
        const inlineBuffer = next && this.plant.zones.some(zone =>
          zone.kind !== 'cure_rack' && zone.afterMachine === machine.id && zone.beforeMachine === next.id);
        used += width + (next ? inlineBuffer ? 3.35 : 1.45 : 0);
      }
      return { line, machines, offsets: offsets.map(value => value - used / 2), width: Math.max(12.5, used + 2.1) };
    });
    const total = layouts.reduce((sum, value) => sum + value.width, 0);
    this.halfWidth = Math.max(12, total / 2 + 6.2);
    this.depth = this.plant.zones.some(zone => zone.position === 'side') ? 18.7 : 17.2;
    let left = -total / 2;
    for (const { line, width, offsets, machines } of layouts) {
      this.bays.set(line.id, { x: left + width / 2, width, machines, offsets });
      left += width;
    }

    const slab = block(this.scene, this.halfWidth * 2, 0.42, this.depth, 0, -0.44, 0, 0x929086, 0.08);
    slab.castShadow = false;
    const floor = mesh(this.scene, new T.PlaneGeometry(this.halfWidth * 2 - 0.11, this.depth - 0.05),
      this.groundMaterial, 0, 0.003, 0);
    floor.rotation.x = -Math.PI / 2;
    floor.castShadow = false;
    this.register({ type: 'plant', id: 'plant' }, new T.Group(), az.fullPlant, 0);
    this.decorateFloor();

    for (const line of this.plant.lines) {
      const bay = this.bays.get(line.id)!;
      const group = new T.Group();
      group.position.set(bay.x, 0.016, 1.0);
      const bounds = this.floorFrame(group, bay.width - 0.7, 9.5, 0xb8b2a6, 0.056);
      bounds.position.z = -1.6;
      this.addBayNumber(group, line.id, line.id === 'L1', bay.width - 0.7);
      const entry = this.register({ type: 'line', id: line.id }, group, entityName(line.id, 'short'), 0, line.id);
      this.addMarker(entry, bay.width - 0.7, 9.5, -1.6);
      for (const [i, machine] of bay.machines.entries()) {
        const hasLink = !!machine.upstreamId || bay.machines.some(next => next.upstreamId === machine.id);
        const x = bay.x + bay.offsets[i];
        const z = hasLink ? -0.8 : (i % 2 ? -1.65 : 0.25);
        const machineEntry = this.addAsset({ type: 'machine', id: machine.id }, machine.kind, x, z, line.id);
        machineEntry.slotWidth = (modelWidths[machine.kind] ?? 4.2) + 0.28;
      }
    }

    for (const [i, zone] of this.plant.zones.entries()) this.addZone(zone, i);
    for (const sku of this.plant.skus) {
      const routed = this.plant.routings
        .filter(routing => routing.skuId === sku.id)
        .flatMap(routing => this.registry.get(refKey({ type: 'machine', id: routing.machineId })) ?? []);
      const line = this.registry.get(refKey({ type: 'line', id: sku.lineId })) ?? [];
      this.registry.set(refKey({ type: 'sku', id: sku.id }), routed.length ? [...new Set(routed)] : line);
    }

    this.connectFlow();
    this.applyHighlight();
  }

  private orderMachines(machines: Machine[]) {
    const ordered: Machine[] = [];
    const queue = [...machines];
    while (queue.length) {
      const valid = queue.findIndex(machine => !queue.some(other => other.id === machine.upstreamId));
      ordered.push(queue.splice(Math.max(0, valid), 1)[0]);
    }
    return ordered;
  }

  private register(ref: EntityRef, group: T.Group, title: string, height: number, lineId?: string, kind?: string): Entry {
    const entry = { ref, group, title, height, lineId, kind };
    group.userData.entry = entry;
    this.scene.add(group);
    this.registry.set(refKey(ref), [entry]);
    this.linked.set(ref.id, entry);
    this.entries.push(entry);
    if (ref.type !== 'plant') this.addLabel(entry);
    return entry;
  }

  private addAsset(ref: EntityRef, kind: string, x: number, z: number, lineId?: string) {
    const group = new T.Group();
    group.position.set(x, 0.018, z);
    const entry = this.register(ref, group, entityName(ref.id, 'short'), 2.5, lineId, kind);
    this.setModel(entry, fallbackModel(kind));
    return entry;
  }

  private addZone(zone: Zone, index: number) {
    const bay = this.bays.get(zone.lineId ?? '');
    const before = this.linked.get(zone.beforeMachine ?? '')?.group.position;
    const after = this.linked.get(zone.afterMachine ?? '')?.group.position;
    let x = bay?.x ?? 0;
    let z = -4.4;
    if (zone.position === 'start' || zone.position === 'end') {
      x = (this.halfWidth - 3.25) * (zone.position === 'start' ? -1 : 1);
      z = -0.9;
    } else if (zone.position === 'between' && before && after) {
      x = (before.x + after.x) / 2;
      z = (before.z + after.z) / 2 + (zone.kind === 'cure_rack' ? 3.15 : 0);
    } else if (zone.position === 'side') {
      x = before?.x ?? x + (index % 3 - 1) * 2;
      z = -6.55;
    }
    const type = zone.position === 'between' || zone.position === 'side' ? 'buffer' : 'zone';
    const entry = this.addAsset({ type, id: zone.id }, zone.kind, x, z, zone.lineId);
    this.registry.set(refKey({ type: 'zone', id: zone.id }), [entry]);
    if (zone.position === 'start' || zone.position === 'end') {
      const material = new T.MeshBasicMaterial({ transparent: true, depthWrite: false, opacity: 0 });
      const key = zone.position === 'start' ? 'zone_raw_stock' : 'zone_shipping';
      this.stencils.set(key, this.strip(this.scene, 3.6, 1.8, x, 0.035, 3.18, material));
    }
  }

  private setModel(entry: Entry, model: T.Group, spec?: AssetSpec) {
    model.updateMatrixWorld(true);
    const box = new T.Box3().setFromObject(model);
    if (box.isEmpty()) return;
    const previous = entry.model;
    if (previous) {
      entry.group.remove(previous);
      const materials = new Set<T.Material>();
      previous.traverse(node => {
        if (!(node instanceof T.Mesh)) return;
        if (!entry.glb) node.geometry.dispose();
        for (const material of Array.isArray(node.material) ? node.material : [node.material]) materials.add(material);
      });
      for (const material of materials) material.dispose();
    }
    const size = box.getSize(new T.Vector3());
    if (spec?.anchor !== 'base-center') {
      model.position.set(-(box.min.x + box.max.x) / 2, -box.min.y, -(box.min.z + box.max.z) / 2);
    }
    const factor = entry.slotWidth && size.x > entry.slotWidth ? entry.slotWidth / size.x : 1;
    model.scale.multiplyScalar(factor);
    model.position.multiplyScalar(factor);
    entry.height = (spec?.height && Number.isFinite(spec.height) ? spec.height : size.y) * factor;
    entry.glb = !!spec;
    entry.model = model;
    entry.group.add(model);
    const materials = new Map<T.Material, T.Material>();
    model.traverse(node => {
      if (!(node instanceof T.Mesh)) return;
      node.castShadow = true;
      node.receiveShadow = true;
      const prepare = (original: T.Material) => {
        const existing = materials.get(original);
        if (existing) return existing;
        const material = spec ? original.clone() : original;
        materials.set(original, material);
        if (material instanceof T.MeshStandardMaterial) {
          material.userData.baseColor = material.color.clone();
          material.userData.baseEmissive = material.emissive.clone();
          material.userData.baseEmissiveIntensity = material.emissiveIntensity;
          if (node.userData.indicator || /indicator|pilot.light|stack.light|signal.light|lamp.*led/i.test(node.name)) {
            material.emissive.copy(material.color);
            material.userData.indicator = true;
            material.emissiveIntensity = 0.14;
          }
        }
        return material;
      };
      node.material = Array.isArray(node.material) ? node.material.map(prepare) : prepare(node.material);
    });
    if (entry.marker) {
      entry.group.remove(entry.marker);
      entry.marker.traverse(node => { if (node instanceof T.Mesh) node.geometry.dispose(); });
    }
    this.addMarker(entry, (spec?.footprint?.[0] ?? size.x) * factor + 0.5, (spec?.footprint?.[1] ?? size.z) * factor + 0.54);
    this.applySteel(entry);
    this.installPlate(entry);
  }

  private async refreshAssets() {
    const needed = new Set(['building_shell', 'conveyor', ...this.entries.flatMap(entry => entry.kind ? [entry.kind] : [])]);
    await this.assets.refresh((kind, model, spec) => {
      if (kind === 'building_shell') {
        const shell = model.clone(true);
        shell.scale.set((this.halfWidth * 2 - 0.14) / (spec.footprint?.[0] ?? 49.35), 1,
          (this.depth - 0.2) / (spec.footprint?.[1] ?? 18.3));
        shell.traverse(node => {
          if (node instanceof T.Mesh) node.castShadow = node.receiveShadow = true;
        });
        this.architecture.clear().add(shell);
        this.guardrails.visible = false;
      }
      if (kind === 'conveyor') {
        for (const [i, belt] of this.belts.entries()) {
          belt.fallback.visible = false;
          if (belt.model) belt.holder.remove(belt.model);
          const conveyor = model.clone(true);
          conveyor.scale.x = belt.size / (spec.footprint?.[0] ?? 4);
          conveyor.traverse(node => {
            if (node instanceof T.Mesh) node.castShadow = node.receiveShadow = true;
          });
          belt.holder.add(conveyor);
          belt.model = conveyor;
          this.conveyorPositions[i][3] = 0.895;
          if (reducedMotion) this.packages[i].position.y = 0.895;
        }
      }
      for (const entry of this.entries.filter(item => item.kind === kind)) this.setModel(entry, model.clone(true), spec);
      this.host.dataset.modelsLoaded = String(this.entries.filter(item => item.glb).length);
      this.applyHighlight();
      this.renderer.shadowMap.needsUpdate = true;
    }, needed);
  }

  private textureStarted = false;
  private async applyTextures() {
    if (this.textureStarted) return;
    try {
      const response = await fetch(base + 'textures/manifest.json', { cache: 'no-store' });
      if (!response.ok || !response.headers.get('content-type')?.includes('json')) return;
      const manifest = await response.json() as Record<string, unknown>;
      const root = (manifest.textures ?? manifest.assets ?? manifest) as Record<string, { file?: string }>;
      const load = async (key: string) => {
        const raw = root[key]?.file;
        if (!raw || !/^[\w./-]+\.(png|jpg|jpeg|webp)$/i.test(raw) || raw.includes('..') || raw.startsWith('/')) return;
        return new T.TextureLoader().loadAsync(base + 'textures/' + raw).catch(() => undefined);
      };
      this.textureStarted = true;
      const hdrFile = root.factory_environment?.file;
      const env = hdrFile && /^[\w-]+\.hdr$/i.test(hdrFile)
        ? new HDRLoader().loadAsync(base + 'textures/' + hdrFile).catch(() => undefined)
        : Promise.resolve(undefined);
      const [floor, normal, roughness, steelRoughness, steelGrime, hdr] = await Promise.all([
        load('concrete_albedo'), load('concrete_normal'), load('concrete_roughness'),
        load('steel_roughness'), load('steel_grime'), env,
      ]);
      for (const map of [floor, normal, roughness]) {
        if (!map) continue;
        map.wrapS = map.wrapT = T.RepeatWrapping;
        map.repeat.set(this.halfWidth / 3, this.depth / 6);
        map.anisotropy = Math.min(8, this.renderer.capabilities.getMaxAnisotropy());
      }
      if (floor) {
        floor.colorSpace = T.SRGBColorSpace;
        this.groundMaterial.map = floor;
        this.groundMaterial.color.setHex(0xffffff);
      }
      if (normal) {
        this.groundMaterial.normalMap = normal;
        this.groundMaterial.normalScale.setScalar(0.3);
      }
      if (roughness) {
        this.groundMaterial.roughnessMap = roughness;
        this.groundMaterial.roughness = 1;
      }
      this.groundMaterial.needsUpdate = true;
      this.steelRoughness = steelRoughness;
      this.steelGrime = steelGrime;
      for (const entry of this.entries) this.applySteel(entry);
      const environment = hdr ?? await load('factory_environment_ldr');
      if (environment) {
        environment.mapping = T.EquirectangularReflectionMapping;
        if (!hdr) environment.colorSpace = T.SRGBColorSpace;
        this.scene.environment = environment;
        this.scene.environmentIntensity = 0.3;
      }
      await Promise.all([
        ...[...this.stencils].map(async ([key, stencil]) => {
          const texture = await load(key);
          if (!texture) return;
          texture.colorSpace = T.SRGBColorSpace;
          const material = stencil.material as T.MeshBasicMaterial;
          material.map?.dispose();
          material.map = texture;
          material.color.setHex(0xffffff);
          material.opacity = 0.96;
          material.needsUpdate = true;
        }),
        ...this.entries.filter(entry => entry.ref.type === 'machine').map(async entry => {
          const texture = await load(`nameplate_${entry.ref.id.toLowerCase()}`);
          if (!texture) return;
          texture.colorSpace = T.SRGBColorSpace;
          this.plates.set(entry.ref.id, texture);
          this.installPlate(entry);
        }),
      ]);
      if (!floor && !environment) this.textureStarted = false;
    } catch {
      this.textureStarted = false;
    }
  }

  private applySteel(entry: Entry) {
    entry.model?.traverse(node => {
      if (!(node instanceof T.Mesh) || !node.geometry.hasAttribute('uv')) return;
      for (const material of Array.isArray(node.material) ? node.material : [node.material]) {
        if (!(material instanceof T.MeshStandardMaterial) || material.metalness > 0.4 ||
            !/enclosure|cream|slate|sage|paint/i.test(material.name)) continue;
        if (this.steelRoughness && !material.roughnessMap) {
          material.roughnessMap = this.steelRoughness;
          material.roughness = 1;
        }
        if (this.steelGrime && !material.map) material.map = this.steelGrime;
        material.needsUpdate = true;
      }
    });
  }

  private installPlate(entry: Entry) {
    if (entry.plate) {
      entry.group.remove(entry.plate);
      entry.plate.geometry.dispose();
      entry.plate.material.dispose();
      entry.plate = undefined;
    }
    const texture = this.plates.get(entry.ref.id);
    if (!texture || !entry.model) return;
    const origin = entry.group.position;
    this.scene.updateMatrixWorld(true);
    const ray = new T.Raycaster(new T.Vector3(origin.x - 0.26, 0.51, origin.z + 10), new T.Vector3(0, 0, -1));
    const surface = ray.intersectObject(entry.model).find(hit => (hit.normal?.z ?? 0) > 0.78);
    if (!surface) return;
    const plate = new T.Mesh(new T.PlaneGeometry(0.42, 0.21),
      new T.MeshStandardMaterial({ map: texture, transparent: true, depthWrite: false, roughness: 0.66 }));
    plate.position.copy(entry.group.worldToLocal(surface.point));
    plate.position.z += 0.018;
    entry.group.add(plate);
    entry.plate = plate;
  }

  private floorFrame(parent: T.Group, w: number, d: number, color: number, thickness: number) {
    const frame = new T.Group();
    const material = new T.MeshBasicMaterial({ color });
    for (const z of [-d / 2, d / 2]) this.strip(frame, w, thickness, 0, 0.009, z, material);
    for (const x of [-w / 2, w / 2]) this.strip(frame, thickness, d, x, 0.009, 0, material);
    parent.add(frame);
    return frame;
  }

  private strip(parent: T.Group | T.Scene, w: number, d: number, x: number, y: number, z: number, material: T.Material) {
    const item = new T.Mesh(new T.PlaneGeometry(w, d), material);
    item.rotation.x = -Math.PI / 2;
    item.position.set(x, y, z);
    item.receiveShadow = true;
    parent.add(item);
    return item;
  }

  private addMarker(entry: Entry, w: number, d: number, z = 0) {
    const group = new T.Group();
    group.position.set(0, 0.025, z);
    for (const sx of [-1, 1]) for (const sz of [-1, 1]) {
      const len = Math.min(0.64, d / 3.5);
      this.strip(group, len, 0.095, sx * (w - len) / 2, 0, sz * d / 2, markerMaterial);
      this.strip(group, 0.095, len, sx * w / 2, 0, sz * (d - len) / 2, markerMaterial);
    }
    group.visible = false;
    entry.group.add(group);
    entry.marker = group;
  }

  private addBayNumber(group: T.Group, text: string, warning: boolean, w: number) {
    const canvas = document.createElement('canvas');
    canvas.width = 512;
    canvas.height = 128;
    const context = canvas.getContext('2d')!;
    context.clearRect(0, 0, canvas.width, canvas.height);
    context.fillStyle = warning ? '#a93b25' : '#667971';
    context.font = '700 90px ui-monospace, monospace';
    context.fillText(text, 18, 102, 470);
    const texture = new T.CanvasTexture(canvas);
    texture.colorSpace = T.SRGBColorSpace;
    const material = new T.MeshBasicMaterial({ map: texture, transparent: true, depthWrite: false });
    const stencil = this.strip(group, Math.min(5.5, w), 1.45, -w / 2 + 3.15, 0.016, 2.15, material);
    this.stencils.set(`zone_${text.toLowerCase()}`, stencil);
  }

  private decorateFloor() {
    const seam = paint(0xc6c0b4, 1);
    const border = paint(0xb49b56, 1);
    const lane = paint(0xc2baaa, 1);
    const edge = 0.99 * this.halfWidth;
    this.strip(this.scene, edge * 2 - 0.44, 0.095, 0, 0.01, -this.depth / 2 + 0.65, border);
    this.strip(this.scene, edge * 2 - 0.44, 0.095, 0, 0.01, this.depth / 2 - 0.65, border);
    for (let x = -edge + 1.1; x < edge; x += 4) {
      this.strip(this.scene, 0.025, this.depth - 0.6, x, 0.01, 0, seam);
    }
    for (const z of [-4, 0, 4]) this.strip(this.scene, edge * 2 - 0.5, 0.025, 0, 0.012, z, seam);
    this.strip(this.scene, edge * 2 - 0.8, 1.75, 0, 0.018, laneZ, lane);
    for (const z of [laneZ - 0.87, laneZ + 0.87]) {
      this.strip(this.scene, edge * 2 - 0.8, 0.115, 0, 0.02, z, border);
    }
    const amber = paint(0x98804f);
    for (const end of [-1, 1]) {
      for (let i = 0; i < 6; i++) {
        const stripe = this.strip(this.scene, 0.16, 1.55, end * (edge - 0.9 - i * 0.3), 0.021, laneZ, amber);
        stripe.rotateZ(0.48);
      }
    }
    for (let x = -edge + 1.3; x < edge; x += 2.75) {
      block(this.guardrails, 0.12, 0.81, 0.12, x, 0.025, -this.depth / 2 + 0.5, steel.slate, 0.028);
    }
    for (const y of [0.74, 0.38]) {
      block(this.guardrails, 2 * edge - 1.4, 0.075, 0.07, 0.21, y, -this.depth / 2 + 0.5,
        y > 0.5 ? 0xa78e59 : steel.slate, 0.023);
    }
  }

  private connectFlow() {
    const fluid = paint(0x6b7278);
    const internal = paint(0xb18b44);
    for (const edge of this.plant.flowEdges) {
      const from = this.linked.get(edge.from);
      const to = this.linked.get(edge.to);
      if (!from || !to) continue;
      const a = from.group.position;
      const b = to.group.position;
      if (edge.kind === 'main') {
        const d = Math.sign(b.x - a.x);
        for (const t of [0.3, 0.62]) this.arrow(this.scene, T.MathUtils.lerp(a.x, b.x, t), laneZ, d > 0 ? 0 : Math.PI, fluid, 0.92);
        this.strip(this.scene, 0.13, 1.2, b.x, 0.023, laneZ - 1.33, fluid);
        continue;
      }
      const dx = b.x - a.x;
      const dz = b.z - a.z;
      const heading = Math.atan2(dz, dx);
      this.arrow(this.scene, (b.x + a.x) / 2, (b.z + a.z) / 2 + (edge.kind === 'internal' ? 1.65 : 0), heading, internal, 0.65);
    }
    const conveyorZ = -4.92;
    for (const [id, bay] of this.bays) {
      if (bay.machines.length === 0) continue;
      const size = Math.min(5.4, bay.width - 2);
      const holder = new T.Group();
      const belt = new T.Group();
      holder.position.set(bay.x + (id === 'L2' ? 2.2 : 0), 0.02, conveyorZ);
      holder.add(belt);
      const beltMetal = paint(steel.base);
      const roller = new T.CylinderGeometry(0.056, 0.056, 0.64, 9);
      roller.rotateX(Math.PI / 2);
      const rollerPaint = paint(0x86958a, 0.56, 0.38);
      for (let x = -size / 2 + 0.14; x < size / 2; x += 0.19) mesh(belt, roller, rollerPaint, x, 0.72, 0);
      for (const z of [-0.35, 0.35]) {
        block(belt, size, 0.12, 0.087, 0, 0.62, z, beltMetal, 0.025);
        for (const x of [-size / 2 + 0.27, 0, size / 2 - 0.25]) block(belt, 0.08, 0.62, 0.08, x, 0.025, z, beltMetal, 0.021);
      }
      this.scene.add(holder);
      this.belts.push({ holder, fallback: belt, size });
      const parcel = new T.Group();
      parcel.position.set(holder.position.x, 0.76, conveyorZ);
      block(parcel, 0.44, 0.19, 0.45, 0, 0.01, 0, 0xb59c67, 0.033);
      block(parcel, 0.074, 0.015, 0.454, 0, 0.2, 0, 0x715c40, 0.002);
      this.mover.add(parcel);
      this.packages.push(parcel);
      this.conveyorPositions.push([holder.position.x, size - 0.5, conveyorZ, 0.76]);
    }
  }

  private arrow(parent: T.Scene, x: number, z: number, heading: number, material: T.Material, scale: number) {
    const shape = new T.Shape();
    shape.moveTo(0.51, 0);
    shape.lineTo(0.1, 0.25);
    shape.lineTo(0.1, 0.083);
    shape.lineTo(-0.47, 0.083);
    shape.lineTo(-0.47, -0.083);
    shape.lineTo(0.1, -0.083);
    shape.lineTo(0.1, -0.25);
    shape.closePath();
    const item = new T.Mesh(new T.ShapeGeometry(shape), material);
    item.position.set(x, 0.026, z);
    item.rotation.x = -Math.PI / 2;
    item.rotateZ(-heading);
    item.scale.setScalar(scale);
    parent.add(item);
  }

  private addLabel(entry: Entry) {
    const label = document.createElement('button');
    label.type = 'button';
    label.className = `plot-label plot-label--${entry.ref.type}`;
    label.dataset.entity = entry.ref.id;
    this.addEntityLabel(label, entry.ref.id, entry.title);
    const metric = document.createElement('strong');
    metric.className = 'plot-label-metric';
    metric.hidden = true;
    label.append(metric);
    label.addEventListener('click', () => this.onPick(entry.ref));
    this.labels.append(label);
    entry.label = label;
  }

  private addEntityLabel(element: HTMLElement, id: string, name: string) {
    element.textContent = name;
    if (name === id) return;
    const tag = document.createElement('code');
    tag.className = 'entity-id';
    tag.textContent = id;
    element.append(' ', tag);
  }

  private onEvent = (event: AgentEvent) => {
    if (event.kind === 'phase') {
      this.phase = event.phase;
      this.machineValues = event.machineValues;
      if (event.phase === 'idle') {
        this.isAbstaining = false;
        this.confirmedMachine = undefined;
        this.selections.clear();
        this.mode = 'plant';
        this.host.dataset.camera = 'plant';
        this.resetCamera();
        this.applyHighlight();
      }
      if (event.phase === 'verdict') this.resetCamera([...this.selections]);
      if (event.phase === 'idle' || event.machineValues) this.updateLabelValues();
    }
    if (event.kind === 'finding' && event.severity === 'abstain') {
      this.isAbstaining = true;
      this.applyHighlight();
    }
    if (event.kind === 'finding' && event.severity === 'secondary') {
      this.confirmedMachine = [...this.selections].find(entry => entry.ref.type === 'machine');
      this.applyHighlight();
    }
    if (event.kind !== 'focus') return;
    const resolved = event.entities.flatMap(ref => this.registry.get(refKey(ref)) ?? []);
    this.selections = new Set(resolved.filter(item => item.ref.type !== 'plant'));
    this.mode = !this.selections.size ? 'plant' : event.camera ?? (resolved[0]?.ref.type === 'line' ? 'line' : 'machine');
    this.host.dataset.camera = this.mode;
    const metric = event.reason.match(/[−+-]?\d+(?:[,.]\d+)?%(?:\s*→\s*[−+-]?\d+(?:[,.]\d+)?%)?/u)?.[0];
    this.updateLabelValues(metric);
    this.resetCamera(resolved);
    this.applyHighlight();
  };

  private updateLabelValues(metric?: string) {
    for (const entry of this.entries) {
      const text = entry.label?.querySelector<HTMLElement>('.plot-label-metric');
      if (!text) continue;
      const machineValue = entry.ref.type === 'machine' && this.isCurrent(entry) ? this.machineValues?.[entry.ref.id] : undefined;
      const value = machineValue ?? (this.selections.has(entry) ? metric : undefined);
      text.hidden = !value;
      text.textContent = value ?? '';
    }
  }

  private resetCamera(targets: Entry[] = []) {
    const atRest = this.phase === 'idle';
    this.targetHint.set(atRest ? 0.28 : 0, atRest ? 0.65 : 0.4, atRest ? -0.22 : 0);
    this.desiredOffset.set(0.3, 0.88, 1.06).normalize();
    this.viewHint = Math.max(11.5, (this.halfWidth + (atRest ? 4.35 : 5.9)) / this.diagramAspect, 9.8 + this.halfWidth * 0.048);
    if (this.mode === 'plant' || !targets.length) return;
    const preferred = targets.filter(entry => entry.ref.type === this.mode);
    if (preferred.length) targets = preferred;
    this.targetHint.set(0, this.mode === 'line' ? 0.32 : 0.75, 0);
    for (const entry of targets) {
      this.targetHint.x += entry.group.position.x / targets.length;
      this.targetHint.z += entry.group.position.z / targets.length;
    }
    if (this.mode === 'line') {
      const span = Math.max(...targets.map(entry => this.bays.get(entry.ref.id)?.width ?? 13), 13);
      const verdict = this.phase === 'verdict';
      this.desiredOffset.set(0.3, verdict ? 0.58 : 0.65, 1).normalize();
      this.targetHint.z += verdict ? 0.35 : -0.55;
      this.targetHint.y = verdict ? 0.08 : 0.32;
      this.viewHint = Math.max(6.3, (span + (verdict ? 3.1 : 4.25)) / (2 * this.diagramAspect));
    } else {
      this.desiredOffset.set(0.53, 0.61, 1).normalize();
      const width = Math.max(3.8, ...targets.map(entry => modelWidths[entry.kind ?? ''] ?? 3.8));
      this.viewHint = Math.max(4.55, (width * 0.55 + 2.5) / this.diagramAspect);
    }
  }

  private isCurrent(entry: Entry) {
    return this.selections.has(entry) || [...this.selections].some(item =>
      item.ref.type === 'line' && item.ref.id === entry.lineId);
  }

  private applyHighlight() {
    for (const entry of this.entries) {
      const active = this.isCurrent(entry);
      const direct = this.selections.has(entry);
      const dim = this.mode !== 'plant' && this.selections.size > 0 && !active;
      if (entry.marker) {
        entry.marker.visible = direct;
        if (this.mode === 'line' && entry.ref.type === 'machine') entry.marker.visible = false;
        const color = this.isAbstaining ? abstainMarker
          : entry.ref.id === 'L1' || entry === this.confirmedMachine ? markerMaterial : neutralMarker;
        for (const child of entry.marker.children) if (child instanceof T.Mesh) child.material = color;
      }
      entry.label?.classList.toggle('current', direct);
      entry.label?.classList.toggle('dimmed', dim);
      entry.label?.classList.toggle('abstain', direct && this.isAbstaining);
      entry.model?.traverse(node => {
        if (!(node instanceof T.Mesh)) return;
        for (const material of Array.isArray(node.material) ? node.material : [node.material]) {
          if (!(material instanceof T.MeshStandardMaterial)) continue;
          const original: T.Color | undefined = material.userData.baseColor;
          if (!original) continue;
          material.color.copy(original);
          if (dim) material.color.lerp(idleContext, 0.54);
          if (material.userData.baseEmissive instanceof T.Color) {
            if (material.userData.indicator) continue;
            material.emissive.copy(material.userData.baseEmissive);
            material.emissiveIntensity = material.userData.baseEmissiveIntensity;
            if (active && material.emissive.getHex() === 0 && this.mode !== 'plant') {
              material.emissive.setHex(0xffffff);
              material.emissiveIntensity = 0.035;
            }
          }
        }
      });
    }
  }

  private pick = (event: MouseEvent) => {
    if (event.target !== this.renderer.domElement || performance.now() < this.ignorePickUntil) return;
    const bounds = this.host.getBoundingClientRect();
    const mouse = new T.Vector2((event.clientX - bounds.left) / bounds.width * 2 - 1,
      -((event.clientY - bounds.top) / bounds.height) * 2 + 1);
    this.raycaster.setFromCamera(mouse, this.camera);
    const hits = this.raycaster.intersectObjects(this.entries.flatMap(entry => entry.model ? [entry.model] : []), true);
    let object: T.Object3D | null | undefined = hits[0]?.object;
    while (object && !object.userData.entry) object = object.parent;
    if (object?.userData.entry) this.onPick((object.userData.entry as Entry).ref);
  };

  private startOrbit = (event: PointerEvent) => {
    if ((this.phase !== 'idle' && this.phase !== 'verdict') ||
        event.target !== this.renderer.domElement || event.button !== 0) return;
    this.drag = { x: event.clientX, y: event.clientY, moved: false };
  };

  private moveOrbit = (event: PointerEvent) => {
    if (!this.drag || !(event.buttons & 1)) return;
    const dx = event.clientX - this.drag.x;
    const dy = event.clientY - this.drag.y;
    if (!this.drag.moved && Math.hypot(dx, dy) < 5) return;
    if (!this.drag.moved) this.renderer.domElement.setPointerCapture(event.pointerId);
    const orbit = new T.Spherical().setFromVector3(this.desiredOffset);
    orbit.theta = T.MathUtils.clamp(orbit.theta - dx * 0.005, -0.52, 0.78);
    orbit.phi = T.MathUtils.clamp(orbit.phi + dy * 0.005, 0.42, 1.18);
    this.desiredOffset.setFromSpherical(orbit);
    this.drag = { x: event.clientX, y: event.clientY, moved: true };
    this.host.classList.add('is-orbiting');
  };

  private endOrbit = () => {
    if (this.drag?.moved) this.ignorePickUntil = performance.now() + 180;
    this.drag = undefined;
    this.host.classList.remove('is-orbiting');
  };

  private resize() {
    const width = this.host.clientWidth;
    const height = this.host.clientHeight;
    if (this.width === width && this.height === height) return;
    this.width = width;
    this.height = height;
    if (!width || !height) return;
    this.diagramAspect = this.width / this.height;
    this.renderer.setSize(this.width, this.height, false);
    this.resetCamera([...this.selections]);
    this.render(performance.now());
  }

  private frame = (time: number) => {
    requestAnimationFrame(this.frame);
    const interval = Math.max(32, Math.min(85, this.lastRenderCost * 1.4));
    if (time - this.lastTime < interval || document.hidden || !this.width || !this.height) return;
    this.render(time);
  };

  private render(time: number) {
    const begin = performance.now();
    const dt = Math.min(200, time - this.lastTime);
    this.lastTime = time;
    const ease = reducedMotion ? 1 : 1 - Math.exp(-dt / 220);
    this.target.lerp(this.targetHint, ease);
    this.offset.lerp(this.desiredOffset, ease);
    this.view = T.MathUtils.lerp(this.view, this.viewHint, ease);
    const distance = this.view / Math.tan(T.MathUtils.degToRad(this.camera.fov / 2));
    this.camera.position.copy(this.target).addScaledVector(this.offset, distance);
    this.camera.lookAt(this.target);
    this.camera.aspect = this.diagramAspect;
    this.camera.far = Math.max(180, distance + 2 * this.halfWidth + 48);
    this.camera.updateProjectionMatrix();
    this.camera.updateMatrixWorld();
    if (!reducedMotion) {
      for (const [i, parcel] of this.packages.entries()) {
        const [x, size, z, level] = this.conveyorPositions[i];
        const fraction = (time * 0.000076 + i * 0.28) % 1;
        parcel.position.set(x + (fraction - 0.5) * size, level, z);
        const scale = Math.min(1, fraction * 16, (1 - fraction) * 16);
        parcel.scale.setScalar(scale);
      }
    }
    this.renderLabels();
    this.renderer.render(this.scene, this.camera);
    this.lastRenderCost = this.lastRenderCost * 0.8 + (performance.now() - begin) * 0.2;
  }

  private renderLabels() {
    const visible = new Set(this.entries.filter(entry => {
      const type = entry.ref.type;
      if (this.mode === 'plant') return this.selections.has(entry);
      if (this.mode === 'machine') return this.selections.has(entry);
      return this.isCurrent(entry) && (type === 'machine' || type === 'buffer');
    }).slice(0, 3));
    for (const entry of this.entries) {
      if (!entry.label) continue;
      const type = entry.ref.type;
      if (!visible.has(entry)) {
        entry.label.hidden = true;
        continue;
      }
      vector.copy(entry.group.position);
      if (type === 'line') {
        vector.z += 2.9;
        vector.x += 0.7;
        vector.y += 0.17;
      } else {
        vector.y += entry.height;
      }
      vector.project(this.camera);
      const x = (vector.x / 2 + 0.5) * this.width;
      const y = (0.5 - vector.y / 2) * this.height;
      entry.label.style.left = `${x.toFixed(1)}px`;
      entry.label.style.top = `${y.toFixed(1)}px`;
      entry.label.hidden = x < 28 || x > this.width - 28 || y < 52 || y > this.height - 18;
    }
  }
}

export function fallbackDiagram(host: HTMLElement, plant: PlantData, events: AuditEvents, pick: (ref: EntityRef) => void) {
  const diagram = document.createElement('div');
  diagram.className = 'fallback-plan';
  const note = document.createElement('p');
  note.textContent = az.sceneUnavailable;
  diagram.append(note);
  const flow = document.createElement('div');
  flow.className = 'fallback-flow';
  const nodes = new Map<string, { element: HTMLElement; ref: EntityRef; lineId?: string }>();
  const add = (parent: HTMLElement, ref: EntityRef, lineId?: string) => {
    const element = document.createElement('button');
    const label = entityName(ref.id, 'short');
    element.textContent = label;
    if (label !== ref.id) {
      const tag = document.createElement('code');
      tag.className = 'entity-id';
      tag.textContent = ref.id;
      element.append(' ', tag);
    }
    element.addEventListener('click', () => pick(ref));
    parent.append(element);
    nodes.set(refKey(ref), { element, ref, lineId });
  };
  for (const zone of plant.zones.filter(item => item.position === 'start')) add(flow, { type: 'zone', id: zone.id });
  for (const line of plant.lines) {
    const bay = document.createElement('div');
    bay.className = 'fallback-bay';
    add(bay, { type: 'line', id: line.id });
    for (const machine of plant.machines.filter(item => item.lineId === line.id)) {
      add(bay, { type: 'machine', id: machine.id }, line.id);
    }
    flow.append(bay);
  }
  for (const zone of plant.zones.filter(item => item.position === 'end')) add(flow, { type: 'zone', id: zone.id });
  diagram.append(flow);
  host.replaceChildren(diagram);
  events.subscribe(event => {
    if (event.kind !== 'focus' && !(event.kind === 'phase' && event.phase === 'idle')) return;
    const selected = event.kind === 'focus' ? event.entities.map(refKey) : [];
    for (const { element, ref, lineId } of nodes.values()) {
      element.classList.toggle('current', selected.includes(refKey(ref)) || selected.includes(`line:${lineId}`));
    }
  });
}
