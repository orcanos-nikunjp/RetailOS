import clsx from "clsx";
import { useState } from "react";
import { NavLink, Outlet } from "react-router-dom";
import { useT } from "@/i18n/i18n";
import { useAuth } from "./auth";

const NAV: Array<{ to: string; key: string; perm?: string }> = [
  { to: "/", key: "nav.dashboard", perm: "reports.view" },
  { to: "/pos", key: "nav.pos", perm: "pos.bill" },
  { to: "/returns", key: "nav.returns", perm: "pos.bill" },
  { to: "/products", key: "nav.products", perm: "catalogue.edit" },
  { to: "/intake", key: "nav.intake", perm: "inventory.receive" },
  { to: "/stock", key: "nav.stock" },
  { to: "/count", key: "nav.count", perm: "count.run" },
  { to: "/customers", key: "nav.customers", perm: "pos.bill" },
  { to: "/offers", key: "nav.offers", perm: "offers.manage" },
  { to: "/campaigns", key: "nav.campaigns", perm: "promotions.manage" },
  { to: "/feedback", key: "nav.feedback", perm: "feedback.view" },
  { to: "/reports", key: "nav.reports", perm: "reports.view" },
  { to: "/settings", key: "nav.settings", perm: "settings.manage" },
];

export function Layout() {
  const { me, can, logout } = useAuth();
  const t = useT();
  const [open, setOpen] = useState(false);
  const items = NAV.filter((n) => !n.perm || can(n.perm));
  return (
    <div className="min-h-screen lg:flex">
      <header className="flex items-center justify-between bg-brand-800 px-4 py-2 text-white lg:hidden">
        <span className="font-semibold">{t("app.name")}</span>
        <button aria-label="Menu" aria-expanded={open} onClick={() => setOpen((o) => !o)} className="rounded px-2 py-1">
          ☰
        </button>
      </header>
      <nav
        aria-label="Main"
        className={clsx("bg-brand-800 text-brand-50 lg:block lg:w-56 lg:shrink-0", open ? "block" : "hidden")}
      >
        <div className="hidden px-4 py-4 text-xl font-semibold text-white lg:block">{t("app.name")}</div>
        <ul className="space-y-0.5 px-2 pb-4">
          {items.map((n) => (
            <li key={n.to}>
              <NavLink
                to={n.to}
                end={n.to === "/"}
                onClick={() => setOpen(false)}
                className={({ isActive }) =>
                  clsx("block rounded-lg px-3 py-2 text-sm", isActive ? "bg-brand-700 text-white" : "hover:bg-brand-700/60")
                }
              >
                {t(n.key)}
              </NavLink>
            </li>
          ))}
        </ul>
        <div className="border-t border-brand-700 px-4 py-3 text-sm">
          <div className="font-medium text-white">{me?.fullName}</div>
          <div className="text-brand-100">{me?.roleName}</div>
          <button className="mt-2 underline" onClick={() => void logout()}>
            Sign out / switch user
          </button>
        </div>
      </nav>
      <main className="min-w-0 flex-1 p-4 lg:p-6">
        <Outlet />
      </main>
    </div>
  );
}
