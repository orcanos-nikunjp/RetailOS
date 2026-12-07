import { useState } from "react";
import { useParams } from "react-router-dom";
import { api } from "@/api-client/client";
import { Button } from "@/components/ui/Button";
import { ASPECTS } from "@/features/feedback/aspects";

/** The page a customer opens from the QR code on the receipt (FDB-01). No sign-in. */
export function PublicFeedbackPage() {
  const { token = "" } = useParams();
  const [ratings, setRatings] = useState<Record<string, number>>({});
  const [comment, setComment] = useState("");
  const [state, setState] = useState<"form" | "sending" | "done">("form");
  const [err, setErr] = useState<string | null>(null);
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!Object.keys(ratings).length) return setErr("Tap the stars to rate at least one thing");
    setState("sending");
    setErr(null);
    try {
      await api.post(`/public/feedback/${encodeURIComponent(token)}`, { ratings, comment: comment.trim() || null });
      setState("done");
    } catch (e2) {
      setErr(e2 instanceof Error ? e2.message : "Could not send");
      setState("form");
    }
  };
  if (state === "done") return <main className="mx-auto max-w-md p-6 text-center"><h1 className="text-2xl font-semibold">Thank you!</h1><p className="mt-2">Your feedback helps us serve you better.</p></main>;
  return (
    <main className="mx-auto max-w-md p-6">
      <h1 className="mb-4 text-2xl font-semibold">How was your visit?</h1>
      <form onSubmit={submit} className="space-y-4">
        {ASPECTS.map(([k, label]) => (
          <fieldset key={k}>
            <legend className="font-medium">{label}</legend>
            <div className="flex gap-1">
              {[1, 2, 3, 4, 5].map((n) => (
                <button key={n} type="button" aria-label={`${label} ${n} stars`} aria-pressed={ratings[k] === n} onClick={() => setRatings({ ...ratings, [k]: n })} className={`text-3xl ${n <= (ratings[k] ?? 0) ? "text-amber-500" : "text-slate-300"}`}>★</button>
              ))}
            </div>
          </fieldset>
        ))}
        <label className="block">Anything else? <textarea className="mt-1 w-full rounded-lg border p-2" rows={3} maxLength={1000} value={comment} onChange={(e) => setComment(e.target.value)} /></label>
        {err ? <p role="alert" className="text-red-600">{err}</p> : null}
        <Button type="submit" size="lg" className="w-full" loading={state === "sending"}>Send feedback</Button>
      </form>
    </main>
  );
}
