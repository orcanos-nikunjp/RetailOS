import { createContext, useContext, useMemo, type ReactNode } from "react";
import en from "./en.json";

type Dict = Record<string, string>;
const I18nContext = createContext<(key: string) => string>((k) => (en as Dict)[k] ?? k);

/**
 * Words come from the business profile's terminology, so a grocery shop sees "Pack size" where a clothing shop
 * sees "Size". Profile terms override "term.*" keys.
 */
export function I18nProvider({ terminology, children }: { terminology?: Record<string, string>; children: ReactNode }) {
  const t = useMemo(() => {
    const dict: Dict = { ...(en as Dict) };
    for (const [k, v] of Object.entries(terminology ?? {})) dict[`term.${k}`] = v;
    return (key: string) => dict[key] ?? key;
  }, [terminology]);
  return <I18nContext.Provider value={t}>{children}</I18nContext.Provider>;
}

export function useT(): (key: string) => string {
  return useContext(I18nContext);
}
