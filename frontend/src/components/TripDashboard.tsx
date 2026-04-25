import { useEffect } from "react";
import { MapPin } from "lucide-react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { getDashboard, syncTransactions } from "../api/trips";
import { ApiError } from "../api/client";
import type { BucketCategory, TripDashboard as Dashboard, Transaction } from "../types";
import BucketEditor from "./BucketEditor";
import PlannedExpenses from "./PlannedExpenses";
import { useTripStore } from "../store/useTripStore";
import { CategoryIcon } from "./Icon";

interface Props {
  tripId: number;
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


export default function TripDashboard({ tripId }: Props) {
  const queryClient = useQueryClient();
  const openChat = useTripStore((s) => s.openChat);
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ["trip", tripId, "dashboard"],
    queryFn: () => getDashboard(tripId),
    retry: (_, err) => !(err instanceof ApiError && err.status === 404),
  });

  useEffect(() => {
    if (error instanceof ApiError && error.status === 404) {
      window.location.hash = "";
    }
  }, [error]);

  useEffect(() => {
    syncTransactions(tripId, { limit: 50 })
      .then(() => queryClient.invalidateQueries({ queryKey: ["trip", tripId, "dashboard"] }))
      .catch(() => {});
  }, [tripId, queryClient]);

  useEffect(() => {
    const scrollToSection = () => {
      if (window.location.hash.includes("section=finances")) {
        document.getElementById("finances-section")?.scrollIntoView({
          behavior: "smooth",
          block: "start",
        });
      }
    };
    scrollToSection();
    window.addEventListener("hashchange", scrollToSection);
    return () => window.removeEventListener("hashchange", scrollToSection);
  }, []);

  if (isLoading) {
    return (
      <div className="p-6 text-white/40 text-sm">Loading dashboard…</div>
    );
  }
  if (error || !data) {
    return (
      <div className="p-6">
        <div className="card text-bunq-danger text-sm">
          Could not load dashboard.{" "}
          <button className="underline" onClick={() => refetch()}>
            retry
          </button>
        </div>
      </div>
    );
  }

  const dashboard: Dashboard = data;
  const { trip, buckets } = dashboard;
  const activeBuckets = buckets;
  const hasBuckets = buckets.length > 0;

  return (
    <div className="p-6 space-y-6">
      {/* Trip header */}
      <div className="flex items-start justify-between">
        <div>
          <div className="text-2xl font-bold text-white">{trip.name}</div>
          <div className="text-sm text-white/40 mt-0.5">Budget Overview</div>
        </div>
        <div className="flex flex-wrap gap-1.5 justify-end">
          {trip.destination && (
            <span className="chip flex items-center gap-1">
              <MapPin className="h-3 w-3" aria-hidden /> {trip.destination}
            </span>
          )}
          {trip.start_date && trip.end_date && (
            <span className="chip">{trip.start_date} → {trip.end_date}</span>
          )}
        </div>
      </div>

      {/* Alerts */}
      {dashboard.alerts.length > 0 && (
        <div className="card bg-bunq-amber/10 border-bunq-amber/30 space-y-1">
          <div className="flex items-center justify-between">
            <div className="font-semibold text-bunq-amber text-sm">Heads up</div>
            <button
              type="button"
              onClick={openChat}
              className="text-xs text-bunq-amber/80 hover:text-bunq-amber underline underline-offset-2 transition-colors"
            >
              Suggest rebalancing →
            </button>
          </div>
          <ul className="list-disc list-inside text-sm text-white/70">
            {dashboard.alerts.map((a) => (
              <li key={a}>{a}</li>
            ))}
          </ul>
        </div>
      )}

      {/* Stats row */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
        <StatCard label="Total budget" value={`${trip.total_budget ?? "—"} ${trip.currency}`} accent />
        <StatCard label="Spent" value={`${dashboard.total_spent} ${trip.currency}`} />
        <StatCard
          label="Remaining"
          value={`${dashboard.total_remaining} ${trip.currency}`}
          sub={Number(dashboard.unallocated) > 0.01 ? `${dashboard.unallocated} unallocated` : undefined}
        />
        <StatCard
          label="Daily safe spend"
          value={dashboard.daily_safe_spend ? `${dashboard.daily_safe_spend} ${trip.currency}` : "—"}
        />
      </div>

      {/* Two-column: envelopes + side info */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Envelopes */}
        <div className="lg:col-span-2 space-y-4">
          {hasBuckets ? (
            <div className="card space-y-4">
              <div className="text-[11px] font-semibold tracking-widest text-white/40 uppercase">
                Envelopes
              </div>
              {activeBuckets.map((b) => {
                const cat = b.bucket.category;
                const pct = Math.min(100, Math.max(0, b.percent_spent));
                const color = CATEGORY_COLOR[cat] ?? "#6B7280";
                const bg = CATEGORY_BG[cat] ?? "bg-white/10";
                const alert = pct >= 80;
                return (
                  <div key={b.bucket.id} className="space-y-1.5">
                    <div className="flex items-center justify-between text-sm">
                      <div className="flex items-center gap-2">
                        <span className={`w-7 h-7 rounded-lg ${bg} flex items-center justify-center`}>
                          <CategoryIcon category={cat} className="h-4 w-4" />
                        </span>
                        <span className="font-medium text-white">{b.bucket.name}</span>
                      </div>
                      <div className="flex items-center gap-3 text-xs text-white/50">
                        <span>
                          {b.spent} / {b.bucket.allocated} {trip.currency}
                        </span>
                        <span
                          className={`font-semibold ${alert ? "text-bunq-danger" : "text-white/60"}`}
                        >
                          {pct.toFixed(0)}% Used
                        </span>
                      </div>
                    </div>
                    <div className="h-1.5 bg-white/[0.08] rounded-full overflow-hidden">
                      <div
                        className="h-full rounded-full transition-all duration-500"
                        style={{ width: `${pct}%`, backgroundColor: color }}
                      />
                    </div>
                  </div>
                );
              })}
            </div>
          ) : (
            <div className="card text-sm text-white/40">
              Once the agent has enough info, budget envelopes will appear here.
            </div>
          )}

          {/* Recent transactions */}
          <RecentTransactions
            transactions={dashboard.recent_transactions}
            currency={trip.currency}
          />
        </div>

        {/* Side panel */}
        <div className="space-y-4">
          {/* Trip summary card */}
          <div
            className={`rounded-xl overflow-hidden border border-white/[0.08] bg-gradient-to-br ${tripGradient(trip.destination)} p-4 min-h-[160px] flex flex-col justify-between`}
          >
            <div className="text-white font-semibold">{trip.destination ?? trip.name}</div>
            {dashboard.days_left != null && (
              <div className="text-xs text-white/60">
                Day{" "}
                {Math.max(
                  1,
                  (trip.start_date
                    ? Math.floor(
                        (Date.now() - new Date(trip.start_date).getTime()) /
                          (1000 * 60 * 60 * 24)
                      ) + 1
                    : 1)
                )}{" "}
                of {tripDuration(trip)}
              </div>
            )}
          </div>

          {/* Meta chips */}
          <div className="card space-y-2 text-sm">
            <div className="flex justify-between text-white/50">
              <span>Style</span>
              <span className="text-white capitalize">{trip.spending_style}</span>
            </div>
            <div className="flex justify-between text-white/50">
              <span>Travellers</span>
              <span className="text-white">{trip.companions}</span>
            </div>
            <div className="flex justify-between text-white/50">
              <span>Buffer</span>
              <span className="text-white">{trip.emergency_buffer_pct}%</span>
            </div>
            {dashboard.days_left != null && (
              <div className="flex justify-between text-white/50">
                <span>Days left</span>
                <span className="text-white">{dashboard.days_left}</span>
              </div>
            )}
          </div>
        </div>
      </div>

      <div id="finances-section" className="space-y-6">
        {/* Budget editor */}
        {hasBuckets && (
          <BucketEditor
            tripId={tripId}
            buckets={activeBuckets}
            currency={trip.currency}
            totalBudget={trip.total_budget ? Number(trip.total_budget) : 0}
            totalSpent={Number(dashboard.total_spent)}
          />
        )}

        {/* Planned expenses */}
        <PlannedExpenses
          tripId={tripId}
          expenses={dashboard.planned_expenses}
          currency={trip.currency}
        />
      </div>
    </div>
  );
}

