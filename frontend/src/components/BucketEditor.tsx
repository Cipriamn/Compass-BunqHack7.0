import { useEffect, useMemo, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { updateBucket } from "../api/trips";
import type { BucketCategory, BucketSummary } from "../types";
import { CategoryIcon } from "./Icon";

interface Props {
  tripId: number;
  buckets: BucketSummary[];
  currency: string;
  totalBudget: number;
}

const CATEGORY_COLOR: Record<BucketCategory, string> = {
  food: "#AAFF00",
  transport: "#438FFF",
  accommodation: "#40BF4A",
  activities: "#438FFF",
  shopping: "#9D50BB",
  emergency: "#FF3B30",
  other: "#6B7280",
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

/**
 * Redistribute allocations proportionally when one bucket changes.
 * The sum of all allocations stays equal to `total`.
 * Other buckets shrink/grow proportionally; last one absorbs integer drift.
 */
function redistribute(
  current: Record<number, number>,
  changedId: number,
  newValue: number,
  total: number,
  allIds: number[],
): Record<number, number> {
  const clamped = Math.max(0, Math.min(total, Math.round(newValue)));
  const others = allIds.filter((id) => id !== changedId);
  if (others.length === 0) return { ...current, [changedId]: clamped };

  const remaining = total - clamped;
  const othersSum = others.reduce((s, id) => s + (current[id] ?? 0), 0);

  const next: Record<number, number> = { ...current, [changedId]: clamped };

  if (othersSum <= 0) {
    // All others are 0 — spread remaining evenly; last one takes the rest.
    const per = Math.floor(remaining / others.length);
    let leftover = remaining;
    others.forEach((id, i) => {
      const val = i === others.length - 1 ? leftover : per;
      next[id] = val;
      leftover -= per;
    });
  } else {
    // Proportional: scale others to fill `remaining`.
    let assigned = 0;
    others.forEach((id, i) => {
      if (i < others.length - 1) {
        const val = Math.round(((current[id] ?? 0) / othersSum) * remaining);
        next[id] = val;
        assigned += val;
      } else {
        next[id] = Math.max(0, remaining - assigned);
      }
    });
  }

  return next;
}

export default function BucketEditor({ tripId, buckets, currency, totalBudget }: Props) {
  const queryClient = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const budget = totalBudget > 0
    ? totalBudget
    : buckets.reduce((s, b) => s + Number(b.bucket.allocated), 0);

  const allIds = useMemo(() => buckets.map((b) => b.bucket.id), [buckets]);

  const fromProps = () =>
    Object.fromEntries(buckets.map((b) => [b.bucket.id, Math.round(Number(b.bucket.allocated))]));

  const [allocations, setAllocations] = useState<Record<number, number>>(fromProps);
  // Ref so onMouseUp always reads the latest state without stale closure.
  const allocRef = useRef(allocations);

  // Re-sync when server state changes (e.g. after a save).
  useEffect(() => {
    const fresh = fromProps();
    setAllocations(fresh);
    allocRef.current = fresh;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [buckets]);

  const handleChange = (id: number, raw: number) => {
    setAllocations((curr) => {
      const next = redistribute(curr, id, raw, budget, allIds);
      allocRef.current = next;
      return next;
    });
  };

  const handleRelease = async () => {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      await Promise.all(
        allIds.map((id) =>
          updateBucket(tripId, id, { allocated: String(allocRef.current[id] ?? 0) }),
        ),
      );
      await queryClient.invalidateQueries({ queryKey: ["trip", tripId, "dashboard"] });
    } catch {
      setError("Could not save allocations.");
    } finally {
      setBusy(false);
    }
  };

  const totalAllocated = Object.values(allocations).reduce((a, b) => a + b, 0);

  return (
    <div className="space-y-4">
      <div className="text-[11px] font-semibold tracking-widest text-white/40 uppercase">
        Budget Allocation
      </div>

      {/* Total budget hero */}
      <div className="card bg-gradient-to-r from-bunq-soft to-bunq-surface-high">
        <div className="text-[11px] text-white/40 uppercase tracking-wide mb-1">Total Allocated</div>
        <div className="text-3xl font-bold text-white">
          {currency === "EUR" ? "€" : currency}{totalAllocated.toFixed(0)}
        </div>
        {budget > 0 && (
          <div className="mt-1 text-xs text-white/40">
            of {currency === "EUR" ? "€" : currency}{budget.toFixed(0)} budget
            {totalAllocated !== budget && (
              <span className="ml-2 text-bunq-amber">
                ({budget - totalAllocated > 0 ? "+" : ""}{(budget - totalAllocated).toFixed(0)} unallocated)
              </span>
            )}
          </div>
        )}
      </div>

      {/* Bucket sliders 2-column grid */}
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        {buckets.map((b) => {
          const id = b.bucket.id;
          const allocated = allocations[id] ?? Math.round(Number(b.bucket.allocated));
          const cat = b.bucket.category as BucketCategory;
          const color = CATEGORY_COLOR[cat] ?? "#6B7280";
          const bg = CATEGORY_BG[cat] ?? "bg-white/10";
          const pctOfBudget = budget > 0 ? Math.round((allocated / budget) * 100) : 0;
          const fillPct = budget > 0 ? (allocated / budget) * 100 : 0;

          return (
            <div key={id} className="card space-y-3">
              <div className="flex items-start justify-between">
                <span className={`w-8 h-8 rounded-lg ${bg} flex items-center justify-center`}>
                  <CategoryIcon category={cat} className="h-4 w-4" />
                </span>
                <div className="text-lg font-bold text-white">
                  {currency === "EUR" ? "€" : currency}{allocated}
                </div>
              </div>
              <div>
                <div className="text-sm font-medium text-white">{b.bucket.name}</div>
                <div className="text-xs text-white/40">{pctOfBudget}% of budget</div>
              </div>
              <input
                type="range"
                min="0"
                max={budget}
                step="1"
                value={allocated}
                disabled={busy}
                style={
                  {
                    "--range-color": color,
                    background: `linear-gradient(to right, ${color} 0%, ${color} ${fillPct}%, rgba(255,255,255,0.12) ${fillPct}%, rgba(255,255,255,0.12) 100%)`,
                  } as React.CSSProperties
                }
                onChange={(e) => handleChange(id, Number(e.target.value))}
                onMouseUp={handleRelease}
                onTouchEnd={handleRelease}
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
          Drag a slider to reallocate · other buckets adjust proportionally
        </div>
      </div>
    </div>
  );
}
