import { useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import Layout from "./components/Layout";
import HomePage from "./pages/HomePage";
import TripPage from "./pages/TripPage";
import { listTrips } from "./api/trips";
import { useTripStore } from "./store/useTripStore";
import type { Trip } from "./types";

export default function App() {
  const currentTripId = useTripStore((s) => s.currentTripId);
  const setCurrentTripId = useTripStore((s) => s.setCurrentTripId);

  // Keep the current trip id in the URL (#/trip/<id>) so refresh lands
  // in the same place — no router dependency for this hackathon scope.
  useEffect(() => {
    const sync = () => {
      const match = window.location.hash.match(/^#\/trip\/(\d+)/);
      if (match) {
        setCurrentTripId(Number(match[1]));
      } else {
        setCurrentTripId(null);
      }
    };
    sync();
    window.addEventListener("hashchange", sync);
    return () => window.removeEventListener("hashchange", sync);
  }, [setCurrentTripId]);

  // If the hash points to a trip that no longer exists, go home.
  const tripsQuery = useQuery<Trip[]>({
    queryKey: ["trips"],
    queryFn: listTrips,
    enabled: currentTripId != null,
  });
  useEffect(() => {
    if (
      currentTripId != null &&
      tripsQuery.data != null &&
      !tripsQuery.data.some((t) => t.id === currentTripId)
    ) {
      window.location.hash = "";
    }
  }, [currentTripId, tripsQuery.data]);

  return <Layout>{currentTripId ? <TripPage tripId={currentTripId} /> : <HomePage />}</Layout>;
}
