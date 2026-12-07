import { useState } from "react";
import { api } from "@/api-client/client";
import { Button } from "@/components/ui/Button";
import { Field, Input, Select } from "@/components/ui/Field";

/** Customer self-registration from the in-store QR code, verified by an OTP on WhatsApp (CUS-02). */
export function RegisterPage() {
  const [step, setStep] = useState<"mobile" | "details" | "done">("mobile");
  const [f, setF] = useState({ mobile: "", otp: "", name: "", email: "", birthday: "", anniversary: "", gender: "", consentInvoiceWhatsapp: true, consentPromotions: false });
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.type === "checkbox" ? (e.target as HTMLInputElement).checked : e.target.value });

  const run = async (fn: () => Promise<void>) => {
    setErr(null);
    setBusy(true);
    try {
      await fn();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Something went wrong");
    } finally {
      setBusy(false);
    }
  };
  if (step === "done") return <main className="mx-auto max-w-md p-6 text-center"><h1 className="text-2xl font-semibold">Welcome, {f.name}!</h1><p className="mt-2">You're registered. Show your mobile number at the counter.</p></main>;
  return (
    <main className="mx-auto max-w-md space-y-4 p-6">
      <h1 className="text-2xl font-semibold">Join our customer list</h1>
      {step === "mobile" ? (
        <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); if (!/^[6-9]\d{9}$/.test(f.mobile)) return setErr("Enter your 10-digit mobile number"); void run(async () => { await api.post("/public/customer-registration/otp", { mobile: f.mobile }); setStep("details"); }); }}>
          <Field label="Mobile number">{(p) => <Input {...p} inputMode="numeric" autoComplete="tel" value={f.mobile} onChange={(e) => setF({ ...f, mobile: e.target.value.replace(/\D/g, "").slice(0, 10) })} />}</Field>
          {err ? <p role="alert" className="text-red-600">{err}</p> : null}
          <Button type="submit" className="w-full" loading={busy}>Send code on WhatsApp</Button>
        </form>
      ) : (
        <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); if (!f.name.trim()) return setErr("Enter your name"); void run(async () => { await api.post("/public/customer-registration", { ...f, email: f.email || null, birthday: f.birthday || null, anniversary: f.anniversary || null, gender: f.gender || null }); setStep("done"); }); }}>
          <Field label="Code from WhatsApp">{(p) => <Input {...p} inputMode="numeric" autoComplete="one-time-code" value={f.otp} onChange={set("otp")} />}</Field>
          <Field label="Name">{(p) => <Input {...p} value={f.name} onChange={set("name")} />}</Field>
          <Field label="Email (optional)">{(p) => <Input {...p} type="email" value={f.email} onChange={set("email")} />}</Field>
          <Field label="Birthday (optional)">{(p) => <Input {...p} type="date" value={f.birthday} onChange={set("birthday")} />}</Field>
          <Field label="Anniversary (optional)">{(p) => <Input {...p} type="date" value={f.anniversary} onChange={set("anniversary")} />}</Field>
          <Field label="Gender (optional)">{(p) => <Select {...p} value={f.gender} onChange={set("gender")}><option value="">Prefer not to say</option><option value="female">Female</option><option value="male">Male</option><option value="other">Other</option></Select>}</Field>
          <label className="flex items-start gap-2 text-sm"><input type="checkbox" className="mt-1" checked={f.consentInvoiceWhatsapp} onChange={set("consentInvoiceWhatsapp")} /> Send my bills on WhatsApp</label>
          <label className="flex items-start gap-2 text-sm"><input type="checkbox" className="mt-1" checked={f.consentPromotions} onChange={set("consentPromotions")} /> Send me offers on WhatsApp (reply STOP any time)</label>
          {err ? <p role="alert" className="text-red-600">{err}</p> : null}
          <Button type="submit" className="w-full" loading={busy}>Register</Button>
        </form>
      )}
    </main>
  );
}
