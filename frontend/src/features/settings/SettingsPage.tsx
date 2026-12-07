import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api, getWithEtag } from "@/api-client/client";
import type { Audit, Backup, Integration, Page, Role, Store, User } from "@/api-client/types";
import { useAuth } from "@/app/auth";
import { Button } from "@/components/ui/Button";
import { Badge, Card, PageHeader } from "@/components/ui/Card";
import { Dialog } from "@/components/ui/Dialog";
import { Field, Input, Select } from "@/components/ui/Field";
import { QueryState } from "@/components/ui/States";
import { Table } from "@/components/ui/Table";

const TABS: Array<[string, string, string]> = [
  ["shop", "Shop", "settings.manage"],
  ["profile", "Business type", "settings.manage"],
  ["printers", "Printers", "settings.manage"],
  ["integrations", "WhatsApp & AI", "settings.manage"],
  ["users", "Users & roles", "users.manage"],
  ["backups", "Backups", "settings.manage"],
  ["audit", "Audit log", "audit.view"],
];

function useMsg() {
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const run = async (fn: () => Promise<unknown>, ok: string) => {
    setMsg(null);
    try {
      await fn();
      setMsg({ ok: true, text: ok });
      return true;
    } catch (e) {
      setMsg({ ok: false, text: e instanceof Error ? e.message : "Failed" });
      return false;
    }
  };
  const node = msg ? <p role={msg.ok ? "status" : "alert"} className={`mb-2 text-sm ${msg.ok ? "text-green-700" : "text-red-600"}`}>{msg.text}</p> : null;
  return { run, node };
}

/** Settings (SET-01..SET-08, USR-03..USR-06, NFR backups). */
export function SettingsPage() {
  const { can } = useAuth();
  const [params, setParams] = useSearchParams();
  const tabs = TABS.filter(([, , perm]) => can(perm));
  const tab = params.get("tab") ?? tabs[0]?.[0] ?? "shop";
  return (
    <div>
      <PageHeader title="Settings" />
      <div role="tablist" className="mb-4 flex flex-wrap gap-1 border-b">
        {tabs.map(([k, label]) => (
          <button key={k} role="tab" aria-selected={tab === k} onClick={() => setParams({ tab: k })} className={`rounded-t-lg px-3 py-2 text-sm ${tab === k ? "border-b-2 border-brand-700 font-medium" : "text-slate-600"}`}>
            {label}
          </button>
        ))}
      </div>
      {tab === "shop" ? <ShopTab /> : null}
      {tab === "profile" ? <ProfileTab /> : null}
      {tab === "printers" ? <PrintersTab /> : null}
      {tab === "integrations" ? <IntegrationsTab /> : null}
      {tab === "users" ? <UsersTab /> : null}
      {tab === "backups" ? <BackupsTab /> : null}
      {tab === "audit" ? <AuditTab /> : null}
    </div>
  );
}

function useStore() {
  return useQuery({ queryKey: ["store"], queryFn: () => getWithEtag<Store>("/settings/store") });
}

function ShopTab() {
  const q = useStore();
  return <QueryState query={q}>{(d) => <ShopForm key={d.etag} store={d.data} etag={d.etag} />}</QueryState>;
}

function ShopForm({ store: s, etag }: { store: Store; etag: string }) {
  const qc = useQueryClient();
  const { run, node } = useMsg();
  const [f, setF] = useState<Record<string, string>>({ name: s.name, address: s.address, gstin: s.gstin ?? "", stateCode: s.stateCode, phone: s.phone, invoicePrefix: s.invoicePrefix, creditNotePrefix: s.creditNotePrefix, invoiceFooter: s.invoiceFooter, returnPolicy: s.returnPolicy, fyStartMonth: String(s.fyStartMonth) });
  const fields: Array<[string, string]> = [["name", "Shop name"], ["address", "Address"], ["gstin", "GSTIN"], ["stateCode", "State code"], ["phone", "Phone"], ["invoicePrefix", "Invoice prefix"], ["creditNotePrefix", "Credit note prefix"], ["fyStartMonth", "Financial year starts (month 1–12)"], ["invoiceFooter", "Invoice footer"], ["returnPolicy", "Return policy (printed)"]];
  const save = (e: React.FormEvent) => {
    e.preventDefault();
    void run(async () => {
      await api.put("/settings/store", { ...f, gstin: f.gstin || null, fyStartMonth: Number(f.fyStartMonth) }, { ifMatch: etag });
      await qc.invalidateQueries({ queryKey: ["store"] });
    }, "Saved");
  };
  const logo = (file: File) => {
    const form = new FormData();
    form.append("file", file);
    void run(() => api.post("/settings/store/logo", undefined, { form }).then(() => qc.invalidateQueries({ queryKey: ["store"] })), "Logo updated");
  };
  return (
    <Card>
      {node}
      <form onSubmit={save} className="grid gap-3 md:grid-cols-2">
        {fields.map(([k, label]) => <Field key={k} label={label}>{(p) => <Input {...p} value={f[k] ?? ""} onChange={(e) => setF({ ...f, [k]: e.target.value })} />}</Field>)}
        <label className="text-sm">Logo<input type="file" accept="image/*" className="mt-1 block" onChange={(e) => e.target.files?.[0] && logo(e.target.files[0])} /></label>
        <Button type="submit" className="md:col-span-2">Save</Button>
      </form>
    </Card>
  );
}