function StatCard({
  label,
  value,
  accent,
  sub,
}: {
  label: string;
  value: string;
  accent?: boolean;
  sub?: string;
}) {
  return (
    <div className="rounded-xl bg-bunq-soft border border-white/[0.08] p-3">
      <div className="text-[11px] text-white/40 uppercase tracking-wide">{label}</div>
      <div className={`text-base font-bold mt-0.5 ${accent ? "text-bunq-accent" : "text-white"}`}>
        {value}
      </div>
      {sub && <div className="text-[10px] text-white/30 mt-0.5">{sub}</div>}
    </div>
  );
}

function RecentTransactions({
  transactions,
  currency,
}: {
  transactions: Transaction[];
  currency: string;
}) {
  if (transactions.length === 0) return null;
  return (
    <div className="card space-y-3">
      <div className="text-[11px] font-semibold tracking-widest text-white/40 uppercase">
        Recent Transactions
      </div>
      {transactions.slice(0, 6).map((tx) => {
        const cat = tx.category as BucketCategory;
        const bg = CATEGORY_BG[cat] ?? "bg-white/10";
        const isNeg = Number(tx.amount) < 0;
        return (
          <div key={tx.id} className="flex items-center gap-3">
            <span className={`w-8 h-8 rounded-lg ${bg} flex items-center justify-center flex-shrink-0`}>
              <CategoryIcon category={cat} className="h-4 w-4" />
            </span>
            <div className="flex-1 min-w-0">
              <div className="text-sm text-white truncate">
                {tx.merchant_name ?? tx.description ?? "Transaction"}
              </div>
              <div className="text-[11px] text-white/40 capitalize">
                {tx.category} · {formatRelative(tx.occurred_at)}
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
  );
}

function formatRelative(dateStr: string): string {
  const d = new Date(dateStr);
  const now = Date.now();
  const diff = now - d.getTime();
  const days = Math.floor(diff / (1000 * 60 * 60 * 24));
  if (days === 0) return "Today";
  if (days === 1) return "Yesterday";
  return `${days}d ago`;
}

function tripGradient(destination: string | null): string {
  if (!destination) return "from-zinc-900 to-zinc-800";
  const key = destination.toLowerCase();
  const map: Record<string, string> = {
    tokyo: "from-purple-900 via-pink-900 to-orange-900",
    paris: "from-blue-900 via-indigo-900 to-purple-900",
    barcelona: "from-orange-900 via-red-900 to-pink-900",
    berlin: "from-zinc-900 via-slate-800 to-zinc-900",
    amsterdam: "from-teal-900 via-cyan-900 to-blue-900",
    "new york": "from-slate-900 via-zinc-800 to-slate-900",
    london: "from-stone-900 via-gray-800 to-stone-900",
  };
  for (const [k, v] of Object.entries(map)) {
    if (key.includes(k)) return v;
  }
  return "from-indigo-900 via-purple-900 to-zinc-900";
}

function tripDuration(trip: { start_date: string | null; end_date: string | null }): number {
  if (!trip.start_date || !trip.end_date) return 0;
  const diff =
    new Date(trip.end_date).getTime() - new Date(trip.start_date).getTime();
  return Math.ceil(diff / (1000 * 60 * 60 * 24));
}
