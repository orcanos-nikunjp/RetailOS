import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "@/api-client/client";
import { Badge, Card, PageHeader } from "@/components/ui/Card";
import { QueryState } from "@/components/ui/States";
import { formatINR, formatQty } from "@/lib/money";

interface Dashboard {
  date: string;
  sales: string;
  bills: number;
  averageBill: string;
  topItems: Array<{ itemCode: string; name: string; qty: string; netSales: string }>;
  paymentModes: Array<{ mode: string; amount: string }>;
  lowStock: Array<{ itemCode: string; name: string; onHand: string; reorderLevel: string }>;
  lowRatingFeedback?: number;
  backup?: { status: string; lastBackupAt: string | null; stale: boolean };
  messageQueue?: { counts: Record<string, number>; recentFailures: Array<{ id: string; template: string; error: string | null }> };
  ai?: { enabled: boolean; budgetState: string; spentThisMonthUsd: string; monthlyBudgetUsd: string };
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <Card>
      <p className="text-sm text-slate-500">{label}</p>
      <p className="text-2xl font-semibold tabular-nums">{value}</p>
    </Card>
  );
}

/** Today at a glance, with alerts that need the owner (RPT-01). */
export function DashboardPage() {
  const q = useQuery({ queryKey: ["dashboard"], queryFn: () => api.get<Dashboard>("/reports/dashboard"), refetchInterval: 60_000 });
  return (
    <div>
      <PageHeader title="Today" />
      <QueryState query={q}>
        {(d) => (
          <div className="space-y-4">
            <Alerts d={d} />
            <div className="grid gap-4 sm:grid-cols-3">
              <Stat label="Sales" value={formatINR(d.sales)} />
              <Stat label="Bills" value={String(d.bills)} />
              <Stat label="Average bill" value={formatINR(d.averageBill)} />
            </div>
            <div className="grid gap-4 lg:grid-cols-3">
              <Card title="Top items">
                {d.topItems.length ? (
                  <ul className="space-y-1 text-sm">
                    {d.topItems.map((i) => (
                      <li key={i.itemCode} className="flex justify-between">
                        <span>
                          {i.name} <span className="text-slate-500">×{formatQty(i.qty)}</span>
                        </span>
                        <span className="tabular-nums">{formatINR(i.netSales)}</span>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-sm text-slate-500">No sales yet today.</p>
                )}
              </Card>
              <Card title="Payments">
                <ul className="space-y-1 text-sm">
                  {d.paymentModes.map((m) => (
                    <li key={m.mode} className="flex justify-between">
                      <span>{m.mode}</span>
                      <span className="tabular-nums">{formatINR(m.amount)}</span>
                    </li>
                  ))}
                </ul>
              </Card>
              <Card title="Low stock" actions={<Link className="text-sm underline" to="/stock?low=1">See all</Link>}>
                <ul className="space-y-1 text-sm">
                  {d.lowStock.map((s) => (
                    <li key={s.itemCode} className="flex justify-between">
                      <span>{s.name}</span>
                      <span className="tabular-nums text-red-700">
                        {formatQty(s.onHand)} / {formatQty(s.reorderLevel)}
                      </span>
                    </li>
                  ))}
                </ul>
              </Card>
            </div>
          </div>
        )}
      </QueryState>
    </div>
  );
}

function Alerts({ d }: { d: Dashboard }) {
  const alerts: Array<{ tone: "red" | "amber"; text: string; to?: string }> = [];
  if (d.backup?.stale) alerts.push({ tone: "red", text: `Backup is out of date (last: ${d.backup.lastBackupAt ? new Date(d.backup.lastBackupAt).toLocaleString() : "never"}).`, to: "/settings?tab=backups" });
  if (d.lowRatingFeedback) alerts.push({ tone: "amber", text: `${d.lowRatingFeedback} low-rating feedback waiting for a reply.`, to: "/feedback" });
  const failed = d.messageQueue?.counts.FAILED ?? 0;
  if (failed) alerts.push({ tone: "amber", text: `${failed} WhatsApp messages failed.`, to: "/settings?tab=integrations" });
  if (d.ai && d.ai.budgetState !== "OK") alerts.push({ tone: "amber", text: `AI budget: ${d.ai.budgetState.toLowerCase()} ($${d.ai.spentThisMonthUsd} of $${d.ai.monthlyBudgetUsd}).` });
  if (!alerts.length) return null;
  return (
    <ul className="space-y-2">
      {alerts.map((a) => (
        <li key={a.text} className={`flex items-center justify-between rounded-lg p-3 ${a.tone === "red" ? "bg-red-50 text-red-800" : "bg-amber-50 text-amber-900"}`}>
          <span>
            <Badge tone={a.tone}>Alert</Badge> {a.text}
          </span>
          {a.to ? (
            <Link to={a.to} className="text-sm underline">
              Open
            </Link>
          ) : null}
        </li>
      ))}
    </ul>
  );
}