function ProfileTab() {
  const profile = useQuery({ queryKey: ["profile-etag"], queryFn: () => getWithEtag<Record<string, unknown>>("/settings/business-profile") });
  return <QueryState query={profile}>{(d) => <ProfileForm key={d.etag} profile={d.data} etag={d.etag} />}</QueryState>;
}

function ProfileForm({ profile, etag }: { profile: Record<string, unknown>; etag: string }) {
  const qc = useQueryClient();
  const { run, node } = useMsg();
  const templates = useQuery({ queryKey: ["profile-templates"], queryFn: () => api.get<Array<{ key: string; name: string; businessType?: string }>>("/settings/business-profile/templates") });
  const [json, setJson] = useState(() => {
    const { terminology, featureFlags, units, sizeCharts } = profile;
    return JSON.stringify({ terminology, featureFlags, units, sizeCharts }, null, 2);
  });
  const [tpl, setTpl] = useState("");
  const save = () =>
    void run(async () => {
      let body: unknown;
      try {
        body = JSON.parse(json);
      } catch {
        throw new Error("The settings text is not valid JSON — check commas and quotes");
      }
      await api.put("/settings/business-profile", body, { ifMatch: etag });
      await qc.invalidateQueries({ queryKey: ["profile"] });
      await qc.invalidateQueries({ queryKey: ["profile-etag"] });
    }, "Saved — screens now use the new words");
  const exportProfile = async () => {
    const data = await api.get<unknown>("/settings/business-profile:export");
    const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = "business-profile.json";
    a.click();
    URL.revokeObjectURL(url);
  };
  return (
    <div className="space-y-4">
      {node}
      <Card title={`Current: ${String(profile.name ?? "")}`} actions={<Button size="sm" variant="secondary" onClick={() => void exportProfile()}>Export</Button>}>
        <label className="block text-sm">
          Words, features, units and size charts
          <textarea aria-label="Profile settings" className="mt-1 h-72 w-full rounded-lg border p-2 font-mono text-xs" value={json} onChange={(e) => setJson(e.target.value)} />
        </label>
        <Button className="mt-2" onClick={save}>Save</Button>
      </Card>
      <Card title="Apply a ready-made template">
        <div className="flex gap-2">
          <Select aria-label="Template" value={tpl} onChange={(e) => setTpl(e.target.value)}>
            <option value="">Choose…</option>
            {templates.data?.map((t) => <option key={t.key} value={t.key}>{t.name}</option>)}
          </Select>
          <Button disabled={!tpl} onClick={() => void run(async () => { await api.post("/settings/business-profile:apply", { template: tpl }); await qc.invalidateQueries(); }, "Template applied")}>Apply</Button>
        </div>
        <p className="mt-1 text-xs text-slate-500">Adds the template's categories and attributes. Existing products are kept.</p>
      </Card>
    </div>
  );
}

function PrintersTab() {
  const q = useStore();
  return <QueryState query={q}>{(d) => <PrintersForm key={d.etag} store={d.data} etag={d.etag} />}</QueryState>;
}

