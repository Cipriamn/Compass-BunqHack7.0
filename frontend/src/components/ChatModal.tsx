import type { Checklist, Trip } from "../types";
import Modal from "./Modal";
import TripAgentChat from "./TripAgentChat";

interface Props {
  tripId: number;
  open: boolean;
  onClose: () => void;
  onTripUpdated?: (trip: Trip) => void;
  onChecklistUpdated?: (checklist: Checklist) => void;
}

export default function ChatModal({
  tripId,
  open,
  onClose,
  onTripUpdated,
  onChecklistUpdated,
}: Props) {
  return (
    <Modal open={open} onClose={onClose} title="Trip agent">
      <TripAgentChat
        tripId={tripId}
        embedded
        onTripUpdated={onTripUpdated}
        onChecklistUpdated={onChecklistUpdated}
      />
    </Modal>
  );
}
