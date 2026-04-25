import { PropsWithChildren, useEffect, useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { apiGet } from "../api/client";
import { listTrips } from "../api/trips";
import { useTripStore } from "../store/useTripStore";
import type { Trip } from "../types";
import Modal from "./Modal";
import TripCreation from "./TripCreation";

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

const IconFinances = () => (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor">
    <path d="M21 4H3a1 1 0 0 0-1 1v14a1 1 0 0 0 1 1h18a1 1 0 0 0 1-1V5a1 1 0 0 0-1-1zm-1 8H4v-2h16v2zm0-4H4V6h16v2z" />
  </svg>
);

const IconPlus = () => (
  <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor">
    <path d="M12 5v14M5 12h14" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" fill="none" />
  </svg>
);

export default function Layout({ children }: PropsWithChildren) {
  const queryClient = useQueryClient();
  const [health, setHealth] = useState<Health | null>(null);
  const [hash, setHash] = useState(window.location.hash);
  const [showCreate, setShowCreate] = useState(false);

  const currentTripId = useTripStore((s) => s.currentTripId);
  const requestNewTrip = useTripStore((s) => s.requestNewTrip);
  const newTripRequested = useTripStore((s) => s.newTripRequested);
  const newTripPrefill = useTripStore((s) => s.newTripPrefill);
  const clearNewTripRequest = useTripStore((s) => s.clearNewTripRequest);
  const markJustCreated = useTripStore((s) => s.markJustCreated);

  const tripsQuery = useQuery<Trip[]>({
    queryKey: ["trips"],
    queryFn: listTrips,
  });

  useEffect(() => {
    apiGet<Health>("/api/health")
      .then(setHealth)
      .catch(() => setHealth(null));
  }, []);

  useEffect(() => {
    const syncHash = () => setHash(window.location.hash);
    window.addEventListener("hashchange", syncHash);
    return () => window.removeEventListener("hashchange", syncHash);
  }, []);

  useEffect(() => {
    if (newTripRequested) {
      setShowCreate(true);
      clearNewTripRequest();
    }
  }, [newTripRequested, clearNewTripRequest]);

  const handleCreated = (trip: Trip) => {
    queryClient.invalidateQueries({ queryKey: ["trips"] });
    markJustCreated(trip.id);
    window.location.hash = `#/trip/${trip.id}`;
    setShowCreate(false);
  };

  const goHome = () => {
    window.location.hash = "#/dashboard";
  };

  const goToFinances = () => {
    if (currentTripId) {
      window.location.hash = `#/trip/${currentTripId}?section=finances`;
      return;
    }
    const trips = tripsQuery.data ?? [];
    const target = trips.find((trip) => trip.status === "active") ?? trips[0];
    if (target) {
      window.location.hash = `#/trip/${target.id}?section=finances`;
      return;
    }
    window.location.hash = "#/dashboard";
  };

  const activeTab = useMemo(() => {
    if (hash.startsWith("#/trip/")) return "Finances";
    return "Dashboard";
  }, [hash]);

  const navItems = [
    { label: "Dashboard", icon: <IconDashboard />, onClick: goHome, active: activeTab === "Dashboard" },
    {
      label: "Finances",
      icon: <IconFinances />,
      onClick: goToFinances,
      active: activeTab === "Finances",
    },
  ];

  return (
    <div className="flex h-screen bg-bunq-warm overflow-hidden">
      <Modal open={showCreate} onClose={() => setShowCreate(false)} title="Create a trip" compact>
        <div className="p-5">
          <TripCreation
            initialName={newTripPrefill?.name}
            initialDestination={newTripPrefill?.destination}
            onCreated={handleCreated}
            onCancel={() => setShowCreate(false)}
          />
        </div>
      </Modal>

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
            onClick={() => requestNewTrip()}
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