function PrintersForm({ store, etag }: { store: Store; etag: string }) {
  const qc = useQueryClient();
  const { run, node } = useMsg();
  const [p, setP] = useState<Record<string, { driver: string; host: string; port: string; widthMm: string }>>(() => {
    const cur = store.printers as Record<string, { driver?: string; host?: string; port?: number; widthMm?: number; width_mm?: number }>;
    return Object.fromEntries(["receipt", "label", "a4"].map((k) => [k, { driver: cur[k]?.driver ?? "browser", host: cur[k]?.host ?? "", port: String(cur[k]?.port ?? 9100), widthMm: String(cur[k]?.widthMm ?? cur[k]?.width_mm ?? (k === "label" ? 50 : 80)) }]));
  });
  const save = () =>
    void run(async () => {
      const printers = Object.fromEntries(Object.entries(p).map(([k, v]) => [k, { driver: v.driver, host: v.host || null, port: Number(v.port), widthMm: Number(v.widthMm) }]));
      await api.put("/settings/store", { printers }, { ifMatch: etag });
      await qc.invalidateQueries({ queryKey: ["store"] });
    }, "Printers saved");
  return (
    <Card>
      {node}
      <div className="space-y-3">
        {Object.entries(p).map(([k, v]) => (
          <fieldset key={k} className="grid items-end gap-2 rounded-lg border p-3 sm:grid-cols-5">
            <legend className="px-1 font-medium capitalize">{k === "a4" ? "A4 invoice" : `${k} printer`}</legend>
            <label className="text-sm">Type<Select value={v.driver} onChange={(e) => setP({ ...p, [k]: { ...v, driver: e.target.value } })}><option value="network">Network (IP)</option><option value="browser">Browser print</option></Select></label>
            <label className="text-sm">IP address<Input disabled={v.driver !== "network"} value={v.host} onChange={(e) => setP({ ...p, [k]: { ...v, host: e.target.value } })} /></label>
            <label className="text-sm">Port<Input disabled={v.driver !== "network"} value={v.port} onChange={(e) => setP({ ...p, [k]: { ...v, port: e.target.value } })} /></label>
            <label className="text-sm">Width mm<Input value={v.widthMm} onChange={(e) => setP({ ...p, [k]: { ...v, widthMm: e.target.value } })} /></label>
            <Button variant="secondary" onClick={() => void run(() => api.post(`/settings/printers/${k}:test`), "Test page sent")}>Test print</Button>
          </fieldset>
        ))}
        <Button onClick={save}>Save printers</Button>
      </div>
    </Card>
  );
}

function IntegrationsTab() {
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <IntegrationCard kind="whatsapp" title="WhatsApp Business (Cloud API)" fields={[["phone_number_id", "Phone number ID"], ["waba_id", "Business account ID"], ["app_secret", "App secret (webhook signature)"]]} secretLabel="Access token" />
      <IntegrationCard kind="ai" title="AI (Claude)" fields={[["model", "Model"], ["monthly_budget_usd", "Monthly budget (USD)"]]} secretLabel="API key" />
      <QueueCard />
      <AiCallsCard />
    </div>
  );
}

type IntegrationProps = { kind: string; title: string; fields: Array<[string, string]>; secretLabel: string };

function IntegrationCard(props: IntegrationProps) {
  const q = useQuery({ queryKey: ["integration", props.kind], queryFn: () => api.get<Integration>(`/settings/integrations/${props.kind}`) });
  return (
    <Card title={props.title} actions={q.data ? <Badge tone={q.data.enabled ? "green" : "slate"}>{q.data.enabled ? "on" : "off"}</Badge> : null}>
      <QueryState query={q}>{(d) => <IntegrationForm key={JSON.stringify(d)} {...props} data={d} />}</QueryState>
    </Card>
  );
}

function IntegrationForm({ kind, fields, secretLabel, data }: IntegrationProps & { data: Integration }) {
  const qc = useQueryClient();
  const { run, node } = useMsg();
  const [enabled, setEnabled] = useState(data.enabled);
  const [config, setConfig] = useState<Record<string, string>>(() => Object.fromEntries(Object.entries(data.config).map(([k, v]) => [k, String(v ?? "")])));
  const [secret, setSecret] = useState("");
  return (
    <>
      {node}
      <form className="space-y-2" onSubmit={(e) => { e.preventDefault(); void run(async () => { await api.put(`/settings/integrations/${kind}`, { enabled, config, secret: secret || null }); setSecret(""); await qc.invalidateQueries({ queryKey: ["integration", kind] }); }, "Saved"); }}>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} /> Enabled</label>
        {fields.map(([k, label]) => <Field key={k} label={label}>{(p) => <Input {...p} value={config[k] ?? ""} onChange={(e) => setConfig({ ...config, [k]: e.target.value })} />}</Field>)}
        <Field label={secretLabel} hint={data.hasSecret ? "A key is saved. Leave empty to keep it." : "Not set"}>{(p) => <Input {...p} type="password" autoComplete="off" value={secret} onChange={(e) => setSecret(e.target.value)} />}</Field>
        <Button type="submit">Save</Button>
      </form>
    </>
  );
}

