import { useEffect, useState } from "react";
import { detectLocation } from "../api/trips";
import type { LocationDetect } from "../types";
import { useTripStore } from "../store/useTripStore";

interface Props {
  onCreateTrip: (prefill: { name: string; destination: string }) => void;
}

export default function TravelDetectionBanner({ onCreateTrip }: Props) {
  const [detection, setDetection] = useState<LocationDetect | null>(null);
  const dismissed = useTripStore((s) => s.travelBannerDismissed);
  const dismiss = useTripStore((s) => s.dismissTravelBanner);

  useEffect(() => {
    detectLocation().then(setDetection).catch(() => setDetection(null));
  }, []);

  if (!detection?.is_travelling || dismissed) return null;

  return (
    <div className="card flex flex-col md:flex-row md:items-center gap-4 justify-between bg-gradient-to-r from-bunq-accent/10 to-bunq-blue/10 border-bunq-accent/30">
      <div>
        <div className="font-semibold">
          Looks like you&rsquo;re in {detection.current_city}.
        </div>
        <div className="text-sm text-white/60">
          Home base: {detection.home_city}. Want to turn this into a tracked trip?
        </div>
      </div>
      <div className="flex gap-2">
        <button
          className="btn-primary"
          onClick={() =>
            onCreateTrip({
              name: detection.suggested_trip_name || `Trip to ${detection.current_city}`,
              destination: detection.suggested_destination || detection.current_city,
            })
          }
        >
          Create trip to {detection.current_city}
        </button>
        <button className="btn-ghost" onClick={dismiss}>
          Not now
        </button>
      </div>
    </div>
  );
}
