import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "@/app/auth";
import { Button } from "@/components/ui/Button";
import { Field, Input } from "@/components/ui/Field";

const LAST_USER = "retailos.lastUser";

/** Password sign-in, or quick PIN sign-in at the counter (USR-01, USR-02). */
export function LoginPage() {
  const { loginPassword, loginPin, provider } = useAuth();
  // With Neon Auth, password sign-in uses the email; the PIN switch still uses the username.
  const byEmail = provider === "neon_auth";
  const nav = useNavigate();
  const [mode, setMode] = useState<"password" | "pin">(localStorage.getItem(LAST_USER) ? "pin" : "password");
  const [username, setUsername] = useState(localStorage.getItem(LAST_USER) ?? "");
  const [email, setEmail] = useState("");
  const [secret, setSecret] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (value = secret) => {
    setError(null);
    const passwordByEmail = byEmail && mode === "password";
    const login = (passwordByEmail ? email : username).trim();
    if (!login) return setError(passwordByEmail ? "Enter your email" : "Enter your username");
    if (!value) return setError(mode === "pin" ? "Enter your PIN" : "Enter your password");
    setBusy(true);
    try {
      const me = await (mode === "pin" ? loginPin(login, value) : loginPassword(login, value));
      localStorage.setItem(LAST_USER, me.username);
      nav(me.permissions.includes("reports.view") ? "/" : "/pos", { replace: true });
    } catch (e) {
      setSecret("");
      setError(e instanceof Error ? e.message : "Sign-in failed");
    } finally {
      setBusy(false);
    }
  };

  const press = (d: string) => {
    const next = d === "⌫" ? secret.slice(0, -1) : (secret + d).slice(0, 6);
    setSecret(next);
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
        <h1 className="text-center text-2xl font-semibold text-brand-800">RetailOS</h1>
        <div className="flex rounded-lg bg-slate-100 p-1 text-sm" role="tablist">
          {(["pin", "password"] as const).map((m) => (
            <button
              key={m}
              type="button"
              role="tab"
              aria-selected={mode === m}
              className={`flex-1 rounded-md py-1.5 ${mode === m ? "bg-white shadow" : ""}`}
              onClick={() => {
                setMode(m);
                setSecret("");
              }}
            >
              {m === "pin" ? "PIN" : "Password"}
            </button>
          ))}
        </div>
        {byEmail && mode === "password" ? (
          <Field label="Email">{(p) => <Input {...p} type="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} />}</Field>
        ) : (
          <Field label="Username">{(p) => <Input {...p} autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} />}</Field>
        )}
        {mode === "password" ? (
          <Field label="Password">
            {(p) => <Input {...p} type="password" autoComplete="current-password" value={secret} onChange={(e) => setSecret(e.target.value)} />}
          </Field>
        ) : (
          <div>
            <div className="mb-2 text-center text-2xl tracking-[0.5em]" aria-label="PIN entered" aria-live="polite">
              {"•".repeat(secret.length) || <span className="text-sm tracking-normal text-slate-400">Enter PIN</span>}
            </div>
            <input type="password" aria-label="PIN" className="sr-only" inputMode="numeric" value={secret} onChange={(e) => setSecret(e.target.value.replace(/\D/g, "").slice(0, 6))} />
            <div className="grid grid-cols-3 gap-2">
              {["1", "2", "3", "4", "5", "6", "7", "8", "9", "⌫", "0", "OK"].map((d) => (
                <button
                  key={d}
                  type={d === "OK" ? "submit" : "button"}
                  className="rounded-lg border py-3 text-xl hover:bg-slate-50"
                  onClick={d === "OK" ? undefined : () => press(d)}
                >
                  {d}
                </button>
              ))}
            </div>
          </div>
        )}
        {error ? (
          <p role="alert" className="text-sm text-red-600">
            {error}
          </p>
        ) : null}
        {mode === "password" ? (
          <Button type="submit" className="w-full" loading={busy}>
            Sign in
          </Button>
        ) : null}
      </form>
    </div>
  );
}