function QueueCard() {
  const q = useQuery({ queryKey: ["queue-status"], queryFn: () => api.get<{ counts: Record<string, number>; recentFailures: Array<{ id: string; template: string; error: string | null }> }>("/messages/queue-status") });
  return (
    <Card title="WhatsApp message queue">
      <QueryState query={q}>
        {(d) => (
          <>
            <div className="flex flex-wrap gap-2">{Object.entries(d.counts).map(([k, v]) => <Badge key={k} tone={k === "FAILED" ? "red" : "slate"}>{k.toLowerCase()}: {v}</Badge>)}</div>
            <ul className="mt-2 text-sm">{d.recentFailures.map((f) => <li key={f.id} className="text-red-700">{f.template}: {f.error}</li>)}</ul>
          </>
        )}
      </QueryState>
    </Card>
  );
}

function AiCallsCard() {
  const status = useQuery({ queryKey: ["ai-status"], queryFn: () => api.get<{ enabled: boolean; model: string; monthlyBudgetUsd: string; spentThisMonthUsd: string; budgetState: string }>("/settings/ai/status") });
  const calls = useQuery({ queryKey: ["ai-calls"], queryFn: () => api.get<Array<{ at: string; feature: string; status: string; costUsd: string; latencyMs: number | null; errorCode: string | null }>>("/settings/ai/calls") });
  return (
    <Card title="AI usage">
      {status.data ? <p className="text-sm">Spent ${status.data.spentThisMonthUsd} of ${status.data.monthlyBudgetUsd} this month <Badge tone={status.data.budgetState === "OK" ? "green" : "amber"}>{status.data.budgetState}</Badge></p> : null}
      <ul className="mt-2 max-h-48 overflow-y-auto text-xs">
        {calls.data?.map((c, i) => <li key={i}>{new Date(c.at).toLocaleString()} · {c.feature} · {c.status}{c.errorCode ? ` (${c.errorCode})` : ""} · ${c.costUsd}</li>)}
      </ul>
    </Card>
  );
}

function UsersTab() {
  const qc = useQueryClient();
  const users = useQuery({ queryKey: ["users"], queryFn: () => api.get<User[]>("/users") });
  const roles = useQuery({ queryKey: ["roles"], queryFn: () => api.get<Role[]>("/roles") });
  const perms = useQuery({ queryKey: ["permissions"], queryFn: () => api.get<string[]>("/permissions") });
  const { run, node } = useMsg();
  const [newUser, setNewUser] = useState(false);
  const [editRole, setEditRole] = useState<Role | null>(null);
  return (
    <div className="space-y-4">
      {node}
      <Card title="Users" actions={<Button size="sm" onClick={() => setNewUser(true)}>Add user</Button>}>
        <QueryState query={users}>
          {(rows) => (
            <Table rows={rows} rowKey={(r) => r.id} columns={[
              { key: "u", header: "Username", render: (r) => r.username },
              { key: "n", header: "Name", render: (r) => r.fullName },
              { key: "e", header: "Email", render: (r) => r.email ?? "—" },
              { key: "r", header: "Role", render: (r) => (
                <Select aria-label={`Role of ${r.username}`} className="py-1" value={r.roleId} onChange={(e) => void run(() => api.patch(`/users/${r.id}`, { roleId: e.target.value }).then(() => qc.invalidateQueries({ queryKey: ["users"] })), "Role changed")}>
                  {roles.data?.map((ro) => <option key={ro.id} value={ro.id}>{ro.name}</option>)}
                </Select>
              ) },
              { key: "l", header: "Last sign-in", render: (r) => (r.lastLoginAt ? new Date(r.lastLoginAt).toLocaleString() : "never") },
              { key: "a", header: "", render: (r) => (
                <Button size="sm" variant={r.isActive ? "ghost" : "secondary"} onClick={() => void run(() => api.patch(`/users/${r.id}`, { isActive: !r.isActive }).then(() => qc.invalidateQueries({ queryKey: ["users"] })), r.isActive ? "User disabled" : "User enabled")}>
                  {r.isActive ? "Disable" : "Enable"}
                </Button>
              ) },
            ]} />
          )}
        </QueryState>
      </Card>
      <Card title="Roles">
        <ul className="divide-y">
          {roles.data?.map((r) => (
            <li key={r.id} className="flex items-center justify-between py-2">
              <span>{r.name} {r.isBuiltin ? <Badge>built-in</Badge> : null} <span className="block text-xs text-slate-500">{r.permissions.length} permissions · max discount {String(r.limits.max_discount_pct ?? "—")}%</span></span>
              <Button size="sm" variant="secondary" onClick={() => setEditRole(r)}>Edit</Button>
            </li>
          ))}
        </ul>
      </Card>
      {newUser ? <NewUserDialog roles={roles.data ?? []} onClose={() => setNewUser(false)} /> : null}
      {editRole ? <RoleDialog role={editRole} all={perms.data ?? []} onClose={() => setEditRole(null)} /> : null}
    </div>
  );
}

