import { PropsWithChildren, useEffect, useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Compass, LayoutDashboard, Wallet, Plus } from "lucide-react";
import { apiGet } from "../api/client";
import { listTrips } from "../api/trips";
import { useTripStore } from "../store/useTripStore";
import type { Trip } from "../types";
import AppBackground from "./AppBackground";
import Modal from "./Modal";
import TripCreation from "./TripCreation";

interface Health {
  ok: boolean;
  bunq_mode: "mock" | "real";
  agent_provider: string;
  environment: string;
}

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
    { label: "Dashboard", icon: <LayoutDashboard className="h-4 w-4" aria-hidden />, onClick: goHome, active: activeTab === "Dashboard" },
    {
      label: "Finances",
      icon: <Wallet className="h-4 w-4" aria-hidden />,
      onClick: goToFinances,
      active: activeTab === "Finances",
    },
  ];

  return (
    <div className="flex h-screen overflow-hidden">
      <AppBackground />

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

      {/* Sidebar — glass surface with a subtle gradient divider on its right edge.
          We don't use .glass-panel here because that adds a full border; the
          sidebar is flush to the viewport edges, so we want only the right
          hairline + the ::after gradient divider. */}
      <aside className="sidebar-glass sidebar-divider relative w-44 flex-shrink-0 flex flex-col">
        {/* Logo */}
        <div className="px-4 pt-5 pb-4">
          <button onClick={goHome} className="block">
            <div className="flex items-center gap-2">
              <span className="w-7 h-7 rounded-lg bg-zinc-800/80 border border-white/15 flex items-center justify-center text-white">
                <Compass className="h-4 w-4" aria-hidden />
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
                  ? "bg-white/10 text-white font-medium"
                  : "text-white/50 hover:text-white/80 hover:bg-white/[0.04]"
              }`}
            >
              <span className={active ? "text-white" : "text-white/40"}>{icon}</span>
              {label}
            </button>
          ))}
        </nav>

        {/* New Trip CTA */}
        <div className="px-3 pb-3">
          <button
            onClick={() => requestNewTrip()}
            className="w-full flex items-center justify-center gap-2 rounded-xl bg-black text-white border border-white/15 px-3 py-2.5 text-sm font-semibold transition hover:bg-zinc-900 active:scale-[0.98]"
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
