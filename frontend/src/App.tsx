import { useEffect } from "react";
import Layout from "./components/Layout";
import HomePage from "./pages/HomePage";
import TripPage from "./pages/TripPage";
import { useTripStore } from "./store/useTripStore";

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

  return <Layout>{currentTripId ? <TripPage tripId={currentTripId} /> : <HomePage />}</Layout>;
}
