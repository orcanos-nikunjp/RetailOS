import { useState } from "react";
import { useAuth } from "@/app/auth";
import { api } from "@/api-client/client";
import { Button } from "@/components/ui/Button";
import { Field, Input, Select } from "@/components/ui/Field";

const TEMPLATES = [
  { value: "clothing", label: "Clothing & fashion" },
  { value: "grocery", label: "Grocery / kirana" },
  { value: "watches", label: "Watches & accessories" },
  { value: "icecream", label: "Ice-cream & desserts" },
];

/** First-run setup (SET-01): shop details, business type and the owner account. */
export function SetupWizard({ onDone }: { onDone: () => void }) {
  // With Neon Auth the owner signs in with an email; the username stays for the PIN switch.
  const emailRequired = useAuth().provider === "neon_auth";
  const [f, setF] = useState({
    name: "",
    address: "",
    gstin: "",
    stateCode: "24",
    phone: "",
    template: "clothing",
    adminUsername: "admin",
    adminFullName: "",
    adminEmail: "",
    adminPassword: "",
    adminPin: "",
  });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.value });

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    const errs: Record<string, string> = {};
    if (!f.name.trim()) errs.name = "Enter the shop name";
    if (!f.adminFullName.trim()) errs.adminFullName = "Enter the owner's name";
    if (emailRequired && !/^\S+@\S+\.\S+$/.test(f.adminEmail.trim())) errs.adminEmail = "Enter your email: you sign in with it";
    if (f.adminPassword.length < 8) errs.adminPassword = "Use at least 8 characters";
    if (!/^\d{4,6}$/.test(f.adminPin)) errs.adminPin = "PIN must be 4 to 6 digits";
    if (f.gstin && !/^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$/.test(f.gstin.toUpperCase())) errs.gstin = "GSTIN looks wrong — 15 characters like 24ABCDE1234F1Z5";
    setErrors(errs);
    if (Object.keys(errs).length) return;
    setBusy(true);
    try {
      await api.post("/setup", {
        store: { name: f.name, address: f.address, gstin: f.gstin.toUpperCase() || null, stateCode: f.stateCode, phone: f.phone },
        adminUsername: f.adminUsername,
        adminFullName: f.adminFullName,
        adminEmail: f.adminEmail.trim() || null,
        adminPassword: f.adminPassword,
        adminPin: f.adminPin,
        template: f.template,
      });
      onDone();
    } catch (err) {
      setErrors({ form: err instanceof Error ? err.message : "Setup failed" });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex min-h-screen items-center justify-center bg-brand-50 p-4">
      <form onSubmit={submit} className="w-full max-w-xl space-y-4 rounded-2xl bg-white p-6 shadow">
        <h1 className="text-2xl font-semibold">Set up your shop</h1>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Shop name" error={errors.name}>{(p) => <Input {...p} value={f.name} onChange={set("name")} />}</Field>
          <Field label="Business type">
            {(p) => (
              <Select {...p} value={f.template} onChange={set("template")}>
                {TEMPLATES.map((t) => (
                  <option key={t.value} value={t.value}>
                    {t.label}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <Field label="Address">{(p) => <Input {...p} value={f.address} onChange={set("address")} />}</Field>
          <Field label="Phone">{(p) => <Input {...p} value={f.phone} onChange={set("phone")} />}</Field>
          <Field label="GSTIN (optional)" error={errors.gstin}>{(p) => <Input {...p} value={f.gstin} onChange={set("gstin")} />}</Field>
          <Field label="State code" hint="Two digits, e.g. 24 for Gujarat">{(p) => <Input {...p} value={f.stateCode} onChange={set("stateCode")} />}</Field>
        </div>
        <h2 className="pt-2 font-semibold">Owner account</h2>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Your name" error={errors.adminFullName}>{(p) => <Input {...p} value={f.adminFullName} onChange={set("adminFullName")} />}</Field>
          <Field label="Username">{(p) => <Input {...p} value={f.adminUsername} onChange={set("adminUsername")} />}</Field>
          <Field label={emailRequired ? "Email (you sign in with this)" : "Email (optional)"} error={errors.adminEmail}>
            {(p) => <Input {...p} type="email" value={f.adminEmail} onChange={set("adminEmail")} />}
          </Field>
          <Field label="Password" error={errors.adminPassword}>{(p) => <Input {...p} type="password" value={f.adminPassword} onChange={set("adminPassword")} />}</Field>
          <Field label="Approval PIN" error={errors.adminPin} hint="Used to approve discounts and returns">
            {(p) => <Input {...p} type="password" inputMode="numeric" value={f.adminPin} onChange={set("adminPin")} />}
          </Field>
        </div>
        {errors.form ? <p role="alert" className="text-red-600">{errors.form}</p> : null}
        <Button type="submit" loading={busy} className="w-full">
          Create shop
        </Button>
      </form>
    </div>
  );
}
