import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Bar, BarChart, CartesianGrid, Cell, Line, LineChart, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, download, request } from "@/api-client/client";
import type { ReportResult } from "@/api-client/types";
import { useAuth } from "@/app/auth";
import { Button } from "@/components/ui/Button";
import { Card, PageHeader } from "@/components/ui/Card";
import { Input, Select } from "@/components/ui/Field";
import { QueryState } from "@/components/ui/States";

type Kind = "sales" | "stock" | "gst" | "performance";
const OPTIONS: Record<Kind, { param: string; values: Array<[string, string]>; dates: boolean; perm?: string }> = {
  sales: { param: "group_by", dates: true, values: [["day", "By day"], ["month", "By month"], ["department", "By department"], ["category", "By category"], ["item", "By item"], ["size", "By size"], ["colour", "By colour"], ["brand", "By brand"], ["employee", "By employee"], ["payment_mode", "By payment mode"], ["customer_type", "New vs returning"], ["customer", "By customer"]] },
  stock: { param: "kind", dates: false, values: [["on_hand", "Stock on hand"], ["slow_moving", "Slow moving"], ["dead", "Dead stock"], ["ageing", "Ageing"]] },
  gst: { param: "kind", dates: true, perm: "reports.all", values: [["rate_hsn", "By rate and HSN"], ["b2b_b2c", "B2B vs B2C"], ["b2b_invoices", "B2B invoices"], ["credit_notes", "Credit notes"]] },
  performance: { param: "kind", dates: true, values: [["offers", "Offers"], ["discounts", "Discounts"], ["returns", "Returns"], ["cancelled", "Cancelled bills"], ["employees", "Employees"]] },
};
// Colour-blind safe categorical palette.
const COLOURS = ["#0f766e", "#e69f00", "#56b4e9", "#cc79a7", "#009e73", "#d55e00", "#0072b2", "#999999"];

function monthStart(): string {
  const d = new Date();
  return new Date(d.getFullYear(), d.getMonth(), 1).toLocaleDateString("en-CA");
}

/** Standard reports with export, and questions in plain words answered by AI (RPT-02..RPT-09). */
export function ReportsPage() {
  const { can } = useAuth();
  const [kind, setKind] = useState<Kind>("sales");
  const [value, setValue] = useState("day");
  const [from, setFrom] = useState(monthStart());
  const [to, setTo] = useState(new Date().toLocaleDateString("en-CA"));
  const [days, setDays] = useState("90");
  const opt = OPTIONS[kind];
  const query = { [opt.param]: value, ...(opt.dates ? { date_from: from, date_to: to } : { days }) };
  const report = useQuery({ queryKey: ["report", kind, query], queryFn: () => api.get<ReportResult>(`/reports/${kind}`, { ...query, format: "json" }) });
  const exportAs = (format: string) => void download(`/reports/${kind}`, { ...query, format }, `report.${format}`);

  return (
    <div className="space-y-4">
      <PageHeader title="Reports" />
      {can("reports.ai") ? <AskBox /> : null}
      <Card>
        <div className="flex flex-wrap items-end gap-2">
          <Select aria-label="Report" className="w-40" value={kind} onChange={(e) => { const k = e.target.value as Kind; setKind(k); setValue(OPTIONS[k].values[0]![0]); }}>
            <option value="sales">Sales</option>
            <option value="stock">Stock</option>
            {can("reports.all") ? <option value="gst">GST</option> : null}
            <option value="performance">Performance</option>
          </Select>
          <Select aria-label="View" className="w-48" value={value} onChange={(e) => setValue(e.target.value)}>
            {opt.values.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </Select>
          {opt.dates ? (
            <>
              <label className="text-sm">From<Input type="date" value={from} onChange={(e) => setFrom(e.target.value)} /></label>
              <label className="text-sm">To<Input type="date" value={to} onChange={(e) => setTo(e.target.value)} /></label>
            </>
          ) : (
            <label className="text-sm">Days<Input className="w-24" value={days} onChange={(e) => setDays(e.target.value)} /></label>
          )}
          <div className="ml-auto flex gap-1">
            {["csv", "xlsx", "pdf"].map((f) => <Button key={f} size="sm" variant="secondary" onClick={() => exportAs(f)}>{f.toUpperCase()}</Button>)}
          </div>
        </div>
      </Card>
      <QueryState query={report} isEmpty={(d) => !d.rows.length} empty="No data for these dates.">
        {(d) => <ReportView result={d} />}
      </QueryState>
    </div>
  );
}

function AskBox() {
  const qc = useQueryClient();
  const [question, setQuestion] = useState("");
  const [result, setResult] = useState<ReportResult | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const ask = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!question.trim()) return;
    setBusy(true);
    setErr(null);
    setSaved(false);
    try {
      setResult(await api.post<ReportResult>("/reports/ai", { question }));
    } catch (e2) {
      setErr(e2 instanceof Error ? e2.message : "AI could not answer — try the standard reports below.");
    } finally {
      setBusy(false);
    }
  };
  return (
    <Card title="Ask a question">
      <form onSubmit={ask} className="flex gap-2">
        <Input aria-label="Question" placeholder="e.g. Which sizes of kurtas sold most last month?" value={question} onChange={(e) => setQuestion(e.target.value)} />
        <Button type="submit" loading={busy}>Ask</Button>
      </form>
      {err ? <p role="alert" className="mt-2 text-sm text-red-600">{err}</p> : null}
      {result ? (
        <div className="mt-3 space-y-2">
          {result.interpretation ? <p className="text-sm text-slate-600">Showing: {result.interpretation}</p> : null}
          <ReportView result={result} />
          <div className="flex gap-2">
            {result.plan ? <Button size="sm" variant="secondary" disabled={saved} onClick={() => void api.post("/saved-reports", { name: result.title, question, plan: result.plan }).then(() => { setSaved(true); void qc.invalidateQueries({ queryKey: ["saved-reports"] }); })}>{saved ? "Saved" : "Save report"}</Button> : null}
            {result.plan ? ["csv", "xlsx"].map((f) => <Button key={f} size="sm" variant="ghost" onClick={() => void exportPlan(result.plan!, f)}>{f.toUpperCase()}</Button>) : null}
          </div>
        </div>
      ) : null}
    </Card>
  );
}

