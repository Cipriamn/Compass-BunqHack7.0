import { MapPin, Plane } from "lucide-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { deleteTrip, listTrips } from "../api/trips";
import type { Trip } from "../types";
import TravelDetectionBanner from "../components/TravelDetectionBanner";
import { useTripStore } from "../store/useTripStore";

const DESTINATION_GRADIENTS: Record<string, string> = {
  tokyo: "from-purple-900 via-pink-900 to-orange-900",
  paris: "from-blue-900 via-indigo-900 to-purple-900",
  barcelona: "from-orange-900 via-red-900 to-pink-900",
  berlin: "from-zinc-900 via-slate-800 to-zinc-900",
  amsterdam: "from-teal-900 via-cyan-900 to-blue-900",
  "new york": "from-slate-900 via-zinc-800 to-slate-900",
  london: "from-stone-900 via-gray-800 to-stone-900",
};

function tripGradient(destination: string | null): string {
  if (!destination) return "from-zinc-900 to-zinc-800";
  const key = destination.toLowerCase();
  for (const [k, v] of Object.entries(DESTINATION_GRADIENTS)) {
    if (key.includes(k)) return v;
  }
  return "from-indigo-900 via-purple-900 to-zinc-900";
}

export default function HomePage() {
  const queryClient = useQueryClient();
  const tripsQuery = useQuery({ queryKey: ["trips"], queryFn: listTrips });
  const deleteMutation = useMutation({
    mutationFn: (tripId: number) => deleteTrip(tripId),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["trips"] }),
  });

  const openTrip = (trip: Trip) => {
    window.location.hash = `#/trip/${trip.id}`;
  };

  const trips = tripsQuery.data ?? [];
  const activeTrip = trips.find((t) => t.status === "active") ?? trips[0] ?? null;
  const pastTrips = trips.filter((t) => t !== activeTrip);

  return (
    <div className="p-6 space-y-8">
      <TravelDetectionBanner />

      {/* Page header */}
      <div>
        <h1 className="text-3xl font-bold text-white">Hub</h1>
        <p className="text-white/50 text-sm mt-1">Your command center.</p>
      </div>

      {/* Loading / error */}
      {tripsQuery.isLoading && (
        <div className="text-white/40 text-sm">Loading trips…</div>
      )}
      {tripsQuery.error && (
        <div className="card text-bunq-danger text-sm">
          Could not load trips. Is the backend running on :8000?
        </div>
      )}

      {/* Active journey */}
      {activeTrip && (
        <section>
          <div className="text-[11px] font-semibold tracking-widest text-white/40 uppercase mb-3">
            Active Journey
          </div>
          <button
            className="w-full text-left rounded-xl overflow-hidden border border-white/[0.08] group cursor-pointer"
            onClick={() => openTrip(activeTrip)}
          >
            <div
              className={`relative bg-gradient-to-br ${tripGradient(activeTrip.destination)} p-5 min-h-[160px] flex flex-col justify-between`}
            >
              {/* Delete button — stops propagation so it doesn't open the trip */}
              <div className="absolute top-3 right-3">
                <button
                  className="rounded-lg bg-black/35 px-3 py-1.5 text-xs font-medium text-red-200 hover:bg-red-500/30 transition"
                  onClick={(e) => {
                    e.stopPropagation();
                    if (confirm(`Delete "${activeTrip.name}"?`)) deleteMutation.mutate(activeTrip.id);
                  }}
                >
                  Delete
                </button>
              </div>

              {/* Stats row */}
              <div className="flex gap-3 justify-end pt-8">
                {activeTrip.start_date && activeTrip.end_date && (
                  <StatPill label="Days remaining" value={daysLeft(activeTrip)} />
                )}
                {activeTrip.total_budget && (
                  <StatPill label="Budget" value={`${activeTrip.total_budget} ${activeTrip.currency}`} />
                )}
              </div>

              {/* Budget bar */}
              {activeTrip.total_budget && (
                <div>
                  <div className="text-[10px] text-white/40 mb-1">Budget Tracker</div>
                  <div className="h-1 rounded-full bg-white/10 overflow-hidden w-48">
                    <div className="h-full rainbow-bar w-1/3" />
                  </div>
                </div>
              )}

              {/* Trip name */}
              <div className="mt-3 flex items-center gap-2">
                <span className="w-6 h-6 rounded-full bg-bunq-accent flex items-center justify-center">
                  <Plane className="h-3 w-3 text-white" aria-hidden />
                </span>
                <div>
                  <div className="font-semibold text-white">{activeTrip.name}</div>
                  {activeTrip.destination && (
                    <div className="text-xs text-white/50">{activeTrip.destination}</div>
                  )}
                </div>
              </div>
            </div>
          </button>
        </section>
      )}

      {/* Past adventures */}
      {pastTrips.length > 0 && (
        <section>
          <div className="text-[11px] font-semibold tracking-widest text-white/40 uppercase mb-3">
            Past Adventures
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">
            {pastTrips.map((trip) => (
              <PastTripCard
                key={trip.id}
                trip={trip}
                onOpen={() => openTrip(trip)}
                onDelete={() => {
                  if (confirm(`Delete "${trip.name}"?`)) deleteMutation.mutate(trip.id);
                }}
              />
            ))}
          </div>
        </section>
      )}

      {/* Empty state */}
      {!tripsQuery.isLoading && trips.length === 0 && (
        <div className="card text-white/50 text-sm text-center py-10">
          No trips yet — click <b>New Trip</b> to start planning.
        </div>
      )}
    </div>
  );
}

