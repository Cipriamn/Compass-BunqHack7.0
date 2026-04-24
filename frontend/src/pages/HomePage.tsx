import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { deleteTrip, listTrips } from "../api/trips";
import type { Trip } from "../types";
import Modal from "../components/Modal";
import TravelDetectionBanner from "../components/TravelDetectionBanner";
import TripCreation from "../components/TripCreation";
import { useTripStore } from "../store/useTripStore";

export default function HomePage() {
  const queryClient = useQueryClient();
  const tripsQuery = useQuery({ queryKey: ["trips"], queryFn: listTrips });
  const [showCreate, setShowCreate] = useState(false);
  const [prefill, setPrefill] = useState<{ name: string; destination: string } | null>(null);
  const markJustCreated = useTripStore((s) => s.markJustCreated);

  const deleteMutation = useMutation({
    mutationFn: (tripId: number) => deleteTrip(tripId),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["trips"] }),
  });

  const openTrip = (trip: Trip) => {
    window.location.hash = `#/trip/${trip.id}`;
  };

  const handleCreated = (trip: Trip) => {
    queryClient.invalidateQueries({ queryKey: ["trips"] });
    // Signal TripPage to auto-open the chat exactly once.
    markJustCreated(trip.id);
    openTrip(trip);
  };

  return (
    <div className="space-y-6">
      <TravelDetectionBanner
        onCreateTrip={(p) => {
          setPrefill(p);
          setShowCreate(true);
        }}
      />

      <div className="flex items-center justify-between">
        <h2 className="text-xl font-semibold">Your trips</h2>
        <button
          className="btn-primary"
          onClick={() => {
            setPrefill(null);
            setShowCreate(true);
          }}
        >
          + New trip
        </button>
      </div>

      <Modal
        open={showCreate}
        onClose={() => setShowCreate(false)}
        title="Create a trip"
        compact
      >
        <div className="p-5">
          <TripCreation
            initialName={prefill?.name}
            initialDestination={prefill?.destination}
            onCreated={(trip) => {
              setShowCreate(false);
              handleCreated(trip);
            }}
            onCancel={() => setShowCreate(false)}
          />
        </div>
      </Modal>

      {tripsQuery.isLoading && <div className="card">Loading trips…</div>}
      {tripsQuery.error && (
        <div className="card text-bunq-danger">
          Could not load trips. Is the backend running on :8000?
        </div>
      )}
      {tripsQuery.data && tripsQuery.data.length === 0 && (
        <div className="card text-bunq/70">
          You don&rsquo;t have any trips yet. Click <b>New trip</b> to start planning.
        </div>
      )}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {tripsQuery.data?.map((trip) => (
          <button
            key={trip.id}
            className="card text-left hover:shadow-lg transition"
            onClick={() => openTrip(trip)}
          >
            <div className="flex items-start justify-between gap-2">
              <div>
                <div className="text-xs text-bunq/60">{trip.status}</div>
                <div className="text-lg font-semibold">{trip.name}</div>
                {trip.destination && (
                  <div className="text-sm text-bunq/70">📍 {trip.destination}</div>
                )}
              </div>
              <div className="text-right">
                <div className="text-xs text-bunq/60">budget</div>
                <div className="text-sm font-semibold">
                  {trip.total_budget ?? "—"} {trip.currency}
                </div>
              </div>
            </div>
            <div className="mt-3 text-xs text-bunq/50 flex items-center justify-between">
              <span>
                {trip.start_date || "?"} → {trip.end_date || "?"}
              </span>
              <span
                className="text-bunq-danger hover:underline"
                onClick={(e) => {
                  e.stopPropagation();
                  if (confirm(`Delete trip "${trip.name}"?`)) {
                    deleteMutation.mutate(trip.id);
                  }
                }}
              >
                delete
              </span>
            </div>
          </button>
        ))}
      </div>
    </div>
  );
}
