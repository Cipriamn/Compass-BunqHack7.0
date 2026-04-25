import { useCallback, useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { simulateIncoming } from "../api/trips";
import type { BucketCategory, Transaction } from "../types";
import { CategoryIcon } from "./Icon";

interface Props {
  tripId: number;
  recentTransactions: Transaction[];
  currency: string;
}

const CATEGORY_BG: Record<BucketCategory, string> = {
  food: "bg-bunq-accent/20",
  transport: "bg-bunq-blue/20",
  accommodation: "bg-bunq-green/20",
  activities: "bg-bunq-blue/20",
  shopping: "bg-bunq-purple/20",
  emergency: "bg-bunq-danger/20",
  other: "bg-white/10",
};

function formatRelative(dateStr: string): string {
  const d = new Date(dateStr);
  const diff = Date.now() - d.getTime();
  const seconds = Math.floor(diff / 1000);
  if (seconds < 10) return "Just now";
  if (seconds < 60) return `${seconds}s ago`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  return `${Math.floor(hours / 24)}d ago`;
}

export default function LiveTransactionFeed({ tripId, recentTransactions, currency }: Props) {
  const queryClient = useQueryClient();
  const [loading, setLoading] = useState(false);
  const [newTxId, setNewTxId] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const highlightTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const fireIncoming = useCallback(async () => {
    if (loading) return;
    setLoading(true);
    setError(null);
    try {
      const tx = await simulateIncoming(tripId);
      setNewTxId(tx.id);
      if (highlightTimerRef.current) clearTimeout(highlightTimerRef.current);
      highlightTimerRef.current = setTimeout(() => setNewTxId(null), 3000);
      await queryClient.invalidateQueries({ queryKey: ["trip", tripId, "dashboard"] });
    } catch {
      setError("Could not simulate payment.");
    } finally {
      setLoading(false);
    }
  }, [loading, tripId, queryClient]);

  useEffect(() => {
    return () => {
      if (highlightTimerRef.current) clearTimeout(highlightTimerRef.current);
    };
  }, []);

  return (
    // flex-1 + min-h-0 lets the card stretch to fill the side-panel column
    // while keeping the inner list scrollable instead of expanding the card.
    <div className="card flex flex-col flex-1 min-h-0 gap-4">
      {/* Header (fixed) */}
      <div className="flex items-center justify-between flex-shrink-0">
        <div className="text-[11px] font-semibold tracking-widest text-white/40 uppercase">
          Live Transactions
        </div>
        <button
          onClick={fireIncoming}
          disabled={loading}
          className="btn-primary text-xs px-3 py-1.5 disabled:opacity-50 disabled:cursor-not-allowed"
        >
          {loading ? (
            <span className="flex items-center gap-1.5">
              <span className="inline-block w-3 h-3 border border-current border-t-transparent rounded-full animate-spin" />
              Processing
            </span>
          ) : (
            "+ Simulate payment"
          )}
        </button>
      </div>

      {error && <div className="text-xs text-bunq-danger flex-shrink-0">{error}</div>}

      {recentTransactions.length === 0 ? (
        <div className="text-sm text-white/30 text-center py-4">
          No transactions yet — simulate an incoming payment above.
        </div>
      ) : (
        // flex-1 + min-h-0 + overflow-y-auto = the list scrolls inside the
        // card; -mr-2 + pr-2 gives the scrollbar room without shifting rows.
        <div className="flex-1 min-h-0 overflow-y-auto scroll-themed -mr-2 pr-2 space-y-2">
          {recentTransactions.map((tx) => {
            const cat = tx.category as BucketCategory;
            const bg = CATEGORY_BG[cat] ?? "bg-white/10";
            const isNeg = Number(tx.amount) < 0;
            const isNew = tx.id === newTxId;
            return (
              <div
                key={tx.id}
                className={`flex items-center gap-3 rounded-lg px-2 py-1.5 transition-colors duration-700 ${
                  isNew ? "bg-bunq-accent/10 ring-1 ring-bunq-accent/30" : "bg-transparent"
                }`}
              >
                <span className={`w-8 h-8 rounded-lg ${bg} flex items-center justify-center flex-shrink-0`}>
                  <CategoryIcon category={cat} className="h-4 w-4" />
                </span>
                <div className="flex-1 min-w-0">
                  <div className="text-sm text-white truncate">
                    {tx.merchant_name ?? tx.description ?? "Transaction"}
                  </div>
                  <div className="text-[11px] text-white/40 capitalize flex gap-1.5">
                    <span>{tx.category}</span>
                    <span>·</span>
                    <span>{formatRelative(tx.occurred_at)}</span>
                    {tx.source === "bunq" && (
                      <>
                        <span>·</span>
                        <span className="text-bunq-accent/70">bunq</span>
                      </>
                    )}
                  </div>
                </div>
                <div className={`text-sm font-semibold flex-shrink-0 ${isNeg ? "text-white" : "text-bunq-green"}`}>
                  {isNeg ? "" : "+"}
                  {Number(tx.amount).toFixed(2)} {currency}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
