import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@/api-client/client";
import type { Campaign, Offer, Segment } from "@/api-client/types";
import { Button } from "@/components/ui/Button";
import { Badge, Card, PageHeader } from "@/components/ui/Card";
import { Confirm, Dialog } from "@/components/ui/Dialog";
import { Field, Input, Select } from "@/components/ui/Field";
import { QueryState } from "@/components/ui/States";
import { Table } from "@/components/ui/Table";
import { formatINR } from "@/lib/money";

interface Template { name: string; language: string; category: string; status: string }
interface Results { status: string; queued: number; sent: number; delivered: number; read: number; failed: number; cancelled: number; redemptions: number; salesFromRedemptions: string; discountGiven: string }

const KINDS = [
  { value: "MANUAL", label: "One-off message" },
  { value: "BIRTHDAY", label: "Birthday (automatic)" },
  { value: "ANNIVERSARY", label: "Anniversary (automatic)" },
  { value: "WINBACK", label: "Win back inactive customers (automatic)" },
];

/** WhatsApp promotions: audience, message, schedule, results (PRM-01..PRM-07). Only opted-in customers receive them. */
export function CampaignsPage() {
  const list = useQuery({ queryKey: ["campaigns"], queryFn: () => api.get<Campaign[]>("/campaigns") });
  const [wizard, setWizard] = useState(false);
  const [results, setResults] = useState<Campaign | null>(null);
  return (
    <div className="space-y-4">
      <PageHeader title="Promotions" actions={<Button onClick={() => setWizard(true)}>New campaign</Button>} />
      <QueryState query={list} isEmpty={(d) => !d.length} empty="No campaigns yet.">
        {(rows) => (
          <Table
            rows={rows}
            rowKey={(r) => r.id}
            onRowClick={setResults}
            columns={[
              { key: "n", header: "Name", render: (r) => r.name },
              { key: "k", header: "Kind", render: (r) => KINDS.find((k) => k.value === r.kind)?.label ?? r.kind },
              { key: "s", header: "Status", render: (r) => <Badge tone={r.status === "DONE" ? "green" : r.status === "CANCELLED" ? "slate" : "blue"}>{r.status}</Badge> },
              { key: "w", header: "Scheduled", render: (r) => (r.scheduledAt ? new Date(r.scheduledAt).toLocaleString() : "—") },
            ]}
          />
        )}
      </QueryState>
      {wizard ? <CampaignWizard onClose={() => setWizard(false)} /> : null}
      {results ? <ResultsDialog campaign={results} onClose={() => setResults(null)} /> : null}
    </div>
  );
}

