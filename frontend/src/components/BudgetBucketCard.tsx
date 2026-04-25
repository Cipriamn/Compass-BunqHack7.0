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

const CATEGORY_BG: Record<BucketCategory, string> = {
  food: "bg-bunq-accent/20",
  transport: "bg-bunq-blue/20",
  accommodation: "bg-bunq-green/20",
  activities: "bg-bunq-blue/20",
  shopping: "bg-bunq-purple/20",
  emergency: "bg-bunq-danger/20",
  other: "bg-white/10",
};


export default function BudgetBucketCard({ tripId, summary, currency }: Props) {
  const queryClient = useQueryClient();
  const { bucket, spent, remaining, percent_spent } = summary;
  const cat = bucket.category as BucketCategory;
  const percent = Math.min(100, Math.max(0, percent_spent));
  const alert = percent >= 80;
  const color = CATEGORY_COLOR[cat] ?? "#6B7280";
  const bg = CATEGORY_BG[cat] ?? "bg-white/10";

  const handleDelete = async () => {
    await deleteBucket(tripId, bucket.id);
    queryClient.invalidateQueries({ queryKey: ["trip", tripId, "dashboard"] });
  };

  return (
    <div className="card space-y-2 group relative">
      <button
        onClick={handleDelete}
        className="absolute top-2 right-2 opacity-0 group-hover:opacity-100 transition-opacity text-white/20 hover:text-bunq-danger p-1 rounded"
        title="Remove bucket"
      >
        <X className="h-3 w-3" aria-hidden />
      </button>
      <div className="flex items-center gap-2">
        <span className={`w-9 h-9 rounded-lg ${bg} flex items-center justify-center`}>
          <CategoryIcon category={cat} className="h-5 w-5" />
        </span>
        <div className="flex-1 min-w-0">
          <div className="text-xs text-white/40">{bucket.name}</div>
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
