export type EntityRef = { type: 'plant' | 'line' | 'machine' | 'sku' | 'zone' | 'buffer'; id: string };

export type AgentEvent =
  | { t: number; kind: 'phase'; phase: 'idle' | 'scan' | 'investigate' | 'decompose' | 'verdict'; label: string; machineValues?: Readonly<Partial<Record<string, string>>> }
  | { t: number; kind: 'focus'; entities: EntityRef[]; camera?: 'plant' | 'line' | 'machine'; reason: string }
  | { t: number; kind: 'tool_call'; tool: string; args: Record<string, unknown>; source?: string; rows?: number }
  | { t: number; kind: 'observation'; text: string; entities: EntityRef[]; evidenceId?: string }
  | { t: number; kind: 'hypothesis'; id: string; text: string; status: 'open' | 'ruled_out' | 'supported' | 'abstain' }
  | { t: number; kind: 'finding'; id: string; severity: 'hero' | 'secondary' | 'abstain'; evidenceIds: string[] };

export type EventListener = (event: AgentEvent) => void;

export class AuditEvents {
  private listeners = new Set<EventListener>();

  subscribe(listener: EventListener) {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  publish(event: AgentEvent) {
    for (const listener of this.listeners) listener(event);
  }
}
