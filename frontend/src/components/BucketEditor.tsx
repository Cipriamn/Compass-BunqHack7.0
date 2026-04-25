import { useMemo, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { updateBucket } from "../api/trips";
import type { BucketCategory, BucketSummary } from "../types";

interface Props {
  tripId: number;
  buckets: BucketSummary[];
  currency: string;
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

export default function BucketEditor({ tripId, buckets, currency }: Props) {
  const queryClient = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const totalAllocated = useMemo(
    () => buckets.reduce((sum, b) => sum + Number(b.bucket.allocated), 0),
    [buckets],
  );

  const totalBudget = useMemo(() => {
    // Approximate total from allocated + remaining on first bucket's context.
    // Real total comes from trip, but we don't have it here — use allocated as proxy.
    return totalAllocated;
  }, [totalAllocated]);

  const setAllocation = async (bucketId: number, value: string) => {
    setError(null);
    setBusy(true);
    try {
      await updateBucket(tripId, bucketId, { allocated: value });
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
        <div className="text-[11px] text-white/40 uppercase tracking-wide mb-1">Total Allocated</div>
        <div className="text-3xl font-bold text-white">
          {currency === "EUR" ? "€" : currency}{totalAllocated.toFixed(2)}
        </div>
        <div className="flex items-center gap-3 mt-2 text-xs text-white/50">
          <span className="flex items-center gap-1">
            <span className="w-2 h-2 rounded-full bg-bunq-accent inline-block" />
            Allocated: {totalAllocated.toFixed(0)} {currency}
          </span>
        </div>
      </div>

      {/* Bucket sliders 2-column grid */}
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        {buckets.map((b) => {
          const cat = b.bucket.category as BucketCategory;
          const color = CATEGORY_COLOR[cat] ?? "#6B7280";
          const icon = CATEGORY_ICON[cat] ?? "✨";
          const bg = CATEGORY_BG[cat] ?? "bg-white/10";
          const allocated = Number(b.bucket.allocated);
          const maxVal = Math.max(totalBudget, allocated * 1.5, 100);
          const pctOfBudget = totalBudget > 0 ? Math.round((allocated / totalBudget) * 100) : 0;

          return (
            <div key={b.bucket.id} className="card space-y-3">
              <div className="flex items-start justify-between">
                <span className={`w-8 h-8 rounded-lg ${bg} flex items-center justify-center text-base`}>
                  {icon}
                </span>
                <div className="text-lg font-bold text-white">
                  {currency === "EUR" ? "€" : currency}
                  {allocated.toFixed(0)}
                </div>
              </div>
              <div>
                <div className="text-sm font-medium text-white">{b.bucket.name}</div>
                <div className="text-xs text-white/40">{pctOfBudget}% of budget</div>
              </div>
              <input
                type="range"
                min="0"
                max={maxVal}
                step="5"
                defaultValue={allocated}
                disabled={busy}
                style={
                  {
                    "--range-color": color,
                    background: `linear-gradient(to right, ${color} 0%, ${color} ${(allocated / maxVal) * 100}%, rgba(255,255,255,0.12) ${(allocated / maxVal) * 100}%, rgba(255,255,255,0.12) 100%)`,
                  } as React.CSSProperties
                }
                onMouseUp={(e) =>
                  setAllocation(b.bucket.id, (e.target as HTMLInputElement).value)
                }
                onTouchEnd={(e) =>
                  setAllocation(b.bucket.id, (e.target as HTMLInputElement).value)
                }
                className="w-full"
              />
              <div className="flex justify-between text-[11px] text-white/30">
                <span>0</span>
                <span className="text-white/50">
                  {b.remaining} {currency} remaining
                </span>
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
