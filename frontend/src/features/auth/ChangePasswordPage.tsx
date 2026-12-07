import { useState } from "react";
import { useAuth } from "@/app/auth";
import { Button } from "@/components/ui/Button";
import { Field, Input } from "@/components/ui/Field";

/** Forced password change after the first sign-in with a password the owner set (USR-04). */
export function ChangePasswordPage() {
  const { changePassword, logout, me } = useAuth();
  const [f, setF] = useState({ current: "", next: "", repeat: "" });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async () => {
    setError(null);
    if (f.next.length < 8 || !/[A-Za-z]/.test(f.next) || !/\d/.test(f.next))
      return setError("Use at least 8 characters with a letter and a digit");
    if (f.next !== f.repeat) return setError("The new passwords don't match");
    if (f.next === f.current) return setError("Choose a password you haven't used here");
    setBusy(true);
    try {
      await changePassword(f.current, f.next);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Password was not changed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex min-h-screen items-center justify-center bg-brand-50 p-4">
      <form
        className="w-full max-w-sm space-y-4 rounded-2xl bg-white p-6 shadow"
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
      >
        <h1 className="text-xl font-semibold text-brand-800">Choose your own password</h1>
        <p className="text-sm text-slate-600">
          Hi {me?.fullName}. The shop owner set your first password; replace it with one only you know.
        </p>
        <Field label="Current password">
          {(p) => <Input {...p} type="password" autoComplete="current-password" value={f.current} onChange={(e) => setF({ ...f, current: e.target.value })} />}
        </Field>
        <Field label="New password">
          {(p) => <Input {...p} type="password" autoComplete="new-password" value={f.next} onChange={(e) => setF({ ...f, next: e.target.value })} />}
        </Field>
        <Field label="Repeat new password">
          {(p) => <Input {...p} type="password" autoComplete="new-password" value={f.repeat} onChange={(e) => setF({ ...f, repeat: e.target.value })} />}
        </Field>
        {error ? (
          <p role="alert" className="text-sm text-red-600">
            {error}
          </p>
        ) : null}
        <Button type="submit" className="w-full" loading={busy}>
          Save password
        </Button>
        <Button type="button" variant="ghost" className="w-full" onClick={() => void logout()}>
          Sign out
        </Button>
      </form>
    </div>
  );
}