function StatPill({ label, value }: { label: string; value: string }) {
  return (
    <div className="bg-black/40 backdrop-blur-sm rounded-lg px-3 py-2 text-left border border-white/10">
      <div className="text-[10px] text-white/50 leading-none mb-0.5">{label}</div>
      <div className="text-sm font-bold text-white leading-none">{value}</div>
    </div>
  );
}

function PastTripCard({
  trip,
  onOpen,
  onDelete,
}: {
  trip: Trip;
  onOpen: () => void;
  onDelete: () => void;
}) {
  return (
    <div className="text-left rounded-xl overflow-hidden border border-white/[0.08] group relative">
      <div
        className={`bg-gradient-to-br ${tripGradient(trip.destination)} p-4 h-28 flex flex-col justify-between`}
      >
        <div className="flex items-start justify-between gap-2">
          <div className="font-semibold text-white text-sm leading-tight">{trip.name}</div>
          <button
            className="rounded-md bg-black/60 px-2 py-1 text-[10px] text-red-300 hover:bg-red-500/30 transition"
            onClick={onDelete}
          >
            Delete
          </button>
        </div>
        <div>
          {trip.start_date && (
            <div className="text-[11px] text-white/50">
              {new Date(trip.start_date).toLocaleDateString("en-GB", {
                month: "short",
                year: "numeric",
              })}
            </div>
          )}
          {trip.destination && (
            <div className="text-xs text-bunq-accent/80 flex items-center gap-1 mt-0.5">
              <MapPin className="h-3 w-3" aria-hidden />
              {trip.destination}
            </div>
          )}
        </div>
      </div>
      <button
        className="w-full border-t border-white/[0.08] bg-black/20 px-3 py-2 text-left text-xs font-medium text-white/70 hover:bg-white/[0.04] hover:text-white transition"
        onClick={onOpen}
      >
        Open trip
      </button>
    </div>
  );
}

function daysLeft(trip: Trip): string {
  if (!trip.end_date) return "—";
  const end = new Date(trip.end_date).getTime();
  const now = Date.now();
  const days = Math.ceil((end - now) / (1000 * 60 * 60 * 24));
  if (days < 0) return "Completed";
  if (days === 0) return "Today";
  return `${days} Days`;
}