function CampaignWizard({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient();
  const segments = useQuery({ queryKey: ["segments"], queryFn: () => api.get<Segment[]>("/segments") });
  const offers = useQuery({ queryKey: ["offers"], queryFn: () => api.get<Offer[]>("/offers") });
  const templates = useQuery({ queryKey: ["wa-templates"], queryFn: () => api.get<Template[]>("/messages/templates") });
  const [step, setStep] = useState(1);
  const [f, setF] = useState({ name: "", kind: "MANUAL", audienceSegmentId: "", template: "", messageText: "", offerId: "", winbackDays: "60", at: "" });
  const [brief, setBrief] = useState("");
  const [media, setMedia] = useState<File | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) => setF({ ...f, [k]: e.target.value });

  const draft = async () => {
    setErr(null);
    setBusy(true);
    try {
      const r = await api.post<{ message: string }>("/campaigns:draft-message", { brief });
      setF((x) => ({ ...x, messageText: r.message }));
    } catch (e) {
      setErr(e instanceof Error ? e.message : "AI not available — write the message yourself");
    } finally {
      setBusy(false);
    }
  };

  const finish = async (schedule: boolean) => {
    setErr(null);
    if (!f.name.trim()) return setErr("Name the campaign");
    if (!f.template) return setErr("Choose an approved WhatsApp template");
    setBusy(true);
    try {
      const c = await api.post<Campaign>("/campaigns", {
        name: f.name.trim(),
        kind: f.kind,
        audienceSegmentId: f.audienceSegmentId || null,
        template: f.template,
        messageText: f.messageText,
        offerId: f.offerId || null,
        winbackDays: f.kind === "WINBACK" ? Number(f.winbackDays) : null,
      });
      if (media) {
        const form = new FormData();
        form.append("file", media);
        await api.post(`/campaigns/${c.id}/media`, undefined, { form });
      }
      if (schedule) await api.post(`/campaigns/${c.id}:schedule`, { at: f.at ? new Date(f.at).toISOString() : null });
      await qc.invalidateQueries({ queryKey: ["campaigns"] });
      onClose();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Could not save");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} title={`New campaign — step ${step} of 3`} wide>
      <div className="space-y-3">
        {step === 1 ? (
          <>
            <Field label="Name">{(p) => <Input {...p} value={f.name} onChange={set("name")} />}</Field>
            <Field label="Kind">{(p) => <Select {...p} value={f.kind} onChange={set("kind")}>{KINDS.map((k) => <option key={k.value} value={k.value}>{k.label}</option>)}</Select>}</Field>
            {f.kind === "WINBACK" ? <Field label="No visit for (days)">{(p) => <Input {...p} value={f.winbackDays} onChange={set("winbackDays")} />}</Field> : null}
            <Field label="Audience" hint="Only customers who agreed to receive promotions get a message.">
              {(p) => (
                <Select {...p} value={f.audienceSegmentId} onChange={set("audienceSegmentId")}>
                  <option value="">All opted-in customers</option>
                  {segments.data?.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
                </Select>
              )}
            </Field>
          </>
        ) : step === 2 ? (
          <>
            <Field label="WhatsApp template">
              {(p) => (
                <Select {...p} value={f.template} onChange={set("template")}>
                  <option value="">Choose…</option>
                  {templates.data?.filter((t) => t.status === "APPROVED" || !t.status).map((t) => <option key={t.name} value={t.name}>{t.name} ({t.language})</option>)}
                </Select>
              )}
            </Field>
            <div className="flex gap-2">
              <Input aria-label="Brief for AI" placeholder="Brief for AI, e.g. Diwali sale 20% off kurtas" value={brief} onChange={(e) => setBrief(e.target.value)} />
              <Button variant="secondary" loading={busy} disabled={!brief.trim()} onClick={() => void draft()}>Draft with AI</Button>
            </div>
            <label className="block text-sm">
              Message
              <textarea className="mt-1 w-full rounded-lg border p-2" rows={5} value={f.messageText} onChange={set("messageText")} />
            </label>
            <Field label="Linked offer">{(p) => <Select {...p} value={f.offerId} onChange={set("offerId")}><option value="">None</option>{offers.data?.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}</Select>}</Field>
            <label className="block text-sm">Image (optional)<input type="file" accept="image/*" className="mt-1 block" onChange={(e) => setMedia(e.target.files?.[0] ?? null)} /></label>
          </>
        ) : (
          <>
            <Card>
              <p className="font-medium">{f.name}</p>
              <p className="whitespace-pre-wrap text-sm">{f.messageText || "(template text only)"}</p>
            </Card>
            {f.kind === "MANUAL" ? <Field label="Send at" hint="Leave empty to send now">{(p) => <Input {...p} type="datetime-local" value={f.at} onChange={set("at")} />}</Field> : <p className="text-sm text-slate-600">Automatic campaigns send every day to customers who match.</p>}
          </>
        )}
        {err ? <p role="alert" className="text-sm text-red-600">{err}</p> : null}
        <div className="flex justify-between">
          <Button variant="secondary" disabled={step === 1} onClick={() => setStep(step - 1)}>Back</Button>
          {step < 3 ? (
            <Button onClick={() => setStep(step + 1)}>Next</Button>
          ) : (
            <div className="flex gap-2">
              <Button variant="secondary" loading={busy} onClick={() => void finish(false)}>Save draft</Button>
              <Button loading={busy} onClick={() => void finish(true)}>{f.kind === "MANUAL" ? "Schedule" : "Turn on"}</Button>
            </div>
          )}
        </div>
      </div>
    </Dialog>
  );
}

function ResultsDialog({ campaign, onClose }: { campaign: Campaign; onClose: () => void }) {
  const qc = useQueryClient();
  const r = useQuery({ queryKey: ["campaign-results", campaign.id], queryFn: () => api.get<Results>(`/campaigns/${campaign.id}/results`) });
  const [cancel, setCancel] = useState(false);
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} title={campaign.name}>
      <QueryState query={r}>
        {(d) => (
          <dl className="grid grid-cols-2 gap-2 text-sm">
            {([["Queued", d.queued], ["Sent", d.sent], ["Delivered", d.delivered], ["Read", d.read], ["Failed", d.failed], ["Coupon redemptions", d.redemptions], ["Sales from redemptions", formatINR(d.salesFromRedemptions)], ["Discount given", formatINR(d.discountGiven)]] as const).map(([k, v]) => (
              <div key={k} className="rounded bg-slate-50 p-2"><dt className="text-slate-500">{k}</dt><dd className="text-lg font-semibold">{v}</dd></div>
            ))}
          </dl>
        )}
      </QueryState>
      {["SCHEDULED", "ACTIVE"].includes(campaign.status) ? <Button variant="danger" className="mt-3" onClick={() => setCancel(true)}>Cancel campaign</Button> : null}
      <Confirm open={cancel} onOpenChange={setCancel} danger title="Cancel this campaign?" message="Messages not yet sent will be cancelled." confirmLabel="Cancel campaign"
        onConfirm={() => void api.post(`/campaigns/${campaign.id}:cancel`).then(() => { void qc.invalidateQueries({ queryKey: ["campaigns"] }); onClose(); })} />
    </Dialog>
  );
}
