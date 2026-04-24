import type { BucketSummary } from "../types";

interface Props {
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

export default function BudgetBucketCard({ summary, currency }: Props) {
  const { bucket, spent, remaining, percent_spent } = summary;
  const percent = Math.min(100, Math.max(0, percent_spent));
  const alert = percent >= 80;
  return (
    <div className="card space-y-2">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <span className="text-xl">{iconByCategory[bucket.category] ?? "✨"}</span>
          <div>
            <div className="text-sm text-bunq/60">{bucket.name}</div>
            <div className="font-semibold">
              {remaining} <span className="text-xs text-bunq/60">{currency} left</span>
            </div>
          </div>
        </div>
        <div className={`text-xs ${alert ? "text-bunq-amber" : "text-bunq/60"}`}>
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
