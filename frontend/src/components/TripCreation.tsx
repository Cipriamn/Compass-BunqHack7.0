import { useState } from "react";
import { createTrip } from "../api/trips";
import type { Trip } from "../types";

interface Props {
  initialName?: string;
  initialDestination?: string;
  onCreated: (trip: Trip) => void;
  onCancel?: () => void;
}

export default function TripCreation({
  initialName = "",
  initialDestination = "",
  onCreated,
  onCancel,
}: Props) {
  const [name, setName] = useState(initialName);
  const [destination, setDestination] = useState(initialDestination);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async () => {
    if (!name.trim()) {
      setError("Give your trip a name.");
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const trip = await createTrip({ name, destination: destination || null });
      onCreated(trip);
    } catch (e) {
      setError("Could not create trip — is the backend running?");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="space-y-4">
      <div>
        <label className="text-sm font-medium text-white/80">Trip name</label>
        <input
          className="input mt-1 focus:border-white/40 focus:ring-white/10"
          placeholder="Barcelona 2026"
          value={name}
          onChange={(e) => setName(e.target.value)}
          autoFocus
        />
      </div>
      <div>
        <label className="text-sm font-medium text-white/80">Destination (optional)</label>
        <input
          className="input mt-1 focus:border-white/40 focus:ring-white/10"
          placeholder="Barcelona"
          value={destination}
          onChange={(e) => setDestination(e.target.value)}
        />
        <p className="text-xs text-white/40 mt-1">
          Skip this if you like — the agent pops up next and asks in the chat.
        </p>
      </div>
      {error && <div className="text-sm text-bunq-danger">{error}</div>}
      <div className="flex gap-2 justify-end pt-2">
        {onCancel && (
          <button className="btn-ghost" onClick={onCancel}>
            Cancel
          </button>
        )}
        <button className="btn-primary" onClick={submit} disabled={submitting}>
          {submitting ? "Creating…" : "Start planning"}
        </button>
      </div>
    </div>
  );
}
