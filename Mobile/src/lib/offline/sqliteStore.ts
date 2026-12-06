import * as SQLite from 'expo-sqlite';

import type { QueueItem, QueueStore } from './queue';

/**
 * The only place the app writes user content to disk. It holds unsent messages and
 * pointers to unsent document files, and rows are deleted as soon as they are sent.
 */
export class SQLiteQueueStore implements QueueStore {
  private db: SQLite.SQLiteDatabase | null = null;

  async init(): Promise<void> {
    this.db = await SQLite.openDatabaseAsync('vakriti-outbox.db');
    await this.db.execAsync(`
      PRAGMA journal_mode = WAL;
      CREATE TABLE IF NOT EXISTS outbox (
        id TEXT PRIMARY KEY NOT NULL,
        kind TEXT NOT NULL,
        payload TEXT NOT NULL,
        attempts INTEGER NOT NULL DEFAULT 0,
        created_at INTEGER NOT NULL,
        next_attempt_at INTEGER NOT NULL,
        last_error TEXT
      );
    `);
  }

  private get conn(): SQLite.SQLiteDatabase {
    if (!this.db) throw new Error('outbox not initialised');
    return this.db;
  }

  async insert(item: QueueItem): Promise<void> {
    await this.conn.runAsync(
      'INSERT INTO outbox (id, kind, payload, attempts, created_at, next_attempt_at, last_error) VALUES (?, ?, ?, ?, ?, ?, ?)',
      [item.id, item.kind, item.payload, item.attempts, item.created_at, item.next_attempt_at, item.last_error],
    );
  }

  async all(): Promise<QueueItem[]> {
    return this.conn.getAllAsync<QueueItem>('SELECT * FROM outbox ORDER BY created_at ASC, id ASC');
  }

  async update(id: string, p: Pick<QueueItem, 'attempts' | 'next_attempt_at' | 'last_error'>): Promise<void> {
    await this.conn.runAsync('UPDATE outbox SET attempts = ?, next_attempt_at = ?, last_error = ? WHERE id = ?', [
      p.attempts,
      p.next_attempt_at,
      p.last_error,
      id,
    ]);
  }

  async remove(id: string): Promise<void> {
    await this.conn.runAsync('DELETE FROM outbox WHERE id = ?', [id]);
  }

  async clear(): Promise<void> {
    await this.conn.runAsync('DELETE FROM outbox');
  }
}
