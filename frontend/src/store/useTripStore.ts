/**
 * Global UI state.
 *
 * Kept deliberately small: the React Query cache owns server data; this
 * store only tracks which trip the UI is focused on and a handful of
 * ephemeral UI flags.
 */

import { create } from "zustand";

interface TripStoreState {
  /** Current trip id (driven by the URL hash). */
  currentTripId: number | null;
  setCurrentTripId: (id: number | null) => void;

  /** Whether the floating chat panel is visible. */
  chatOpen: boolean;
  openChat: () => void;
  closeChat: () => void;
  toggleChat: () => void;

  /**
   * Set to the trip id right after it's created so ``TripPage`` can auto-
   * open the chat once, then cleared. Prevents the chat from popping up
   * again on every page refresh.
   */
  justCreatedTripId: number | null;
  markJustCreated: (id: number) => void;
  clearJustCreated: () => void;

  /** Travel-detection banner dismiss flag. */
  travelBannerDismissed: boolean;
  dismissTravelBanner: () => void;

  /** Message to auto-send when chat opens (cleared after use). */
  pendingChatMessage: string | null;
  setPendingChatMessage: (msg: string | null) => void;

  /** Set by the sidebar "+ New Trip" button; cleared by Layout after it opens the modal. */
  newTripRequested: boolean;
  newTripPrefill: { name: string; destination: string } | null;
  requestNewTrip: (prefill?: { name: string; destination: string }) => void;
  clearNewTripRequest: () => void;
}

export const useTripStore = create<TripStoreState>((set) => ({
  currentTripId: null,
  setCurrentTripId: (id) => set({ currentTripId: id }),

  chatOpen: false,
  openChat: () => set({ chatOpen: true }),
  closeChat: () => set({ chatOpen: false }),
  toggleChat: () => set((s) => ({ chatOpen: !s.chatOpen })),

  justCreatedTripId: null,
  markJustCreated: (id) => set({ justCreatedTripId: id }),
  clearJustCreated: () => set({ justCreatedTripId: null }),

  travelBannerDismissed: false,
  dismissTravelBanner: () => set({ travelBannerDismissed: true }),

  pendingChatMessage: null,
  setPendingChatMessage: (msg) => set({ pendingChatMessage: msg }),

  newTripRequested: false,
  newTripPrefill: null,
  requestNewTrip: (prefill) => set({ newTripRequested: true, newTripPrefill: prefill ?? null }),
  clearNewTripRequest: () => set({ newTripRequested: false, newTripPrefill: null }),
}));
