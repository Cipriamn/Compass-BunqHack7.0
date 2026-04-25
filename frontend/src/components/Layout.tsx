import { PropsWithChildren, useEffect, useState } from "react";
import { apiGet } from "../api/client";
import { useTripStore } from "../store/useTripStore";

interface Health {
  ok: boolean;
  bunq_mode: "mock" | "real";
  agent_provider: string;
  environment: string;
}

const IconDashboard = () => (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor">
    <rect x="3" y="3" width="8" height="8" rx="1.5" />
    <rect x="13" y="3" width="8" height="8" rx="1.5" />
    <rect x="3" y="13" width="8" height="8" rx="1.5" />
    <rect x="13" y="13" width="8" height="8" rx="1.5" />
  </svg>
);

const IconTrips = () => (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor">
    <path d="M20 8h-3V6a3 3 0 0 0-3-3H10a3 3 0 0 0-3 3v2H4a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-9a2 2 0 0 0-2-2zm-11-2a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2H9V6z" />
  </svg>
);

const IconFinances = () => (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor">
    <path d="M21 4H3a1 1 0 0 0-1 1v14a1 1 0 0 0 1 1h18a1 1 0 0 0 1-1V5a1 1 0 0 0-1-1zm-1 8H4v-2h16v2zm0-4H4V6h16v2z" />
  </svg>
);

const IconSettings = () => (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor">
    <path d="M12 15a3 3 0 1 1 0-6 3 3 0 0 1 0 6zm7.94-2.06a7.07 7.07 0 0 0 .06-.94c0-.32-.03-.63-.07-.94l2.03-1.58a.49.49 0 0 0 .12-.61l-1.92-3.32a.49.49 0 0 0-.59-.22l-2.39.96a7.1 7.1 0 0 0-1.62-.94l-.36-2.54a.47.47 0 0 0-.48-.41h-3.84a.47.47 0 0 0-.47.41l-.36 2.54a7.47 7.47 0 0 0-1.62.94l-2.39-.96a.48.48 0 0 0-.6.22L2.07 9.87a.47.47 0 0 0 .11.61l2.03 1.58c-.04.31-.07.63-.07.94s.03.63.07.94l-2.03 1.58a.47.47 0 0 0-.11.61l1.92 3.32c.12.21.38.29.6.22l2.39-.96c.5.36 1.04.67 1.62.94l.36 2.54c.06.24.27.41.47.41h3.84c.21 0 .41-.17.47-.41l.36-2.54a7.47 7.47 0 0 0 1.62-.94l2.39.96c.22.08.48 0 .6-.22l1.92-3.32a.47.47 0 0 0-.12-.61l-2.03-1.58z" />
  </svg>
);

const IconPlus = () => (
  <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor">
    <path d="M12 5v14M5 12h14" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" fill="none" />
  </svg>
);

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
    { label: "Dashboard", icon: <IconDashboard />, onClick: goHome, active: isHome },
    { label: "My Trips", icon: <IconTrips />, onClick: goHome, active: false },
    {
      label: "Finances",
      icon: <IconFinances />,
      onClick: currentTripId ? () => {} : goHome,
      active: !!currentTripId,
    },
    { label: "Settings", icon: <IconSettings />, onClick: () => {}, active: false },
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
            className="w-full flex items-center justify-center gap-2 rounded-xl bg-bunq-accent text-white px-3 py-2.5 text-sm font-semibold transition hover:bg-orange-500 active:scale-[0.98]"
          >
            <IconPlus />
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
