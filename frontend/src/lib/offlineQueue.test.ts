import { describe, expect, it, vi } from "vitest";
import { ApiError } from "@/api-client/client";
import { enqueue, flush, loadQueue } from "./offlineQueue";

describe("offline count queue (CNT-02, journey 9)", () => {
  it("gives every scan its own clientScanId and keeps order", () => {
    const a = enqueue({ countId: "c1", barcode: "111", mode: "ADD" });
    const b = enqueue({ countId: "c1", barcode: "222", mode: "ADD" });
    expect(a.clientScanId).not.toBe(b.clientScanId);
    expect(loadQueue().map((s) => s.barcode)).toEqual(["111", "222"]);
  });

  it("stops at a network failure and keeps the rest for later", async () => {
    enqueue({ countId: "c1", barcode: "111", mode: "ADD" });
    enqueue({ countId: "c1", barcode: "222", mode: "ADD" });
    enqueue({ countId: "c1", barcode: "333", mode: "ADD" });
    const send = vi
      .fn()
      .mockResolvedValueOnce(undefined)
      .mockRejectedValueOnce(new ApiError({ title: "offline", status: 0, code: "OFFLINE" }));
    expect(await flush(send)).toEqual({ sent: 1, left: 2 });
    expect(loadQueue().map((s) => s.barcode)).toEqual(["222", "333"]);

    const ok = vi.fn().mockResolvedValue(undefined);
    expect(await flush(ok)).toEqual({ sent: 2, left: 0 });
    // The retried scan keeps its id, so the server can ignore a repeat.
    expect(ok.mock.calls[0]![0].barcode).toBe("222");
  });

  it("drops a scan the server rejects so it cannot block the queue", async () => {
    enqueue({ countId: "c1", barcode: "BAD", mode: "ADD" });
    enqueue({ countId: "c1", barcode: "222", mode: "ADD" });
    const send = vi.fn().mockRejectedValueOnce(new ApiError({ title: "No item", status: 404, code: "ITEM_NOT_FOUND" })).mockResolvedValueOnce(undefined);
    expect(await flush(send)).toEqual({ sent: 2, left: 0 });
  });
});
