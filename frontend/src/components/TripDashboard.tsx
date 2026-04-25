import { useEffect, useState } from "react";
import { MapPin, X } from "lucide-react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { getDashboard, syncTransactions } from "../api/trips";
import { ApiError } from "../api/client";
import type { TripDashboard as Dashboard } from "../types";
import BucketEditor from "./BucketEditor";
import BudgetBucketCard from "./BudgetBucketCard";
import BunqTravelFeatures from "./BunqTravelFeatures";
import LiveTransactionFeed from "./LiveTransactionFeed";
import { useTripStore } from "../store/useTripStore";

interface Props {
  tripId: number;
}


export default function TripDashboard({ tripId }: Props) {
  const queryClient = useQueryClient();
  const openChat = useTripStore((s) => s.openChat);
  const setPendingChatMessage = useTripStore((s) => s.setPendingChatMessage);
  const [alertsDismissed, setAlertsDismissed] = useState(false);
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
  // When the bucket grid is short (≤ 4 buckets = at most 2 rows) the side
  // panel column ends up taller than the feed needs vertically, so the feed
  // looks awkwardly squeezed. Pull it out into a full-width row below the
  // grid where it can stretch horizontally instead.
  const stackTransactions = activeBuckets.length > 0 && activeBuckets.length <= 4;

  return (
    <div className="p-6 space-y-6">
      {/* Trip header */}
      <div className="flex items-center justify-between gap-4">
        <div>
          <div className="text-2xl font-bold text-white leading-tight">{trip.name}</div>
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

      {/* Alerts — dismissible amber banner with a one-click rebalance ask */}
      {dashboard.alerts.length > 0 && !alertsDismissed && (
        <div className="card bg-bunq-amber/10 border-bunq-amber/30 space-y-1">
          <div className="flex items-center justify-between">
            <div className="font-semibold text-bunq-amber text-sm">Heads up</div>
            <div className="flex items-center gap-3">
              <button
                type="button"
                onClick={() => {
                  setPendingChatMessage("suggest rebalance");
                  openChat();
                }}
                className="text-xs text-bunq-amber/80 hover:text-bunq-amber underline underline-offset-2 transition-colors"
              >
                Suggest rebalancing →
              </button>
              <button
                type="button"
                onClick={() => setAlertsDismissed(true)}
                className="text-white/30 hover:text-white/70 transition-colors"
                aria-label="Dismiss"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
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
        />
        <StatCard
          label="Unallocated"
          value={
            Number(dashboard.unallocated) > 0.01
              ? `${dashboard.unallocated} ${trip.currency}`
              : "—"
          }
          sub={
            Number(dashboard.unallocated) > 0.01
              ? "not yet in a bucket"
              : undefined
          }
        />
      </div>

      {/* Two-column: envelopes + side info */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Envelopes — bucket cards with hover-reveal accent overlay */}
        <div className="lg:col-span-2 space-y-4">
          {hasBuckets ? (
            <div className="space-y-3">
              <div className="text-[11px] font-semibold tracking-widest text-white/40 uppercase px-1">
                Envelopes
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                {activeBuckets.map((b) => (
                  <BudgetBucketCard
                    key={b.bucket.id}
                    tripId={tripId}
                    summary={b}
                    currency={trip.currency}
                  />
                ))}
              </div>
            </div>
          ) : (
            <div className="card text-sm text-white/40">
              Once the agent has enough info, budget envelopes will appear here.
            </div>
          )}
        </div>

        {/* Side panel — flex column so the live transaction feed can fill
            whatever vertical space the bucket grid leaves on the left. */}
        <div className="flex flex-col gap-4 min-h-0">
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

          {/* Live transaction feed — kept as its own card so the meta chips
              above remain a tight glance-able panel. Only rendered here
              when there are enough envelopes to make a tall side panel;
              otherwise it moves to a full-width row below the grid. */}
          {!stackTransactions && (
            <LiveTransactionFeed
              tripId={tripId}
              recentTransactions={dashboard.recent_transactions}
              currency={trip.currency}
            />
          )}
        </div>
      </div>

      {/* Few envelopes → feed stretches horizontally across the full width
          below the grid so it doesn't sit awkwardly in a short side panel. */}
      {stackTransactions && (
        <LiveTransactionFeed
          tripId={tripId}
          recentTransactions={dashboard.recent_transactions}
          currency={trip.currency}
        />
      )}

      <BunqTravelFeatures />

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
  // All cards share the same neutral grey surface; only the value text on
  // the "active" card pops in purple to mark it as the highlighted stat.
  const wrapper =
    "rounded-xl border border-white/[0.06] bg-white/[0.04] p-3 backdrop-blur-md";
  const valueClass = `text-base font-bold mt-0.5 ${accent ? "text-white" : "text-white/85"}`;

  return (
    <div className={wrapper}>
      <div className="text-[11px] text-white/40 uppercase tracking-wide">{label}</div>
      <div className={valueClass}>{value}</div>
      {sub && <div className="text-[10px] text-white/30 mt-0.5">{sub}</div>}
    </div>
  );
}


function tripGradient(destination: string | null): string {
  if (!destination) return "from-zinc-900 to-zinc-800";
  const key = destination.toLowerCase();
  const map: Record<string, string> = {
    tokyo: "from-purple-900 via-violet-900 to-zinc-900",
    paris: "from-indigo-900 via-purple-900 to-zinc-900",
    barcelona: "from-violet-900 via-purple-800 to-zinc-900",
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
