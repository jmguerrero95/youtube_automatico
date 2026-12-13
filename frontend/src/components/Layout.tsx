import { useEffect, useState, type ReactNode } from "react";
import {
  Clapperboard,
  LayoutDashboard,
  Library,
  Menu,
  Settings,
  Wifi,
  WifiOff,
  X,
} from "lucide-react";
import { NavLink, Outlet } from "react-router-dom";

import { NeuronQuotaBadge } from "@/components/NeuronQuotaBadge";
import { cx } from "@/components/ui";
import { useStudio } from "@/state/StudioContext";

const links = [
  { to: "/", label: "Panel", icon: LayoutDashboard, end: true },
  { to: "/assets", label: "Activos", icon: Library, end: false },
  { to: "/settings", label: "Configuración", icon: Settings, end: false },
];

export function Layout(): JSX.Element {
  const { usage, connection } = useStudio();
  const [mobileOpen, setMobileOpen] = useState(false);

  useEffect(() => {
    setMobileOpen(false);
  }, []);

  const nav = (
    <nav className="flex flex-1 flex-col gap-1 px-3">
      {links.map((link) => {
        const Icon = link.icon;
        return (
          <NavLink
            key={link.to}
            to={link.to}
            end={link.end}
            onClick={() => setMobileOpen(false)}
            className={({ isActive }) =>
              cx(
                "flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium transition-colors",
                isActive
                  ? "bg-parchment-100 text-ink-900 ring-1 ring-parchment-300"
                  : "text-parchment-100/75 hover:bg-white/5 hover:text-white",
              )
            }
          >
            <Icon className="h-4 w-4" aria-hidden />
            {link.label}
          </NavLink>
        );
      })}
    </nav>
  );

  return (
    <div className="min-h-screen bg-parchment-50 text-ink-800">
      <div className="mx-auto flex min-h-screen max-w-[1600px]">
        <aside className="fixed inset-y-0 left-0 z-30 hidden w-64 flex-col bg-ink-900 py-5 lg:flex">
          <Brand />
          <div className="mx-3 mb-5 mt-4 rounded-xl border border-white/10 bg-white/5 p-3">
            <p className="text-[10px] uppercase tracking-widest text-parchment-300/70">
              Estudio local
            </p>
            <p className="mt-1 font-display text-sm text-parchment-50">
              Whiteboard · Pergamino · Voz
            </p>
          </div>
          {nav}
          <Footer />
        </aside>

        {mobileOpen ? (
          <div className="fixed inset-0 z-40 lg:hidden">
            <div
              className="absolute inset-0 bg-ink-900/60 backdrop-blur-sm"
              onClick={() => setMobileOpen(false)}
            />
            <aside className="relative flex h-full w-72 flex-col bg-ink-900 py-5">
              <div className="flex items-center justify-between px-4">
                <Brand />
                <button
                  type="button"
                  aria-label="Cerrar menú"
                  className="rounded-lg p-2 text-parchment-100 hover:bg-white/10"
                  onClick={() => setMobileOpen(false)}
                >
                  <X className="h-5 w-5" />
                </button>
              </div>
              <div className="mt-6">{nav}</div>
              <Footer />
            </aside>
          </div>
        ) : null}

        <div className="flex min-w-0 flex-1 flex-col lg:pl-64">
          <header className="sticky top-0 z-20 border-b border-parchment-200 bg-parchment-50/90 backdrop-blur">
            <div className="flex items-center justify-between gap-3 px-4 py-3 sm:px-6 lg:px-8">
              <div className="flex items-center gap-3">
                <button
                  type="button"
                  className="rounded-lg p-2 text-ink-600 hover:bg-ink-100 lg:hidden"
                  aria-label="Abrir menú"
                  onClick={() => setMobileOpen(true)}
                >
                  <Menu className="h-5 w-5" />
                </button>
                <div className="hidden items-center gap-2 text-xs text-ink-500 sm:flex">
                  <span
                    className={cx(
                      "inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 ring-1 ring-inset",
                      connection === "connected"
                        ? "bg-emerald-50 text-emerald-700 ring-emerald-200"
                        : connection === "connecting"
                          ? "bg-amber-50 text-amber-700 ring-amber-200"
                          : "bg-red-50 text-red-700 ring-red-200",
                    )}
                  >
                    {connection === "connected" ? (
                      <Wifi className="h-3.5 w-3.5" aria-hidden />
                    ) : (
                      <WifiOff className="h-3.5 w-3.5" aria-hidden />
                    )}
                    {connection === "connected"
                      ? "Tiempo real"
                      : connection === "connecting"
                        ? "Conectando…"
                        : "Sin conexión"}
                  </span>
                </div>
              </div>
              <div className="flex items-center gap-2">
                <NeuronQuotaBadge usage={usage} compact />
              </div>
            </div>
          </header>

          <main className="flex-1 px-4 py-6 sm:px-6 lg:px-8 lg:py-8">
            <Outlet />
          </main>
        </div>
      </div>
    </div>
  );
}

function Brand(): JSX.Element {
  return (
    <div className="flex items-center gap-3 px-4">
      <span className="grid h-10 w-10 place-items-center rounded-xl bg-gradient-to-br from-gold-300 to-gold-500 text-ink-900 shadow-glow">
        <Clapperboard className="h-5 w-5" aria-hidden />
      </span>
      <div className="leading-tight">
        <p className="font-display text-base font-semibold text-parchment-50">
          Católico
        </p>
        <p className="text-[11px] uppercase tracking-[0.18em] text-parchment-300/80">
          Video Studio
        </p>
      </div>
    </div>
  );
}

function Footer(): JSX.Element {
  return (
    <div className="mt-4 border-t border-white/10 px-4 pt-4 text-[11px] text-parchment-300/60">
      <p>v1.0.0 · 100% local</p>
      <p className="mt-1">FFmpeg · edge-tts · FLUX</p>
    </div>
  );
}

export function PageHeader({
  eyebrow,
  title,
  description,
  actions,
}: {
  eyebrow?: string;
  title: string;
  description?: string;
  actions?: ReactNode;
}): JSX.Element {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div>
        {eyebrow ? (
          <p className="text-xs font-semibold uppercase tracking-[0.18em] text-parchment-600">
            {eyebrow}
          </p>
        ) : null}
        <h1 className="mt-1 font-display text-3xl font-semibold tracking-tight text-ink-900 sm:text-4xl">
          {title}
        </h1>
        {description ? (
          <p className="mt-2 max-w-3xl text-sm leading-relaxed text-ink-500">
            {description}
          </p>
        ) : null}
      </div>
      {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
    </div>
  );
}
