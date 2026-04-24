import { useQueryClient } from "@tanstack/react-query";
import { syncTransactions } from "../api/trips";
import type { Transaction } from "../types";

interface Props {
  tripId: number;
  currency: string;
  transactions: Transaction[];
}

const categoryEmoji: Record<string, string> = {
  food: "🍽",
  transport: "🚆",
  accommodation: "🏨",
  activities: "🎟",
  shopping: "🛍",
  emergency: "🩺",
  other: "✨",
};

export default function TransactionList({ tripId, transactions, currency }: Props) {
  const queryClient = useQueryClient();

  const sync = async (simulate: boolean) => {
    try {
      await syncTransactions(tripId, { simulate });
      queryClient.invalidateQueries({ queryKey: ["trip", tripId, "dashboard"] });
    } catch {
      // surfaced via the global error boundary in a real app
    }
  };

  return (
    <div className="card">
      <div className="flex items-center justify-between mb-3">
        <h3 className="font-semibold">Recent transactions</h3>
        <div className="flex gap-2">
          <button className="btn-ghost text-xs" onClick={() => sync(true)}>
            simulate spend
          </button>
          <button className="btn-primary text-xs" onClick={() => sync(false)}>
            sync bunq
          </button>
        </div>
      </div>
      {transactions.length === 0 ? (
        <div className="text-sm text-bunq/60">
          No transactions yet. Click <b>simulate spend</b> to generate a demo timeline, or{" "}
          <b>sync bunq</b> once you&rsquo;ve linked an account.
        </div>
      ) : (
        <ul className="divide-y divide-bunq-soft">
          {transactions.map((t) => {
            const amount = Number(t.amount);
            const outgoing = amount < 0;
            return (
              <li key={t.id} className="py-3 flex items-center gap-3">
                <span className="text-xl">{categoryEmoji[t.category] ?? "✨"}</span>
                <div className="flex-1 min-w-0">
                  <div className="text-sm font-medium truncate">
                    {t.merchant_name || t.description || "(no description)"}
                  </div>
                  <div className="text-xs text-bunq/60 flex flex-wrap gap-2">
                    <span>{new Date(t.occurred_at).toLocaleDateString()}</span>
                    <span className="chip">{t.category}</span>
                    {t.source !== "manual" && <span className="chip">{t.source}</span>}
                    {t.split_with && <span className="chip">split · {t.split_with}</span>}
                    {t.counterparty_iban_masked && (
                      <span className="text-xs text-bunq/50">{t.counterparty_iban_masked}</span>
                    )}
                  </div>
                </div>
                <div className={`text-sm font-semibold ${outgoing ? "text-bunq" : "text-bunq-accent"}`}>
                  {outgoing ? "-" : "+"}
                  {Math.abs(amount).toFixed(2)} {t.currency || currency}
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
