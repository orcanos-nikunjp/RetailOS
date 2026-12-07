import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { api } from "@/api-client/client";
import { I18nProvider } from "@/i18n/i18n";
import { useAuth } from "./auth";

export interface Profile {
  id: string;
  businessType: string;
  name: string;
  terminology: Record<string, string>;
  units: string[];
  featureFlags: Record<string, boolean>;
  sizeCharts: Record<string, string[]>;
  version: number;
}

export function useProfile() {
  const { me } = useAuth();
  return useQuery({ queryKey: ["profile"], queryFn: () => api.get<Profile>("/settings/business-profile"), enabled: Boolean(me), staleTime: 300_000 });
}

/** Feeds the business profile's terminology into the translation layer. */
export function ProfileI18n({ children }: { children: ReactNode }) {
  const profile = useProfile();
  return <I18nProvider terminology={profile.data?.terminology}>{children}</I18nProvider>;
}