function NewUserDialog({ roles, onClose }: { roles: Role[]; onClose: () => void }) {
  const qc = useQueryClient();
  const { provider } = useAuth();
  const emailRequired = provider === "neon_auth";
  const [f, setF] = useState({ username: "", fullName: "", email: "", password: "", pin: "", roleId: roles.find((r) => r.name !== "Admin")?.id ?? roles[0]?.id ?? "" });
  const [err, setErr] = useState<string | null>(null);
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (emailRequired && !f.email.trim()) return setErr("Enter the email the user signs in with");
    if (f.password.length < 8) return setErr("Password needs at least 8 characters");
    if (f.pin && !/^\d{4,6}$/.test(f.pin)) return setErr("PIN must be 4 to 6 digits");
    try {
      await api.post("/users", { ...f, email: f.email.trim() || null, pin: f.pin || null });
      await qc.invalidateQueries({ queryKey: ["users"] });
      onClose();
    } catch (e2) {
      setErr(e2 instanceof Error ? e2.message : "Failed");
    }
  };
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} title="Add user">
      <form onSubmit={submit} className="space-y-2">
        <Field label="Username">{(p) => <Input {...p} value={f.username} onChange={(e) => setF({ ...f, username: e.target.value })} />}</Field>
        <Field label="Full name">{(p) => <Input {...p} value={f.fullName} onChange={(e) => setF({ ...f, fullName: e.target.value })} />}</Field>
        <Field label={emailRequired ? "Email (signs in with this)" : "Email (optional)"}>{(p) => <Input {...p} type="email" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} />}</Field>
        <Field label={emailRequired ? "First password (they change it on first sign-in)" : "Password"}>{(p) => <Input {...p} type="password" value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} />}</Field>
        <Field label="PIN (for quick sign-in)">{(p) => <Input {...p} type="password" inputMode="numeric" value={f.pin} onChange={(e) => setF({ ...f, pin: e.target.value })} />}</Field>
        <Field label="Role">{(p) => <Select {...p} value={f.roleId} onChange={(e) => setF({ ...f, roleId: e.target.value })}>{roles.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}</Select>}</Field>
        {err ? <p role="alert" className="text-sm text-red-600">{err}</p> : null}
        <Button type="submit">Create</Button>
      </form>
    </Dialog>
  );
}

function RoleDialog({ role, all, onClose }: { role: Role; all: string[]; onClose: () => void }) {
  const qc = useQueryClient();
  const [perms, setPerms] = useState(role.permissions);
  const [maxDiscount, setMaxDiscount] = useState(String(role.limits.max_discount_pct ?? ""));
  const [err, setErr] = useState<string | null>(null);
  const save = async () => {
    try {
      await api.patch(`/roles/${role.id}`, { permissions: perms, limits: { ...role.limits, max_discount_pct: maxDiscount ? Number(maxDiscount) : null } });
      await qc.invalidateQueries({ queryKey: ["roles"] });
      onClose();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed");
    }
  };
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} title={`Role: ${role.name}`} wide>
      <div className="grid gap-1 sm:grid-cols-2">
        {all.map((p) => <label key={p} className="flex items-center gap-2 text-sm"><input type="checkbox" checked={perms.includes(p)} onChange={(e) => setPerms(e.target.checked ? [...perms, p] : perms.filter((x) => x !== p))} />{p}</label>)}
      </div>
      <Field label="Max discount without approval (%)">{(p) => <Input {...p} value={maxDiscount} onChange={(e) => setMaxDiscount(e.target.value)} />}</Field>
      {err ? <p role="alert" className="text-sm text-red-600">{err}</p> : null}
      <Button className="mt-3" onClick={() => void save()}>Save role</Button>
    </Dialog>
  );
}

