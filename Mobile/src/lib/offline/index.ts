import NetInfo, { useNetInfo } from '@react-native-community/netinfo';
import { randomUUID } from 'expo-crypto';
import { Directory, File, Paths } from 'expo-file-system';
import { useEffect, useState } from 'react';
import { AppState } from 'react-native';

import { api } from '@/lib/api/endpoints';
import { sendMessageStream } from '@/lib/api/stream';
import { qk, queryClient } from '@/lib/queryClient';

import { type MessagePayload, OfflineQueue, type QueueItem, type UploadPayload, MemoryQueueStore } from './queue';
import { SQLiteQueueStore } from './sqliteStore';

function outboxDir(): Directory {
  const d = new Directory(Paths.document, 'outbox');
  if (!d.exists) d.create({ intermediates: true, idempotent: true });
  return d;
}

function deleteLocal(uri: string) {
  try {
    const f = new File(uri);
    if (f.exists && uri.includes('/outbox/')) f.delete();
  } catch {
    // best effort
  }
}

let store: SQLiteQueueStore | MemoryQueueStore;
try {
  store = new SQLiteQueueStore();
} catch {
  store = new MemoryQueueStore();
}

export const outbox = new OfflineQueue(
  store,
  {
    message: async (p: MessagePayload) => {
      // Replay through the same streaming endpoint; the idempotency key stops duplicates.
      await sendMessageStream(p.conversation_id, p.text, p.idempotency_key, () => {});
      await queryClient.invalidateQueries({ queryKey: qk.messages(p.conversation_id) });
    },
    upload: async (p: UploadPayload) => {
      await api.uploadDocument(p.case_id, { uri: p.uri, name: p.name, type: p.type }, p.doc_type);
      deleteLocal(p.uri);
      await queryClient.invalidateQueries({ queryKey: qk.case(p.case_id) });
    },
  },
  {
    newId: () => randomUUID(),
    onDropped: (item) => {
      if (item.kind === 'upload') {
        try {
          deleteLocal((JSON.parse(item.payload) as UploadPayload).uri);
        } catch {
          // ignore
        }
      }
    },
  },
);

/** Queue a chat message to send later. Keeps the idempotency key so replays are safe. */
export function queueMessage(conversation_id: string, text: string, idempotency_key: string) {
  return outbox.enqueue('message', { conversation_id, text, idempotency_key });
}

/** Copy the file into app storage (cache can be cleared by Android) and queue the upload. */
export async function queueUpload(p: UploadPayload) {
  const src = new File(p.uri);
  const dest = new File(outboxDir(), `${randomUUID()}-${p.name}`);
  await src.copy(dest);
  return outbox.enqueue('upload', { ...p, uri: dest.uri });
}

let started = false;
/** Flush when the app comes to the foreground or the network returns. Call once at startup. */
export function startOutboxSync(): () => void {
  if (started) return () => {};
  started = true;
  const flush = () => {
    outbox.flush().catch(() => {});
  };
  const unsubNet = NetInfo.addEventListener((s) => {
    if (s.isConnected && s.isInternetReachable !== false) flush();
  });
  const sub = AppState.addEventListener('change', (st) => {
    if (st === 'active') flush();
  });
  const timer = setInterval(flush, 30_000);
  flush();
  return () => {
    started = false;
    unsubNet();
    sub.remove();
    clearInterval(timer);
  };
}

export function useOutbox(filter?: (item: QueueItem) => boolean): QueueItem[] {
  const [items, setItems] = useState<QueueItem[]>([]);
  useEffect(() => {
    let alive = true;
    outbox
      .list()
      .then((l) => alive && setItems(l))
      .catch(() => {});
    const unsub = outbox.subscribe((l) => alive && setItems(l));
    return () => {
      alive = false;
      unsub();
    };
  }, []);
  return filter ? items.filter(filter) : items;
}

export function useIsOnline(): boolean {
  const s = useNetInfo();
  // Unknown (null) counts as online so we do not flash an offline banner at startup.
  return s.isConnected !== false && s.isInternetReachable !== false;
}

export async function clearOutbox() {
  const items = await outbox.list();
  for (const it of items) await outbox.remove(it.id);
  try {
    const d = new Directory(Paths.document, 'outbox');
    if (d.exists) d.delete();
  } catch {
    // ignore
  }
}
