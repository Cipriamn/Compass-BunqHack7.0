import { X } from "lucide-react";
import { useQueryClient } from "@tanstack/react-query";
import { deleteBucket } from "../api/trips";
import type { BucketCategory, BucketSummary } from "../types";
import { CategoryIcon } from "./Icon";
import RevealCard from "./RevealCard";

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

// Categories whose accent color is light enough that dark text reads better.
const DARK_TEXT_ON_ACCENT: Record<BucketCategory, boolean> = {
  food: true,
  transport: false,
  accommodation: true,
  activities: false,
  shopping: false,
  emergency: false,
  other: false,
};

export default function BudgetBucketCard({ tripId, summary, currency }: Props) {
  const queryClient = useQueryClient();
  const { bucket, spent, remaining, percent_spent } = summary;
  const cat = bucket.category as BucketCategory;
  const percent = Math.min(100, Math.max(0, percent_spent));
  const alert = percent >= 80;
  const color = CATEGORY_COLOR[cat] ?? "#6B7280";
  const darkText = DARK_TEXT_ON_ACCENT[cat] ?? false;

  const handleDelete = async () => {
    await deleteBucket(tripId, bucket.id);
    queryClient.invalidateQueries({ queryKey: ["trip", tripId, "dashboard"] });
  };

  // ----- BASE BODY (default dark style) -----
  const base = (
    <div className="bg-[rgba(28,28,30,0.78)] p-6 space-y-3 h-full backdrop-blur-md">
      <div className="flex items-center gap-3">
        <span
          className="w-9 h-9 rounded-xl flex items-center justify-center flex-shrink-0"
          style={{ backgroundColor: `${color}26` }}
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

  // ----- OVERLAY BODY (accented, shown on hover) -----
  const fg = darkText ? "rgba(0,0,0,0.92)" : "rgba(255,255,255,0.96)";
  const fgMuted = darkText ? "rgba(0,0,0,0.62)" : "rgba(255,255,255,0.78)";
  const fgFaint = darkText ? "rgba(0,0,0,0.45)" : "rgba(255,255,255,0.6)";
  const trackBg = darkText ? "rgba(0,0,0,0.18)" : "rgba(255,255,255,0.22)";
  const trackFill = darkText ? "rgba(0,0,0,0.7)" : "rgba(255,255,255,0.92)";

  const overlay = (
    <div
      className="p-6 space-y-3 h-full relative"
      style={{ backgroundColor: color, color: fg }}
    >
      <button
        onClick={handleDelete}
        className="absolute top-3 right-3 p-1 rounded-lg hover:bg-black/10 transition-colors"
        title="Remove bucket"
        aria-label="Remove bucket"
        style={{ color: fg }}
      >
        <X className="h-4 w-4" aria-hidden />
      </button>
      <div className="flex items-center gap-3">
        <span
          className="w-9 h-9 rounded-xl flex items-center justify-center flex-shrink-0"
          style={{ backgroundColor: darkText ? "rgba(0,0,0,0.12)" : "rgba(0,0,0,0.2)" }}
        >
          <CategoryIcon category={cat} className="h-5 w-5" />
        </span>
        <div className="flex-1 min-w-0">
          <div className="text-xs truncate" style={{ color: fgMuted }}>
            {bucket.name}
          </div>
          <div className="font-semibold">
            {remaining}{" "}
            <span className="text-xs font-normal" style={{ color: fgMuted }}>
              {currency} left
            </span>
          </div>
        </div>
        <div className="text-xs font-semibold pr-7">{percent.toFixed(0)}%</div>
      </div>
      <div
        className="h-1.5 rounded-full overflow-hidden"
        style={{ backgroundColor: trackBg }}
      >
        <div
          className="h-full rounded-full transition-all duration-500"
          style={{ width: `${percent}%`, backgroundColor: trackFill }}
        />
      </div>
      <div className="text-xs" style={{ color: fgFaint }}>
        {spent} / {bucket.allocated} {currency}
      </div>
    </div>
  );

  return <RevealCard base={base} overlay={overlay} accentColor={color} />;
}
