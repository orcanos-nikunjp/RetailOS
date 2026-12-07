import * as RD from "@radix-ui/react-dialog";
import type { ReactNode } from "react";

export function Dialog({
  open,
  onOpenChange,
  title,
  description,
  children,
  wide,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description?: string;
  children: ReactNode;
  wide?: boolean;
}) {
  return (
    <RD.Root open={open} onOpenChange={onOpenChange}>
      <RD.Portal>
        <RD.Overlay className="fixed inset-0 z-40 bg-slate-900/40" />
        <RD.Content
          className={`fixed left-1/2 top-1/2 z-50 max-h-[90vh] w-[95vw] -translate-x-1/2 -translate-y-1/2 overflow-y-auto rounded-xl bg-white p-5 shadow-xl ${wide ? "max-w-3xl" : "max-w-md"}`}
        >
          <RD.Title className="text-lg font-semibold">{title}</RD.Title>
          {description ? <RD.Description className="mt-1 text-sm text-slate-600">{description}</RD.Description> : <RD.Description className="sr-only">{title}</RD.Description>}
          <div className="mt-4">{children}</div>
        </RD.Content>
      </RD.Portal>
    </RD.Root>
  );
}

export function Confirm({
  open,
  onOpenChange,
  title,
  message,
  confirmLabel = "Confirm",
  danger,
  onConfirm,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  message: string;
  confirmLabel?: string;
  danger?: boolean;
  onConfirm: () => void;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange} title={title} description={message}>
      <div className="flex justify-end gap-2">
        <button className="rounded-lg border px-4 py-2" onClick={() => onOpenChange(false)}>
          Cancel
        </button>
        <button
          className={`rounded-lg px-4 py-2 text-white ${danger ? "bg-red-600" : "bg-brand-700"}`}
          onClick={() => {
            onConfirm();
            onOpenChange(false);
          }}
        >
          {confirmLabel}
        </button>
      </div>
    </Dialog>
  );
}
