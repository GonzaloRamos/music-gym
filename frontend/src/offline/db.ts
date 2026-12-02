/**
 * Music Gym — Offline IndexedDB Storage (PWA L3 Resilience)
 * Stores:
 *   - pieces: cached MEI 5.1 XML + RoutineDetail keyed by `${routine_id}:${content_hash}`
 *   - renders: cached DOMPurify-sanitized Verovio SVG per `${content_hash}:${round_id}:${layout}`
 *   - outbox: offline practice session / round results / completion queue for background sync
 *   - localPainLog: Ley 25.326 local-only numerical pain entries (never sent unless consented)
 */

const DB_NAME = 'mgym-offline-v1';
const DB_VERSION = 1;

export interface CachedPieceRecord {
  key: string;
  routine_id: string;
  content_hash: string;
  mei_xml: string;
  updated_at: string;
}

export interface CachedRenderRecord {
  key: string;
  svg: string;
  verovio_version: string;
  updated_at: string;
}

export interface OutboxItem {
  id: string;
  method: 'PUT' | 'POST';
  path: string;
  body: Record<string, unknown>;
  idempotency_key: string;
  created_at: string;
  attempts: number;
}

export interface LocalPainEntry {
  id: string;
  session_id: string;
  recorded_at: string;
  pain_score: number;
  body_area: string;
  synced_with_consent: boolean;
}

type StoreName = 'pieces' | 'renders' | 'outbox' | 'localPainLog';

const memoryFallback: Record<StoreName, Map<string, unknown>> = {
  pieces: new Map(),
  renders: new Map(),
  outbox: new Map(),
  localPainLog: new Map(),
};

function hasIndexedDb(): boolean {
  return typeof indexedDB !== 'undefined';
}

function openDb(): Promise<IDBDatabase | null> {
  if (!hasIndexedDb()) return Promise.resolve(null);
  return new Promise((resolve) => {
    try {
      const req = indexedDB.open(DB_NAME, DB_VERSION);
      req.onupgradeneeded = () => {
        const db = req.result;
        if (!db.objectStoreNames.contains('pieces')) {
          db.createObjectStore('pieces', { keyPath: 'key' });
        }
        if (!db.objectStoreNames.contains('renders')) {
          db.createObjectStore('renders', { keyPath: 'key' });
        }
        if (!db.objectStoreNames.contains('outbox')) {
          db.createObjectStore('outbox', { keyPath: 'id' });
        }
        if (!db.objectStoreNames.contains('localPainLog')) {
          db.createObjectStore('localPainLog', { keyPath: 'id' });
        }
      };
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => resolve(null);
    } catch {
      resolve(null);
    }
  });
}

async function idbGet<T>(store: StoreName, key: string): Promise<T | null> {
  const db = await openDb();
  if (!db) {
    return (memoryFallback[store].get(key) as T | undefined) ?? null;
  }
  return new Promise((resolve) => {
    try {
      const tx = db.transaction(store, 'readonly');
      const req = tx.objectStore(store).get(key);
      req.onsuccess = () => resolve((req.result as T | undefined) ?? null);
      req.onerror = () => resolve(null);
    } catch {
      resolve(null);
    }
  });
}

async function idbPut<T extends { key?: string; id?: string }>(store: StoreName, value: T): Promise<void> {
  const k = value.key ?? value.id ?? '';
  memoryFallback[store].set(k, value);
  const db = await openDb();
  if (!db) return;
  await new Promise<void>((resolve) => {
    try {
      const tx = db.transaction(store, 'readwrite');
      tx.objectStore(store).put(value);
      tx.oncomplete = () => resolve();
      tx.onerror = () => resolve();
    } catch {
      resolve();
    }
  });
}

async function idbDelete(store: StoreName, key: string): Promise<void> {
  memoryFallback[store].delete(key);
  const db = await openDb();
  if (!db) return;
  await new Promise<void>((resolve) => {
    try {
      const tx = db.transaction(store, 'readwrite');
      tx.objectStore(store).delete(key);
      tx.oncomplete = () => resolve();
      tx.onerror = () => resolve();
    } catch {
      resolve();
    }
  });
}

async function idbGetAll<T>(store: StoreName): Promise<T[]> {
  const db = await openDb();
  if (!db) {
    return Array.from(memoryFallback[store].values()) as T[];
  }
  return new Promise((resolve) => {
    try {
      const tx = db.transaction(store, 'readonly');
      const req = tx.objectStore(store).getAll();
      req.onsuccess = () => resolve((req.result as T[]) ?? []);
      req.onerror = () => resolve([]);
    } catch {
      resolve([]);
    }
  });
}

export const offlineDb = {
  getPiece: (key: string) => idbGet<CachedPieceRecord>('pieces', key),
  putPiece: (rec: CachedPieceRecord) => idbPut('pieces', rec),

  getRender: (key: string) => idbGet<CachedRenderRecord>('renders', key),
  putRender: (rec: CachedRenderRecord) => idbPut('renders', rec),

  enqueueOutbox: (item: OutboxItem) => idbPut('outbox', item),
  listOutbox: () => idbGetAll<OutboxItem>('outbox'),
  removeOutbox: (id: string) => idbDelete('outbox', id),

  saveLocalPain: (entry: LocalPainEntry) => idbPut('localPainLog', entry),
  listLocalPain: () => idbGetAll<LocalPainEntry>('localPainLog'),
};
