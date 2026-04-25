import { useMemo, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { updateBucket } from "../api/trips";
import type { BucketCategory, BucketSummary } from "../types";

interface Props {
  tripId: number;
  buckets: BucketSummary[];
  currency: string;
  totalBudget?: number;
  totalSpent?: number;
}

const CATEGORY_COLOR: Record<BucketCategory, string> = {
  food: "#FF6A00",
  transport: "#438FFF",
  accommodation: "#40BF4A",
  activities: "#438FFF",
  shopping: "#9D50BB",
  emergency: "#FF3B30",
  other: "#6B7280",
};

const CATEGORY_ICON: Record<BucketCategory, string> = {
  food: "🍽",
  transport: "🚆",
  accommodation: "🏨",
  activities: "🎟",
  shopping: "🛍",
  emergency: "🩺",
  other: "✨",
};

const CATEGORY_BG: Record<BucketCategory, string> = {
  food: "bg-bunq-accent/20",
  transport: "bg-bunq-blue/20",
  accommodation: "bg-bunq-green/20",
  activities: "bg-bunq-blue/20",
  shopping: "bg-bunq-purple/20",
  emergency: "bg-bunq-danger/20",
  other: "bg-white/10",
};

export default function BucketEditor({ tripId, buckets, currency, totalBudget, totalSpent = 0 }: Props) {
  const queryClient = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Local draft values so the total updates live as the user drags.
  const [draftValues, setDraftValues] = useState<Record<number, number>>(
    () => Object.fromEntries(buckets.map((b) => [b.bucket.id, Number(b.bucket.allocated)]))
  );

  const liveTotal = useMemo(
    () => Object.values(draftValues).reduce((s, v) => s + v, 0),
    [draftValues],
  );

  const budget = totalBudget ?? liveTotal;
  const realRemaining = budget - totalSpent;          // money actually left to spend
  const overBudget = budget > 0 && liveTotal > budget;
  const unallocated = realRemaining - (liveTotal - totalSpent); // unassigned remaining
  const currencySymbol = currency === "EUR" ? "€" : currency;

  const handleDrag = (bucketId: number, raw: string) => {
    const next = Number(raw);
    // Compute what the total would be with this new value.
    const otherTotal = Object.entries(draftValues)
      .filter(([id]) => Number(id) !== bucketId)
      .reduce((s, [, v]) => s + v, 0);
    // Clamp so we never exceed the budget.
    const capped = totalBudget != null ? Math.min(next, totalBudget - otherTotal) : next;
    setDraftValues((prev) => ({ ...prev, [bucketId]: capped }));
  };

  const saveAllocation = async (bucketId: number) => {
    const value = draftValues[bucketId];
    if (totalBudget != null) {
      const otherTotal = Object.entries(draftValues)
        .filter(([id]) => Number(id) !== bucketId)
        .reduce((s, [, v]) => s + v, 0);
      if (otherTotal + value > totalBudget) {
        setError(`Total would exceed your ${currencySymbol}${totalBudget} budget.`);
        return;
      }
    }
    setError(null);
    setBusy(true);
    try {
      await updateBucket(tripId, bucketId, { allocated: String(value) });
      await queryClient.invalidateQueries({ queryKey: ["trip", tripId, "dashboard"] });
    } catch {
      setError("Could not update allocation.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-4">
      <div className="text-[11px] font-semibold tracking-widest text-white/40 uppercase">
        Budget Allocation
      </div>

      {/* Total budget hero */}
      <div className="card bg-gradient-to-r from-bunq-soft to-bunq-surface-high">
        <div className="text-[11px] text-white/40 uppercase tracking-wide mb-1">Remaining to spend</div>
        <div className={`text-3xl font-bold ${overBudget ? "text-bunq-danger" : "text-white"}`}>
          {currencySymbol}{realRemaining.toFixed(2)}
          {totalBudget != null && (
            <span className="text-base font-normal text-white/40"> of {currencySymbol}{totalBudget.toFixed(2)}</span>
          )}
        </div>
        <div className="flex items-center gap-4 mt-2 text-xs">
          {totalSpent > 0 && (
            <span className="text-white/40">{currencySymbol}{totalSpent.toFixed(2)} spent</span>
          )}
          {overBudget ? (
            <span className="text-bunq-danger font-medium">
              {currencySymbol}{Math.abs(budget - liveTotal).toFixed(2)} over budget
            </span>
          ) : unallocated > 0.01 ? (
            <span className="text-white/40">
              {currencySymbol}{unallocated.toFixed(2)} unassigned
            </span>
          ) : null}
        </div>
      </div>

      {/* Bucket sliders 2-column grid */}
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        {buckets.map((b) => {
          const cat = b.bucket.category as BucketCategory;
          const color = CATEGORY_COLOR[cat] ?? "#6B7280";
          const icon = CATEGORY_ICON[cat] ?? "✨";
          const bg = CATEGORY_BG[cat] ?? "bg-white/10";
          const allocated = draftValues[b.bucket.id] ?? Number(b.bucket.allocated);
          const maxVal = totalBudget ?? Math.max(allocated * 1.5, 100);
          const pctOfBudget = budget > 0 ? Math.round((allocated / budget) * 100) : 0;

          const spent = Number(b.spent);
          const remaining = allocated - spent;
          const pctSpent = allocated > 0 ? (spent / allocated) * 100 : 0;
          const isLow = pctSpent >= 80;

          return (
            <div key={b.bucket.id} className="card space-y-3">
              <div className="flex items-start justify-between">
                <span className={`w-8 h-8 rounded-lg ${bg} flex items-center justify-center text-base`}>
                  {icon}
                </span>
                {/* Primary: remaining to spend */}
                <div className="text-right">
                  <div className={`text-lg font-bold ${isLow ? "text-bunq-danger" : "text-white"}`}>
                    {currencySymbol}{remaining.toFixed(2)} left
                  </div>
                  <div className="text-[11px] text-white/30">
                    of {currencySymbol}{allocated.toFixed(0)} budgeted
                  </div>
                </div>
              </div>
              <div>
                <div className="text-sm font-medium text-white">{b.bucket.name}</div>
                <div className="text-xs text-white/40">
                  {pctSpent.toFixed(0)}% spent · {pctOfBudget}% of total budget
                </div>
              </div>
              <input
                type="range"
                min="0"
                max={maxVal}
                step="5"
                value={allocated}
                disabled={busy}
                style={
                  {
                    "--range-color": color,
                    background: `linear-gradient(to right, ${color} 0%, ${color} ${(allocated / maxVal) * 100}%, rgba(255,255,255,0.12) ${(allocated / maxVal) * 100}%, rgba(255,255,255,0.12) 100%)`,
                  } as React.CSSProperties
                }
                onChange={(e) => handleDrag(b.bucket.id, e.target.value)}
                onMouseUp={() => saveAllocation(b.bucket.id)}
                onTouchEnd={() => saveAllocation(b.bucket.id)}
                className="w-full"
              />
              <div className="flex justify-between text-[11px] text-white/30">
                <span>0</span>
                <span>{currencySymbol}{maxVal.toFixed(0)} max</span>
              </div>
            </div>
          );
        })}
      </div>

      {error && <div className="text-xs text-bunq-danger">{error}</div>}

      <div className="flex justify-center">
        <div className="text-xs text-white/30 text-center">
          Drag sliders to reallocate · changes save automatically
        </div>
      </div>
    </div>
  );
}
