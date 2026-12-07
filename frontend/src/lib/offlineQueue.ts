/**
 * Offline-tolerant queue for stock-count scans. Each scan gets a clientScanId, so sending it twice after a
 * dropped connection is harmless: the server ignores repeats.
 */
export interface QueuedScan {
  clientScanId: string;
  countId: string;
  barcode: string;
  qty?: string;
  mode: "ADD" | "SET";
}

const KEY = "retailos.countQueue";

export function loadQueue(storage: Storage = localStorage): QueuedScan[] {
  try {
    return JSON.parse(storage.getItem(KEY) ?? "[]") as QueuedScan[];
  } catch {
    return [];
  }
}

function save(items: QueuedScan[], storage: Storage): void {
  storage.setItem(KEY, JSON.stringify(items));
}

export function enqueue(scan: Omit<QueuedScan, "clientScanId">, storage: Storage = localStorage): QueuedScan {
  const item = { ...scan, clientScanId: crypto.randomUUID() };
  save([...loadQueue(storage), item], storage);
  return item;
}

/** Send queued scans in order; stops at the first network failure and keeps the rest for later. */
export async function flush(
  send: (scan: QueuedScan) => Promise<void>,
  storage: Storage = localStorage,
): Promise<{ sent: number; left: number }> {
  let items = loadQueue(storage);
  let sent = 0;
  while (items.length) {
    const [first, ...rest] = items as [QueuedScan, ...QueuedScan[]];
    try {
      await send(first);
    } catch (err) {
      if ((err as { code?: string }).code === "OFFLINE" || (err as { status?: number }).status === 0) break;
      // a rejected scan (unknown barcode, closed count) is dropped so it can't block the queue
    }
    items = rest;
    save(items, storage);
    sent += 1;
  }
  return { sent, left: items.length };
}
