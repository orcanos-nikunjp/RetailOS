import { useEffect, useRef, useState, type ReactNode } from "react";
import { setApprovalHandler } from "@/api-client/client";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { Input } from "./ui/Field";

/**
 * When the server answers APPROVAL_REQUIRED (discount above the limit, cancelling a bill, approving a count),
 * the API client asks this dialog for an admin PIN and retries the same request with X-Approval-Pin.
 */
export function PinApprovalProvider({ children }: { children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const [pin, setPin] = useState("");
  const [retry, setRetry] = useState(false);
  const resolver = useRef<((pin: string | null) => void) | null>(null);

  useEffect(() => {
    setApprovalHandler(
      (isRetry) =>
        new Promise<string | null>((resolve) => {
          resolver.current = resolve;
          setPin("");
          setRetry(isRetry);
          setOpen(true);
        }),
    );
    return () => setApprovalHandler(null);
  }, []);

  const finish = (value: string | null) => {
    setOpen(false);
    resolver.current?.(value);
    resolver.current = null;
  };

  return (
    <>
      {children}
      <Dialog
        open={open}
        onOpenChange={(o) => (!o ? finish(null) : undefined)}
        title="Admin approval needed"
        description={retry ? "That PIN is not valid. Ask the admin to enter their PIN." : "Ask the admin to enter their PIN to allow this."}
      >
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (pin.length >= 4) finish(pin);
          }}
          className="space-y-3"
        >
          <label htmlFor="approval-pin" className="block text-sm font-medium">
            Admin PIN
          </label>
          <Input
            id="approval-pin"
            type="password"
            inputMode="numeric"
            autoComplete="off"
            autoFocus
            maxLength={6}
            value={pin}
            onChange={(e) => setPin(e.target.value.replace(/\D/g, ""))}
          />
          <div className="flex justify-end gap-2">
            <Button variant="secondary" onClick={() => finish(null)}>
              Cancel
            </Button>
            <Button type="submit" disabled={pin.length < 4}>
              Approve
            </Button>
          </div>
        </form>
      </Dialog>
    </>
  );
}
