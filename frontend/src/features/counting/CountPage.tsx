import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "@/api-client/client";
import type { Category, CountSession, Variance } from "@/api-client/types";
import { useAuth } from "@/app/auth";
import { CameraScanner } from "@/components/CameraScanner";
import { Button } from "@/components/ui/Button";
import { Badge, Card, PageHeader } from "@/components/ui/Card";
import { Confirm } from "@/components/ui/Dialog";
import { Input, Select } from "@/components/ui/Field";
import { QueryState } from "@/components/ui/States";
import { Table } from "@/components/ui/Table";
import { formatINR, formatQty } from "@/lib/money";
import { enqueue, flush, loadQueue, type QueuedScan } from "@/lib/offlineQueue";
import { scanError, scanOk } from "@/lib/scanFeedback";

/** Stock-count sessions (CNT-01..CNT-06). */
export function CountListPage() {
  const qc = useQueryClient();
  const sessions = useQuery({ queryKey: ["count-sessions"], queryFn: () => api.get<CountSession[]>("/count-sessions") });
  const cats = useQuery({ queryKey: ["categories"], queryFn: () => api.get<Category[]>("/categories") });
  const [name, setName] = useState("");
  const [scope, setScope] = useState("all");
  const [err, setErr] = useState<string | null>(null);
  const start = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return setErr("Give the count a name, e.g. “Shirts rack — June”");
    try {
      await api.post("/count-sessions", { name: name.trim(), scope: scope === "all" ? { kind: "all", ids: [] } : { kind: "category", ids: [scope] } });
      setName("");
      setErr(null);
      await qc.invalidateQueries({ queryKey: ["count-sessions"] });
    } catch (e2) {
      setErr(e2 instanceof Error ? e2.message : "Failed");
    }
  };
  return (
    <div className="space-y-4">
      <PageHeader title="Stock count" />
      <Card title="Start a count">
        <form onSubmit={start} className="flex flex-wrap gap-2">
          <Input className="max-w-xs" aria-label="Count name" placeholder="Count name" value={name} onChange={(e) => setName(e.target.value)} />
          <Select className="max-w-xs" aria-label="Scope" value={scope} onChange={(e) => setScope(e.target.value)}>
            <option value="all">Whole shop</option>
            {cats.data?.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </Select>
          <Button type="submit">Start</Button>
        </form>
        {err ? <p role="alert" className="mt-2 text-sm text-red-600">{err}</p> : null}
      </Card>
      <QueryState query={sessions} isEmpty={(d) => !d.length} empty="No counts yet.">
        {(rows) => (
          <Table
            rows={rows}
            rowKey={(r) => r.id}
            columns={[
              { key: "name", header: "Name", render: (r) => <Link className="underline" to={`/count/${r.id}`}>{r.name}</Link> },
              { key: "status", header: "Status", render: (r) => <Badge tone={r.status === "APPROVED" ? "green" : "blue"}>{r.status}</Badge> },
              { key: "at", header: "Started", render: (r) => new Date(r.snapshotAt).toLocaleString() },
            ]}
          />
        )}
      </QueryState>
    </div>
  );
}

export function CountSessionPage() {
  const { id = "" } = useParams();
  const { can } = useAuth();
  const qc = useQueryClient();
  const session = useQuery({ queryKey: ["count-session", id], queryFn: () => api.get<CountSession>(`/count-sessions/${id}`) });
  const [tab, setTab] = useState<"scan" | "variance">("scan");
  return (
    <div className="space-y-4">
      <PageHeader title={session.data?.name ?? "Count"} actions={session.data ? <Badge>{session.data.status}</Badge> : null} />
      <div className="flex gap-2" role="tablist">
        <Button role="tab" aria-selected={tab === "scan"} variant={tab === "scan" ? "primary" : "secondary"} onClick={() => setTab("scan")}>
          Scan
        </Button>
        <Button role="tab" aria-selected={tab === "variance"} variant={tab === "variance" ? "primary" : "secondary"} onClick={() => setTab("variance")}>
          Differences
        </Button>
      </div>
      {tab === "scan" ? (
        <ScanPanel countId={id} disabled={session.data?.status === "APPROVED"} />
      ) : (
        <VariancePanel countId={id} canApprove={can("count.approve") && session.data?.status !== "APPROVED"} onApproved={() => void qc.invalidateQueries({ queryKey: ["count-session", id] })} />
      )}
    </div>
  );
}

