import { X } from "lucide-react";
import { useQueryClient } from "@tanstack/react-query";
import { deleteBucket } from "../api/trips";
import type { BucketCategory, BucketSummary } from "../types";
import { CategoryIcon } from "./Icon";

interface Props {
  tripId: number;
  summary: BucketSummary;
  currency: string;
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

export default function BudgetBucketCard({ tripId, summary, currency }: Props) {
  const queryClient = useQueryClient();
  const { bucket, spent, remaining, percent_spent } = summary;
  const cat = bucket.category as BucketCategory;
  const percent = Math.min(100, Math.max(0, percent_spent));
  const alert = percent >= 80;
  const color = CATEGORY_COLOR[cat] ?? "#6B7280";

  const handleDelete = async () => {
    await deleteBucket(tripId, bucket.id);
    queryClient.invalidateQueries({ queryKey: ["trip", tripId, "dashboard"] });
  };

  return (
    <div className="relative rounded-3xl bg-[rgba(28,28,30,0.78)] p-6 space-y-3 h-full backdrop-blur-md">
      <button
        onClick={handleDelete}
        className="absolute top-3 right-3 p-1 rounded-lg text-white/40 hover:text-white hover:bg-white/[0.06] transition-colors"
        title="Remove bucket"
        aria-label="Remove bucket"
      >
        <X className="h-4 w-4" aria-hidden />
      </button>

      <div className="flex items-center gap-3 pr-7">
        <span
          className="w-10 h-10 rounded-xl flex items-center justify-center flex-shrink-0"
          style={{ backgroundColor: `${color}26`, color }}
        >
          <CategoryIcon category={cat} className="h-5 w-5" />
        </span>
        <div className="flex-1 min-w-0">
          <div className="text-xs text-white/40 truncate">{bucket.name}</div>
          <div className="font-semibold text-white">
            {remaining}{" "}
            <span className="text-xs text-white/40 font-normal">{currency} left</span>
          </div>
        </div>
        <div className={`text-xs font-semibold ${alert ? "text-bunq-danger" : "text-white/50"}`}>
          {percent.toFixed(0)}%
        </div>
      </div>

      <div className="h-1.5 bg-white/[0.08] rounded-full overflow-hidden">
        <div
          className="h-full rounded-full transition-all duration-500"
          style={{ width: `${percent}%`, backgroundColor: color }}
        />
      </div>

      <div className="text-xs text-white/30">
        {spent} / {bucket.allocated} {currency}
      </div>
    </div>
  );
}
