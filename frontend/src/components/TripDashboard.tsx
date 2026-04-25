import { useEffect } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { getDashboard, syncTransactions } from "../api/trips";
import { ApiError } from "../api/client";
import type { TripDashboard as Dashboard } from "../types";
import BudgetBucketCard from "./BudgetBucketCard";
import BucketEditor from "./BucketEditor";
import PlannedExpenses from "./PlannedExpenses";
import TransactionList from "./TransactionList";

interface Props {
  tripId: number;
}

export default function TripDashboard({ tripId }: Props) {
  const queryClient = useQueryClient();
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

  // Auto-sync bunq transactions on mount (idempotent — deduplicates on bunq_payment_id).
  useEffect(() => {
    syncTransactions(tripId, { limit: 50 })
      .then(() => queryClient.invalidateQueries({ queryKey: ["trip", tripId, "dashboard"] }))
      .catch(() => {});
  }, [tripId, queryClient]);

  if (isLoading) {
    return <div className="card">Loading dashboard…</div>;
  }
  if (error || !data) {
    return (
      <div className="card text-bunq-danger">
        Could not load dashboard.{" "}
        <button className="underline" onClick={() => refetch()}>
          retry
        </button>
      </div>
    );
  }

  const dashboard: Dashboard = data;
  const { trip, buckets } = dashboard;
  // Only show buckets that have a non-zero allocation — filters agent-memory orphans.
  const activeBuckets = buckets.filter((b) => Number(b.bucket.allocated) > 0);
  const hasBuckets = activeBuckets.length > 0;

  return (
    <div className="space-y-6">
      <TripHeader dashboard={dashboard} />
      {dashboard.alerts.length > 0 && (
        <div className="card bg-bunq-amber/10 border-bunq-amber/40 space-y-1">
          <div className="font-semibold text-bunq-amber">Heads up</div>
          <ul className="list-disc list-inside text-sm">
            {dashboard.alerts.map((a) => (
              <li key={a}>{a}</li>
            ))}
          </ul>
        </div>
      )}
      {hasBuckets ? (
        <>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
            {activeBuckets.map((b) => (
              <BudgetBucketCard key={b.bucket.id} tripId={tripId} summary={b} currency={trip.currency} />
            ))}
          </div>
          <BucketEditor tripId={tripId} buckets={activeBuckets} currency={trip.currency} />
        </>
      ) : (
        <div className="card text-sm text-bunq/70">
          Once the agent has enough info, buckets will appear here. You can also ask the agent
          to propose them directly.
        </div>
      )}
      <TransactionList
        tripId={tripId}
        transactions={dashboard.recent_transactions}
        currency={trip.currency}
      />
      <PlannedExpenses
        tripId={tripId}
        expenses={dashboard.planned_expenses}
        currency={trip.currency}
      />
    </div>
  );
}

function TripHeader({ dashboard }: { dashboard: Dashboard }) {
  const { trip, total_spent, total_remaining, days_left, daily_safe_spend } = dashboard;
  return (
    <div className="card space-y-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="text-xs text-bunq/60">Trip</div>
          <div className="text-2xl font-semibold">{trip.name}</div>
          <div className="text-sm text-bunq/70 flex flex-wrap gap-2 mt-1">
            {trip.destination && <span className="chip">📍 {trip.destination}</span>}
            {trip.start_date && trip.end_date && (
              <span className="chip">
                {trip.start_date} → {trip.end_date}
              </span>
            )}
            <span className="chip">{trip.spending_style}</span>
            <span className="chip">
              {trip.companions} {trip.companions === 1 ? "traveller" : "travellers"}
            </span>
          </div>
        </div>
        <div className="text-right">
          <div className="text-xs text-bunq/60">Total budget</div>
          <div className="text-2xl font-semibold">
            {trip.total_budget ?? "—"} {trip.currency}
          </div>
        </div>
      </div>
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        <MetricCard label="Spent" value={`${total_spent} ${trip.currency}`} />
        <MetricCard label="Remaining" value={`${total_remaining} ${trip.currency}`} accent />
        <MetricCard label="Days left" value={days_left != null ? String(days_left) : "—"} />
        <MetricCard
          label="Daily safe spend"
          value={daily_safe_spend ? `${daily_safe_spend} ${trip.currency}` : "—"}
        />
      </div>
    </div>
  );
}

function MetricCard({
  label,
  value,
  accent = false,
}: {
  label: string;
  value: string;
  accent?: boolean;
}) {
  return (
    <div className="rounded-xl bg-bunq-soft p-3">
      <div className="text-xs text-bunq/60">{label}</div>
      <div className={`text-lg font-semibold ${accent ? "text-bunq-accent" : ""}`}>{value}</div>
    </div>
  );
}
