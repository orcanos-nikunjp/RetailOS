import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@/api-client/client";
import type { Feedback, Page } from "@/api-client/types";
import { useAuth } from "@/app/auth";
import { Button } from "@/components/ui/Button";
import { Badge, Card, PageHeader } from "@/components/ui/Card";
import { Dialog } from "@/components/ui/Dialog";
import { Select } from "@/components/ui/Field";
import { QueryState } from "@/components/ui/States";
import { ASPECTS } from "./aspects";

interface Summary { count: number; lowRatings: number; open: number; averages: Record<string, string | null> }
interface Theme { theme: string; sentiment: string; mentions: number }


/** Feedback inbox, replies and AI themes (FDB-02..FDB-05). */
export function FeedbackPage() {
  const { can } = useAuth();
  const [lowOnly, setLowOnly] = useState(false);
  const [status, setStatus] = useState("");
  const [reply, setReply] = useState<Feedback | null>(null);
  const [themes, setThemes] = useState<Theme[] | null>(null);
  const [themeErr, setThemeErr] = useState<string | null>(null);
  const [themeBusy, setThemeBusy] = useState(false);
  const summary = useQuery({ queryKey: ["feedback-summary"], queryFn: () => api.get<Summary>("/feedback-summary") });
  const list = useQuery({ queryKey: ["feedback", lowOnly, status], queryFn: () => api.get<Page<Feedback>>("/feedback", { low_only: lowOnly, status, limit: 50 }) });
  const loadThemes = async () => {
    setThemeBusy(true);
    setThemeErr(null);
    try {
      setThemes((await api.post<{ themes: Theme[] }>("/feedback-summary:themes")).themes);
    } catch (e) {
      setThemeErr(e instanceof Error ? e.message : "AI not available");
    } finally {
      setThemeBusy(false);
    }
  };
  return (
    <div className="space-y-4">
      <PageHeader title="Feedback" />
      {summary.data ? (
        <div className="grid gap-3 sm:grid-cols-3 lg:grid-cols-6">
          <Card><p className="text-sm text-slate-500">Responses</p><p className="text-xl font-semibold">{summary.data.count}</p></Card>
          <Card><p className="text-sm text-slate-500">Waiting reply</p><p className="text-xl font-semibold">{summary.data.open}</p></Card>
          {ASPECTS.map(([k, label]) => (
            <Card key={k}><p className="text-sm text-slate-500">{label}</p><p className="text-xl font-semibold">{summary.data.averages[k] ?? "—"} ★</p></Card>
          ))}
        </div>
      ) : null}
      <Card title="What customers talk about" actions={<Button size="sm" variant="secondary" loading={themeBusy} onClick={() => void loadThemes()}>Find themes with AI</Button>}>
        {themeErr ? <p role="alert" className="text-sm text-red-600">{themeErr}</p> : null}
        {themes ? (
          themes.length ? (
            <ul className="flex flex-wrap gap-2">{themes.map((t) => <li key={t.theme}><Badge tone={t.sentiment === "negative" ? "red" : t.sentiment === "positive" ? "green" : "slate"}>{t.theme} · {t.mentions}</Badge></li>)}</ul>
          ) : <p className="text-sm text-slate-500">Not enough comments yet.</p>
        ) : <p className="text-sm text-slate-500">Only comment text is sent to AI — never names or phone numbers.</p>}
      </Card>
      <div className="flex flex-wrap gap-3">
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={lowOnly} onChange={(e) => setLowOnly(e.target.checked)} /> Low ratings only</label>
        <Select className="w-40" aria-label="Status" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">Any status</option><option value="NEW">New</option><option value="RESOLVED">Resolved</option>
        </Select>
      </div>
      <QueryState query={list} isEmpty={(d) => !d.items.length} empty="No feedback yet.">
        {(d) => (
          <ul className="space-y-2">
            {d.items.map((f) => (
              <li key={f.id}>
                <Card className={f.lowRating ? "border-red-300" : undefined}>
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap gap-2 text-sm">
                      {ASPECTS.map(([k, label]) => (f.ratings[k] != null ? <span key={k}>{label}: {"★".repeat(Number(f.ratings[k]))}</span> : null))}
                      {f.lowRating ? <Badge tone="red">low</Badge> : null}
                      <Badge>{f.status}</Badge>
                    </div>
                    <span className="text-xs text-slate-500">{new Date(f.createdAt).toLocaleString()}</span>
                  </div>
                  {f.comment ? <p className="mt-2">{f.comment}</p> : null}
                  {f.reply ? <p className="mt-2 rounded bg-slate-50 p-2 text-sm">Reply: {f.reply}</p> : null}
                  {can("feedback.reply") && f.status !== "RESOLVED" ? <Button size="sm" variant="secondary" className="mt-2" onClick={() => setReply(f)}>Reply / resolve</Button> : null}
                </Card>
              </li>
            ))}
          </ul>
        )}
      </QueryState>
      {reply ? <ReplyDialog fb={reply} onClose={() => setReply(null)} /> : null}
    </div>
  );
}

function ReplyDialog({ fb, onClose }: { fb: Feedback; onClose: () => void }) {
  const qc = useQueryClient();
  const [text, setText] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const send = async (resolve: boolean) => {
    try {
      await api.post(`/feedback/${fb.id}:reply`, { text, resolve });
      await qc.invalidateQueries({ queryKey: ["feedback"] });
      await qc.invalidateQueries({ queryKey: ["feedback-summary"] });
      onClose();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed");
    }
  };
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} title="Reply to feedback" description={fb.comment ?? undefined}>
      <textarea aria-label="Reply" className="w-full rounded-lg border p-2" rows={4} value={text} onChange={(e) => setText(e.target.value)} placeholder="Sent to the customer on WhatsApp if they agreed to messages" />
      {err ? <p role="alert" className="text-sm text-red-600">{err}</p> : null}
      <div className="mt-3 flex justify-end gap-2">
        <Button variant="secondary" onClick={() => void send(true)}>Resolve without reply</Button>
        <Button disabled={!text.trim()} onClick={() => void send(false)}>Send reply</Button>
      </div>
    </Dialog>
  );
}