/** Scans are queued on the phone and sent in order, so a weak Wi-Fi signal in the stockroom loses nothing. */
export function ScanPanel({ countId, disabled }: { countId: string; disabled?: boolean }) {
  const [code, setCode] = useState("");
  const [qty, setQty] = useState("1");
  const [camera, setCamera] = useState(false);
  const [pending, setPending] = useState(() => loadQueue().filter((s) => s.countId === countId).length);
  const [log, setLog] = useState<Array<{ code: string; ok: boolean; text: string }>>([]);

  const send = useCallback(async (s: QueuedScan) => {
    try {
      await api.post(`/count-sessions/${s.countId}/scans`, { barcode: s.barcode, qty: s.qty, mode: s.mode, clientScanId: s.clientScanId });
      setLog((l) => [{ code: s.barcode, ok: true, text: `+${s.qty ?? 1}` }, ...l].slice(0, 30));
    } catch (e) {
      if ((e as { code?: string }).code !== "OFFLINE") {
        scanError();
        setLog((l) => [{ code: s.barcode, ok: false, text: e instanceof Error ? e.message : "rejected" }, ...l].slice(0, 30));
      }
      throw e;
    }
  }, []);

  const sync = useCallback(async () => {
    await flush(send);
    setPending(loadQueue().filter((s) => s.countId === countId).length);
  }, [send, countId]);

  useEffect(() => {
    void sync();
    const id = setInterval(() => void sync(), 10_000);
    window.addEventListener("online", sync);
    return () => {
      clearInterval(id);
      window.removeEventListener("online", sync);
    };
  }, [sync]);

  const scan = (barcode: string) => {
    if (disabled) return;
    enqueue({ countId, barcode, qty: qty || "1", mode: "ADD" });
    scanOk();
    setPending((p) => p + 1);
    void sync();
  };

  return (
    <Card>
      {disabled ? <p className="mb-2 text-sm text-slate-500">This count is approved; scanning is closed.</p> : null}
      <form
        className="flex flex-wrap gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (code.trim()) scan(code.trim());
          setCode("");
        }}
      >
        <Input autoFocus disabled={disabled} className="max-w-xs" aria-label="Scan barcode" placeholder="Scan barcode" value={code} onChange={(e) => setCode(e.target.value)} />
        <Input disabled={disabled} className="w-20" aria-label="Quantity" inputMode="decimal" value={qty} onChange={(e) => setQty(e.target.value)} />
        <Button type="submit" disabled={disabled}>
          Count
        </Button>
        <Button variant="secondary" disabled={disabled} onClick={() => setCamera((c) => !c)}>
          📷 Camera
        </Button>
      </form>
      <p className="mt-2 text-sm" aria-live="polite" data-testid="pending">
        {pending ? <Badge tone="amber">{pending} scans waiting to send</Badge> : <Badge tone="green">All scans sent</Badge>}
      </p>
      {camera ? <div className="mt-2"><CameraScanner onScan={scan} onClose={() => setCamera(false)} /></div> : null}
      <ul className="mt-3 space-y-1 text-sm">
        {log.map((l, i) => (
          <li key={i} className={l.ok ? "text-slate-700" : "text-red-600"}>
            {l.code} — {l.text}
          </li>
        ))}
      </ul>
    </Card>
  );
}

function VariancePanel({ countId, canApprove, onApproved }: { countId: string; canApprove: boolean; onApproved: () => void }) {
  const qc = useQueryClient();
  const [onlyDiff, setOnlyDiff] = useState(true);
  const [selected, setSelected] = useState<string[]>([]);
  const [confirm, setConfirm] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const q = useQuery({ queryKey: ["variance", countId, onlyDiff], queryFn: () => api.get<Variance[]>(`/count-sessions/${countId}/variance`, { only_differences: onlyDiff }) });
  const act = async (fn: () => Promise<unknown>, ok: string) => {
    try {
      await fn();
      setMsg(ok);
      setSelected([]);
      await qc.invalidateQueries({ queryKey: ["variance", countId] });
    } catch (e) {
      setMsg(e instanceof Error ? e.message : "Failed");
    }
  };
  return (
    <Card>
      <div className="mb-3 flex flex-wrap items-center gap-3">
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={onlyDiff} onChange={(e) => setOnlyDiff(e.target.checked)} /> Only differences
        </label>
        <Button size="sm" variant="secondary" disabled={!selected.length} onClick={() => void act(() => api.post(`/count-sessions/${countId}:recount`, { lineIds: selected }), "Marked for recount")}>
          Recount selected
        </Button>
        {canApprove ? (
          <Button size="sm" onClick={() => setConfirm(true)}>
            Approve and adjust stock
          </Button>
        ) : null}
      </div>
      {msg ? <p className="mb-2 text-sm">{msg}</p> : null}
      <QueryState query={q} isEmpty={(d) => !d.length} empty="No differences — counted stock matches.">
        {(rows) => (
          <Table
            rows={rows}
            rowKey={(r) => r.lineId}
            columns={[
              {
                key: "sel",
                header: "",
                render: (r) => (
                  <input
                    type="checkbox"
                    aria-label={`Select ${r.itemCode}`}
                    checked={selected.includes(r.lineId)}
                    onChange={(e) => setSelected(e.target.checked ? [...selected, r.lineId] : selected.filter((s) => s !== r.lineId))}
                  />
                ),
              },
              { key: "v", header: "Item", render: (r) => <>{r.name} <span className="font-mono text-xs text-slate-500">{r.itemCode}</span></> },
              { key: "e", header: "Expected", align: "right", render: (r) => formatQty(r.expected) },
              { key: "c", header: "Counted", align: "right", render: (r) => formatQty(r.counted) },
              { key: "d", header: "Difference", align: "right", render: (r) => <span className={Number(r.difference) < 0 ? "text-red-600" : "text-green-700"}>{formatQty(r.difference)}</span> },
              { key: "val", header: "Value", align: "right", render: (r) => (r.value != null ? formatINR(r.value) : "—") },
              { key: "r", header: "", render: (r) => (r.recount ? <Badge tone="amber">recount</Badge> : null) },
            ]}
          />
        )}
      </QueryState>
      <Confirm
        open={confirm}
        onOpenChange={setConfirm}
        title="Approve this count?"
        message="Stock will be adjusted to the counted quantities. This is recorded in the audit log."
        confirmLabel="Approve"
        onConfirm={() => void act(() => api.post(`/count-sessions/${countId}:approve`), "Count approved; stock adjusted.").then(onApproved)}
      />
    </Card>
  );
}