function BackupsTab() {
  const qc = useQueryClient();
  const list = useQuery({ queryKey: ["backups"], queryFn: () => api.get<Backup[]>("/backups") });
  const { run, node } = useMsg();
  const [restore, setRestore] = useState<Backup | null>(null);
  const [confirm, setConfirm] = useState("");
  const [pin, setPin] = useState("");
  return (
    <Card title="Backups" actions={<Button size="sm" onClick={() => void run(() => api.post("/backups").then(() => qc.invalidateQueries({ queryKey: ["backups"] })), "Backup finished")}>Back up now</Button>}>
      {node}
      <QueryState query={list} isEmpty={(d) => !d.length} empty="No backups yet. One runs every night after 2 am.">
        {(rows) => (
          <Table rows={rows} rowKey={(r) => r.id} columns={[
            { key: "a", header: "Started", render: (r) => new Date(r.startedAt).toLocaleString() },
            { key: "s", header: "Status", render: (r) => <Badge tone={r.status === "OK" ? "green" : r.status === "FAILED" ? "red" : "slate"}>{r.status}</Badge> },
            { key: "v", header: "Verified", render: (r) => (r.verified ? "yes" : "no") },
            { key: "z", header: "Size", align: "right", render: (r) => (r.sizeBytes ? `${(r.sizeBytes / 1_048_576).toFixed(1)} MB` : "—") },
            { key: "r", header: "", render: (r) => (r.status === "OK" ? <Button size="sm" variant="danger" onClick={() => setRestore(r)}>Restore</Button> : r.error) },
          ]} />
        )}
      </QueryState>
      <Dialog open={Boolean(restore)} onOpenChange={() => setRestore(null)} title="Restore this backup?" description="All data after this backup will be lost. Type RESTORE and enter your PIN to continue.">
        <div className="space-y-2">
          <Input aria-label="Type RESTORE" value={confirm} onChange={(e) => setConfirm(e.target.value)} placeholder="RESTORE" />
          <Input aria-label="Your PIN" type="password" inputMode="numeric" value={pin} onChange={(e) => setPin(e.target.value)} placeholder="Your PIN" />
          <Button variant="danger" disabled={confirm !== "RESTORE" || !pin} onClick={() => void run(() => api.post(`/backups/${restore!.id}:restore`, { confirm }, { approvalPin: pin }), "Restore started — the app will restart").then(() => setRestore(null))}>
            Restore
          </Button>
        </div>
      </Dialog>
    </Card>
  );
}

function AuditTab() {
  const [entity, setEntity] = useState("");
  const [cursor, setCursor] = useState<string | null>(null);
  const q = useQuery({ queryKey: ["audit", entity, cursor], queryFn: () => api.get<Page<Audit>>("/audit-log", { entity, limit: 50, cursor }) });
  return (
    <Card>
      <Input className="mb-3 max-w-xs" aria-label="Filter by entity" placeholder="Entity, e.g. invoice" value={entity} onChange={(e) => { setEntity(e.target.value); setCursor(null); }} />
      <QueryState query={q} isEmpty={(d) => !d.items.length} empty="No entries.">
        {(d) => (
          <>
            <Table rows={d.items} rowKey={(r) => r.id} columns={[
              { key: "t", header: "When", render: (r) => new Date(r.at).toLocaleString() },
              { key: "u", header: "Who", render: (r) => r.username ?? "system" },
              { key: "a", header: "Action", render: (r) => r.action },
              { key: "e", header: "What", render: (r) => `${r.entity} ${r.entityId?.slice(0, 8) ?? ""}` },
              { key: "d", header: "Change", render: (r) => <code className="text-xs">{JSON.stringify(r.after ?? {}).slice(0, 80)}</code> },
            ]} />
            {d.nextCursor ? <Button variant="secondary" className="mt-3" onClick={() => setCursor(d.nextCursor ?? null)}>Older</Button> : null}
          </>
        )}
      </QueryState>
    </Card>
  );
}
