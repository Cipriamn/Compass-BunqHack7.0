import { useQueryClient } from "@tanstack/react-query";
import { deleteBucket } from "../api/trips";
import type { BucketSummary } from "../types";

interface Props {
  tripId: number;
  summary: BucketSummary;
  currency: string;
}

const iconByCategory: Record<string, string> = {
  food: "🍽",
  transport: "🚆",
  accommodation: "🏨",
  activities: "🎟",
  shopping: "🛍",
  emergency: "🩺",
  other: "✨",
};

export default function BudgetBucketCard({ tripId, summary, currency }: Props) {
  const queryClient = useQueryClient();
  const { bucket, spent, remaining, percent_spent } = summary;
  const percent = Math.min(100, Math.max(0, percent_spent));
  const alert = percent >= 80;

  const handleDelete = async () => {
    await deleteBucket(tripId, bucket.id);
    queryClient.invalidateQueries({ queryKey: ["trip", tripId, "dashboard"] });
  };

  return (
    <div className="card space-y-2 group relative">
      <button
        onClick={handleDelete}
        className="absolute top-2 right-2 opacity-0 group-hover:opacity-100 transition-opacity text-bunq/30 hover:text-bunq-danger text-xs px-1.5 py-0.5 rounded"
        title="Remove bucket"
      >
        ✕
      </button>
      <div className="flex items-center gap-2">
        <span className="text-xl">{iconByCategory[bucket.category] ?? "✨"}</span>
        <div>
          <div className="text-sm text-bunq/60">{bucket.name}</div>
          <div className="font-semibold">
            {remaining} <span className="text-xs text-bunq/60">{currency} left</span>
          </div>
        </div>
        <div className={`ml-auto text-xs ${alert ? "text-bunq-amber" : "text-bunq/60"}`}>
          {percent.toFixed(0)}% used
        </div>
      </div>
      <div className="h-2 bg-bunq-soft rounded-full overflow-hidden">
        <div
          className={`h-full rounded-full transition-all duration-500 ${
            alert ? "bg-bunq-amber" : "bg-bunq-accent"
          }`}
          style={{ width: `${percent}%` }}
        />
      </div>
      <div className="text-xs text-bunq/60">
        {spent} / {bucket.allocated} {currency}
      </div>
    </div>
  );
}