async function exportPlan(plan: Record<string, unknown>, format: string) {
  const res = await request<Response>("/reports/plan", { method: "POST", body: { plan, format }, raw: true });
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = `report.${format}`;
  a.click();
  URL.revokeObjectURL(url);
}

export function ReportView({ result }: { result: ReportResult }) {
  const [x, ...ys] = result.columns;
  const numeric = ys.filter((_, i) => result.rows.every((r) => r[i + 1] === null || !Number.isNaN(Number(r[i + 1]))));
  const data = result.rows.slice(0, 100).map((r) => Object.fromEntries(result.columns.map((c, i) => [c, numeric.includes(c) ? Number(r[i]) : r[i]])));
  const y = numeric[0];
  return (
    <Card title={result.title}>
      {result.chart !== "table" && x && y ? (
        <div className="h-64" role="img" aria-label={`${result.chart} chart of ${y} by ${x}`}>
          <ResponsiveContainer>
            {result.chart === "line" ? (
              <LineChart data={data}><CartesianGrid strokeDasharray="3 3" /><XAxis dataKey={x} /><YAxis /><Tooltip /><Line dataKey={y} stroke={COLOURS[0]} strokeWidth={2} dot={false} /></LineChart>
            ) : result.chart === "pie" ? (
              <PieChart><Pie data={data} dataKey={y} nameKey={x} label>{data.map((_, i) => <Cell key={i} fill={COLOURS[i % COLOURS.length]} />)}</Pie><Tooltip /></PieChart>
            ) : (
              <BarChart data={data}><CartesianGrid strokeDasharray="3 3" /><XAxis dataKey={x} /><YAxis /><Tooltip /><Bar dataKey={y} fill={COLOURS[0]} /></BarChart>
            )}
          </ResponsiveContainer>
        </div>
      ) : null}
      <div className="mt-3 max-h-96 overflow-auto">
        <table className="min-w-full text-sm">
          <thead className="sticky top-0 bg-white text-left text-slate-600"><tr>{result.columns.map((c) => <th key={c} className="px-2 py-1">{c.replace(/_/g, " ")}</th>)}</tr></thead>
          <tbody className="divide-y">{result.rows.map((r, i) => <tr key={i}>{r.map((v, j) => <td key={j} className={`px-2 py-1 ${typeof v === "number" || (v !== null && !Number.isNaN(Number(v))) ? "text-right tabular-nums" : ""}`}>{v ?? ""}</td>)}</tr>)}</tbody>
        </table>
      </div>
    </Card>
  );
}
