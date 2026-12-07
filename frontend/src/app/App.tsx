import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { lazy, Suspense, type ReactNode } from "react";
import { BrowserRouter, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { api, ApiError } from "@/api-client/client";
import { PinApprovalProvider } from "@/components/PinApproval";
import { Loading } from "@/components/ui/States";
import { ChangePasswordPage } from "@/features/auth/ChangePasswordPage";
import { LoginPage } from "@/features/auth/LoginPage";
import { SetupWizard } from "@/features/auth/SetupWizard";
import { PublicFeedbackPage } from "@/features/public/PublicFeedbackPage";
import { RegisterPage } from "@/features/public/RegisterPage";
import { AuthProvider, useAuth } from "./auth";
import { Layout } from "./Layout";
import { ProfileI18n } from "./profile";

// Billing loads first; the rest is split so the counter screen starts fast on a low-end tablet.
import { PosPage } from "@/features/pos/PosPage";
const DashboardPage = lazy(() => import("@/features/dashboard/DashboardPage").then((m) => ({ default: m.DashboardPage })));
const ReturnsPage = lazy(() => import("@/features/returns/ReturnsPage").then((m) => ({ default: m.ReturnsPage })));
const ProductsPage = lazy(() => import("@/features/products/ProductsPage").then((m) => ({ default: m.ProductsPage })));
const ProductEditor = lazy(() => import("@/features/products/ProductEditor").then((m) => ({ default: m.ProductEditor })));
const IntakePage = lazy(() => import("@/features/inventory/IntakePage").then((m) => ({ default: m.IntakePage })));
const StockPage = lazy(() => import("@/features/inventory/StockPage").then((m) => ({ default: m.StockPage })));
const CountListPage = lazy(() => import("@/features/counting/CountPage").then((m) => ({ default: m.CountListPage })));
const CountSessionPage = lazy(() => import("@/features/counting/CountPage").then((m) => ({ default: m.CountSessionPage })));
const CustomersPage = lazy(() => import("@/features/customers/CustomersPage").then((m) => ({ default: m.CustomersPage })));
const CustomerDetailPage = lazy(() => import("@/features/customers/CustomersPage").then((m) => ({ default: m.CustomerDetailPage })));
const OffersPage = lazy(() => import("@/features/offers/OffersPage").then((m) => ({ default: m.OffersPage })));
const CampaignsPage = lazy(() => import("@/features/promotions/CampaignsPage").then((m) => ({ default: m.CampaignsPage })));
const FeedbackPage = lazy(() => import("@/features/feedback/FeedbackPage").then((m) => ({ default: m.FeedbackPage })));
const ReportsPage = lazy(() => import("@/features/reports/ReportsPage").then((m) => ({ default: m.ReportsPage })));
const SettingsPage = lazy(() => import("@/features/settings/SettingsPage").then((m) => ({ default: m.SettingsPage })));

export function makeQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 15_000,
        refetchOnWindowFocus: false,
        // Don't hammer the server on errors the user has to fix (403, 404, 422); retry network blips once.
        retry: (count, err) => count < 1 && (!(err instanceof ApiError) || err.status === 0 || err.status >= 500),
      },
    },
  });
}

function Guard({ perm, children }: { perm?: string; children: ReactNode }) {
  const { me, ready, can, provider } = useAuth();
  const location = useLocation();
  if (!ready) return <Loading />;
  if (!me) return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  // Neon Auth: an owner-set first password must be replaced before anything else (USR-04).
  if (provider === "neon_auth" && me.mustChangePassword) return <ChangePasswordPage />;
  if (perm && !can(perm)) return <p className="p-6">You don't have access to this page. Ask the shop owner to change your role.</p>;
  return <>{children}</>;
}

function Home() {
  const { can } = useAuth();
  return can("reports.view") ? <DashboardPage /> : <Navigate to="/pos" replace />;
}

function Shell() {
  const setup = useQuery({ queryKey: ["setup"], queryFn: () => api.get<{ setUp: boolean }>("/setup"), staleTime: Infinity });
  if (setup.isPending) return <Loading />;
  if (setup.data && !setup.data.setUp) return <SetupWizard onDone={() => void setup.refetch()} />;
  return (
    <Suspense fallback={<Loading />}>
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/f/:token" element={<PublicFeedbackPage />} />
        <Route path="/register" element={<RegisterPage />} />
        <Route element={<Guard><Layout /></Guard>}>
          <Route index element={<Home />} />
          <Route path="pos" element={<Guard perm="pos.bill"><PosPage /></Guard>} />
          <Route path="returns" element={<Guard perm="pos.bill"><ReturnsPage /></Guard>} />
          <Route path="products" element={<Guard perm="catalogue.edit"><ProductsPage /></Guard>} />
          <Route path="products/:id" element={<Guard perm="catalogue.edit"><ProductEditor /></Guard>} />
          <Route path="intake" element={<Guard perm="inventory.receive"><IntakePage /></Guard>} />
          <Route path="stock" element={<StockPage />} />
          <Route path="count" element={<Guard perm="count.run"><CountListPage /></Guard>} />
          <Route path="count/:id" element={<Guard perm="count.run"><CountSessionPage /></Guard>} />
          <Route path="customers" element={<Guard perm="pos.bill"><CustomersPage /></Guard>} />
          <Route path="customers/:id" element={<Guard perm="pos.bill"><CustomerDetailPage /></Guard>} />
          <Route path="offers" element={<Guard perm="offers.manage"><OffersPage /></Guard>} />
          <Route path="campaigns" element={<Guard perm="promotions.manage"><CampaignsPage /></Guard>} />
          <Route path="feedback" element={<Guard perm="feedback.view"><FeedbackPage /></Guard>} />
          <Route path="reports" element={<Guard perm="reports.view"><ReportsPage /></Guard>} />
          <Route path="settings" element={<SettingsPage />} />
          <Route path="*" element={<p className="p-6">Page not found.</p>} />
        </Route>
      </Routes>
    </Suspense>
  );
}

export function App({ client = makeQueryClient() }: { client?: QueryClient }) {
  return (
    <QueryClientProvider client={client}>
      <BrowserRouter>
        <AuthProvider>
          <ProfileI18n>
            <PinApprovalProvider>
              <Shell />
            </PinApprovalProvider>
          </ProfileI18n>
        </AuthProvider>
      </BrowserRouter>
    </QueryClientProvider>
  );
}
