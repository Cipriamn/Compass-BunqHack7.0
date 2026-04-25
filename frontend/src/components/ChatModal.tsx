import { useEffect } from "react";
import type { Checklist, Trip } from "../types";
import { Icon } from "./Icon";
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
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", onKey);
      document.body.style.overflow = prev;
    };
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-stretch sm:p-4 sm:items-center sm:justify-center">
      {/* Dim layer — keeps focus on the chat without fully hiding the aurora. */}
      <div
        className="absolute inset-0 bg-black/40 backdrop-blur-sm"
        onClick={onClose}
        aria-hidden
      />

      {/* Glass chat shell. Full-bleed on mobile, centered card on larger screens. */}
      <div className="glass-chat relative z-10 flex flex-col w-full max-w-5xl h-full sm:h-[92vh] sm:rounded-2xl overflow-hidden">
        {/* Header bar */}
        <div className="flex items-center justify-between px-5 py-3 border-b border-white/[0.08]">
          <div className="flex items-center gap-2">
            <span className="w-7 h-7 rounded-lg bg-white/10 border border-white/15 flex items-center justify-center text-white">
              <Icon name="Bot" className="h-4 w-4" />
            </span>
            <span className="font-bold tracking-wider text-white text-sm">COMPASS</span>
          </div>
          <button
            onClick={onClose}
            className="text-white/50 hover:text-white transition-colors"
            aria-label="Close"
          >
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
              <path d="M18 6L6 18M6 6l12 12" />
            </svg>
          </button>
        </div>

        {/* Chat takes the rest */}
        <div className="flex-1 min-h-0">
          <TripAgentChat
            tripId={tripId}
            embedded
            onTripUpdated={onTripUpdated}
            onChecklistUpdated={onChecklistUpdated}
          />
        </div>

        {/* Rainbow signature bar */}
        <div className="rainbow-bar" />
      </div>
    </div>
  );
}
