import { ApiError, NetworkError } from '@/lib/api/errors';

/**
 * Outbox for things the citizen did while offline: chat messages and document uploads.
 * Pure logic over a small storage interface so it can be unit tested without SQLite.
 * Items run strictly in order (FIFO): a later message never overtakes an earlier one.
 */

export type QueueKind = 'message' | 'upload';

export interface MessagePayload {
  conversation_id: string;
  text: string;
  idempotency_key: string;
}

export interface UploadPayload {
  case_id: string;
  uri: string;
  name: string;
  type: string;
  doc_type?: string;
}

export type PayloadFor<K extends QueueKind> = K extends 'message' ? MessagePayload : UploadPayload;

export interface QueueItem {
  id: string;
  kind: QueueKind;
  payload: string; // JSON
  attempts: number;
  created_at: number;
  next_attempt_at: number;
  last_error: string | null;
}

export interface QueueStore {
  init(): Promise<void>;
  insert(item: QueueItem): Promise<void>;
  all(): Promise<QueueItem[]>;
  update(id: string, patch: Pick<QueueItem, 'attempts' | 'next_attempt_at' | 'last_error'>): Promise<void>;
  remove(id: string): Promise<void>;
}

export type Handlers = {
  [K in QueueKind]: (payload: PayloadFor<K>) => Promise<void>;
};

export interface QueueOptions {
  now?: () => number;
  newId?: () => string;
  maxAttempts?: number;
  baseDelayMs?: number;
  maxDelayMs?: number;
  /** Called when an item is given up on (permanent error or too many attempts). */
  onDropped?: (item: QueueItem, error: unknown) => void;
  onSent?: (item: QueueItem) => void;
}

export interface FlushResult {
  sent: number;
  dropped: number;
  remaining: number;
  stoppedBy: 'empty' | 'network' | 'backoff' | 'error';
}

export class OfflineQueue {
  private ready: Promise<void> | null = null;
  private flushing: Promise<FlushResult> | null = null;
  private listeners = new Set<(items: QueueItem[]) => void>();
  private readonly now: () => number;
  private readonly newId: () => string;
  private readonly maxAttempts: number;
  private readonly baseDelayMs: number;
  private readonly maxDelayMs: number;

  constructor(
    private readonly store: QueueStore,
    private readonly handlers: Handlers,
    private readonly opts: QueueOptions = {},
  ) {
    this.now = opts.now ?? Date.now;
    this.newId = opts.newId ?? (() => `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`);
    this.maxAttempts = opts.maxAttempts ?? 8;
    this.baseDelayMs = opts.baseDelayMs ?? 2000;
    this.maxDelayMs = opts.maxDelayMs ?? 5 * 60_000;
  }

  private init(): Promise<void> {
    if (!this.ready) this.ready = this.store.init();
    return this.ready;
  }

  subscribe(fn: (items: QueueItem[]) => void): () => void {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  }

  private async emit(): Promise<void> {
    if (this.listeners.size === 0) return;
    const items = await this.list();
    this.listeners.forEach((l) => l(items));
  }

  async list(): Promise<QueueItem[]> {
    await this.init();
    const items = await this.store.all();
    return items.sort((a, b) => a.created_at - b.created_at || a.id.localeCompare(b.id));
  }

  async enqueue<K extends QueueKind>(kind: K, payload: PayloadFor<K>): Promise<QueueItem> {
    await this.init();
    const t = this.now();
    const item: QueueItem = {
      id: this.newId(),
      kind,
      payload: JSON.stringify(payload),
      attempts: 0,
      created_at: t,
      next_attempt_at: t,
      last_error: null,
    };
    await this.store.insert(item);
    await this.emit();
    return item;
  }

  async remove(id: string): Promise<void> {
    await this.init();
    await this.store.remove(id);
    await this.emit();
  }

  /** Exponential backoff with a cap: 2s, 4s, 8s ... 5 min. */
  backoff(attempts: number): number {
    return Math.min(this.maxDelayMs, this.baseDelayMs * 2 ** Math.max(0, attempts - 1));
  }

  /** Send everything that is due, in order. Concurrent calls share one run. */
  flush(): Promise<FlushResult> {
    if (!this.flushing) {
      this.flushing = this.runFlush().finally(() => {
        this.flushing = null;
      });
    }
    return this.flushing;
  }

  private async runFlush(): Promise<FlushResult> {
    await this.init();
    let sent = 0;
    let dropped = 0;
    let stoppedBy: FlushResult['stoppedBy'] = 'empty';
    const items = await this.list();

    for (const item of items) {
      if (item.next_attempt_at > this.now()) {
        stoppedBy = 'backoff';
        break;
      }
      try {
        const payload = JSON.parse(item.payload);
        await (this.handlers[item.kind] as (p: unknown) => Promise<void>)(payload);
        await this.store.remove(item.id);
        sent++;
        this.opts.onSent?.(item);
      } catch (e) {
        const attempts = item.attempts + 1;
        const permanent = e instanceof ApiError && e.isPermanent;
        if (permanent || attempts >= this.maxAttempts) {
          await this.store.remove(item.id);
          dropped++;
          this.opts.onDropped?.(item, e);
          continue;
        }
        await this.store.update(item.id, {
          attempts,
          next_attempt_at: this.now() + this.backoff(attempts),
          last_error: e instanceof Error ? e.message.slice(0, 200) : String(e).slice(0, 200),
        });
        stoppedBy = e instanceof NetworkError ? 'network' : 'error';
        break;
      }
    }
    const remaining = (await this.store.all()).length;
    await this.emit();
    return { sent, dropped, remaining, stoppedBy };
  }
}

/** In-memory store for tests and as a fallback when SQLite cannot open. */
export class MemoryQueueStore implements QueueStore {
  private rows = new Map<string, QueueItem>();
  async init() {}
  async insert(item: QueueItem) {
    this.rows.set(item.id, { ...item });
  }
  async all() {
    return [...this.rows.values()].map((r) => ({ ...r }));
  }
  async update(id: string, patch: Pick<QueueItem, 'attempts' | 'next_attempt_at' | 'last_error'>) {
    const r = this.rows.get(id);
    if (r) this.rows.set(id, { ...r, ...patch });
  }
  async remove(id: string) {
    this.rows.delete(id);
  }
}
