import { PropsWithChildren, useEffect, useState } from "react";
import { LayoutDashboard, Luggage, Wallet, Settings, Plus } from "lucide-react";
import { apiGet } from "../api/client";
import { useTripStore } from "../store/useTripStore";

interface Health {
  ok: boolean;
  bunq_mode: "mock" | "real";
  agent_provider: string;
  environment: string;
}

export default function Layout({ children }: PropsWithChildren) {
  const [health, setHealth] = useState<Health | null>(null);
  const currentTripId = useTripStore((s) => s.currentTripId);
  const requestNewTrip = useTripStore((s) => s.requestNewTrip);

  useEffect(() => {
    apiGet<Health>("/api/health")
      .then(setHealth)
      .catch(() => setHealth(null));
  }, []);

  const goHome = () => {
    window.location.hash = "";
  };

  const hash = window.location.hash;
  const isHome = !currentTripId;

  const navItems = [
    { label: "Dashboard", icon: <LayoutDashboard className="h-4 w-4" aria-hidden />, onClick: goHome, active: isHome },
    { label: "My Trips", icon: <Luggage className="h-4 w-4" aria-hidden />, onClick: goHome, active: false },
    {
      label: "Finances",
      icon: <Wallet className="h-4 w-4" aria-hidden />,
      onClick: currentTripId ? () => {} : goHome,
      active: !!currentTripId,
    },
    { label: "Settings", icon: <Settings className="h-4 w-4" aria-hidden />, onClick: () => {}, active: false },
  ];

  return (
    <div className="flex h-screen bg-bunq-warm overflow-hidden">
      {/* Sidebar */}
      <aside className="w-44 flex-shrink-0 flex flex-col bg-bunq-soft border-r border-white/[0.06]">
        {/* Logo */}
        <div className="px-4 pt-5 pb-4">
          <button onClick={goHome} className="block">
            <div className="flex items-center gap-2">
              <span className="w-7 h-7 rounded-lg bg-bunq-accent flex items-center justify-center text-white text-xs font-bold">
                C
              </span>
              <div>
                <div className="text-xs font-bold tracking-wider text-white">COMPASS</div>
                <div className="text-[10px] text-white/40 leading-none">PREMIUM TRAVEL</div>
              </div>
            </div>
          </button>
          {health && (
            <div className="mt-2 text-[9px] text-white/30">
              {health.bunq_mode === "real" ? "sandbox" : "mock"} · {health.agent_provider}
            </div>
          )}
        </div>

        {/* Nav */}
        <nav className="flex-1 px-2 space-y-0.5">
          {navItems.map(({ label, icon, onClick, active }) => (
            <button
              key={label}
              onClick={onClick}
              className={`w-full flex items-center gap-2.5 px-3 py-2 rounded-lg text-sm transition-colors text-left ${
                active
                  ? "bg-bunq-accent/15 text-bunq-accent font-medium"
                  : "text-white/50 hover:text-white/80 hover:bg-white/[0.04]"
              }`}
            >
              <span className={active ? "text-bunq-accent" : "text-white/40"}>{icon}</span>
              {label}
            </button>
          ))}
        </nav>

        {/* New Trip CTA */}
        <div className="px-3 pb-3">
          <button
            onClick={requestNewTrip}
            className="w-full flex items-center justify-center gap-2 rounded-xl bg-bunq-accent text-zinc-900 px-3 py-2.5 text-sm font-semibold transition hover:brightness-90 active:scale-[0.98]"
          >
            <Plus className="h-4 w-4" aria-hidden />
            New Trip
          </button>
        </div>

        {/* Rainbow bar */}
        <div className="rainbow-bar" />
      </aside>

      {/* Main content */}
      <main className="flex-1 overflow-auto">
        {children}
      </main>
    </div>
  );
}
