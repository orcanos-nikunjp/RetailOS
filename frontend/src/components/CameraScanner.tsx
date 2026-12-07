import { BrowserMultiFormatReader, type IScannerControls } from "@zxing/browser";
import { useEffect, useRef, useState } from "react";
import { Button } from "./ui/Button";

/**
 * Phone camera barcode scanner (INV-02, CNT-02). It keeps scanning until closed, and ignores the same code
 * read twice within 1.5 s so one label is not counted twice.
 */
export function CameraScanner({ onScan, onClose }: { onScan: (code: string) => void; onClose: () => void }) {
  const video = useRef<HTMLVideoElement>(null);
  const [error, setError] = useState<string | null>(null);
  const last = useRef<{ code: string; at: number }>({ code: "", at: 0 });
  const handler = useRef(onScan);
  useEffect(() => {
    handler.current = onScan;
  });

  useEffect(() => {
    let controls: IScannerControls | undefined;
    let cancelled = false;
    const reader = new BrowserMultiFormatReader();
    if (!video.current) return;
    reader
      .decodeFromVideoDevice(undefined, video.current, (result) => {
        if (!result) return;
        const code = result.getText();
        const now = Date.now();
        if (code === last.current.code && now - last.current.at < 1500) return;
        last.current = { code, at: now };
        handler.current(code);
      })
      .then((c) => {
        if (cancelled) c.stop();
        else controls = c;
      })
      .catch(() => setError("The camera could not start. Allow camera access in the browser, or type the code instead."));
    return () => {
      cancelled = true;
      controls?.stop();
    };
  }, []);

  return (
    <div className="space-y-2">
      {error ? (
        <p role="alert" className="text-sm text-red-600">
          {error}
        </p>
      ) : (
        <video ref={video} className="aspect-video w-full rounded-lg bg-black object-cover" muted playsInline />
      )}
      <Button variant="secondary" onClick={onClose}>
        Close camera
      </Button>
    </div>
  );
}
