import { useEffect, useState } from "react";
import { request } from "@/api-client/client";

/** Product photos need the sign-in token, so they are fetched rather than linked. */
export function AuthImage({ src, alt, className }: { src: string | null | undefined; alt: string; className?: string }) {
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    if (!src) return;
    let revoked = false;
    let objectUrl: string | null = null;
    request<Response>(src.replace(/^\/api\/v1/, ""), { raw: true })
      .then((r) => r.blob())
      .then((b) => {
        if (revoked) return;
        objectUrl = URL.createObjectURL(b);
        setUrl(objectUrl);
      })
      .catch(() => setUrl(null));
    return () => {
      revoked = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [src]);
  if (!url) return <div className={`bg-slate-100 ${className ?? ""}`} aria-label={alt} role="img" />;
  return <img src={url} alt={alt} className={className} />;
}
