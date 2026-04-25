import { useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import { getChecklist } from "../api/agent";
import { ApiError } from "../api/client";
import type { Checklist } from "../types";
import ChatFab from "../components/ChatFab";
import ChatModal from "../components/ChatModal";
import ChecklistPanel from "../components/ChecklistPanel";
import TripDashboard from "../components/TripDashboard";
import { useTripStore } from "../store/useTripStore";

interface Props {
  tripId: number;
}

function is404(err: unknown): boolean {
  return err instanceof ApiError && err.status === 404;
}

export default function TripPage({ tripId }: Props) {
  const chatOpen = useTripStore((s) => s.chatOpen);
  const openChat = useTripStore((s) => s.openChat);
  const closeChat = useTripStore((s) => s.closeChat);
  const justCreated = useTripStore((s) => s.justCreatedTripId);
  const clearJustCreated = useTripStore((s) => s.clearJustCreated);

  // If the user just created this trip, auto-open the chat modal once.
  useEffect(() => {
    if (justCreated === tripId) {
      openChat();
      clearJustCreated();
    }
  }, [justCreated, tripId, openChat, clearJustCreated]);

  const checklistQuery = useQuery<Checklist>({
    queryKey: ["trip", tripId, "checklist"],
    queryFn: () => getChecklist(tripId),
    retry: (_, err) => !is404(err),
  });

  // Trip deleted or never existed — go home.
  useEffect(() => {
    if (is404(checklistQuery.error)) {
      window.location.hash = "";
    }
  }, [checklistQuery.error]);

  const checklist = checklistQuery.data ?? { items: [] };

  return (
    <div className="space-y-6 pb-20">
      <ChecklistPanel checklist={checklist} />
      <TripDashboard tripId={tripId} />
      <ChatFab onClick={openChat} />
      <ChatModal
        tripId={tripId}
        open={chatOpen}
        onClose={closeChat}
        onChecklistUpdated={() => checklistQuery.refetch()}
      />
    </div>
  );
}
