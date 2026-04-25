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

const categoryBg: Record<string, string> = {
  food: "bg-bunq-accent/20",
  transport: "bg-bunq-blue/20",
  accommodation: "bg-bunq-green/20",
  activities: "bg-bunq-blue/20",
  shopping: "bg-bunq-purple/20",
  emergency: "bg-bunq-danger/20",
  other: "bg-white/10",
};

export default function TransactionList({ transactions, currency }: Props) {
  return (
    <div className="card">
      <div className="text-[11px] font-semibold tracking-widest text-white/40 uppercase mb-3">
        All Transactions
      </div>
      {transactions.length === 0 ? (
        <div className="text-sm text-white/30">
          No transactions yet — they'll appear here as you spend.
        </div>
      ) : (
        <ul className="divide-y divide-white/[0.06]">
          {transactions.map((t) => {
            const amount = Number(t.amount);
            const outgoing = amount < 0;
            const bg = categoryBg[t.category] ?? "bg-white/10";
            return (
              <li key={t.id} className="py-3 flex items-center gap-3">
                <span
                  className={`w-9 h-9 rounded-lg ${bg} flex items-center justify-center text-base flex-shrink-0`}
                >
                  {categoryEmoji[t.category] ?? "✨"}
                </span>
                <div className="flex-1 min-w-0">
                  <div className="text-sm font-medium text-white truncate">
                    {t.merchant_name || t.description || "(no description)"}
                  </div>
                  <div className="text-xs text-white/40 flex flex-wrap gap-2 mt-0.5">
                    <span>{new Date(t.occurred_at).toLocaleDateString()}</span>
                    <span className="chip">{t.category}</span>
                    {t.split_with && <span className="chip">split · {t.split_with}</span>}
                    {t.counterparty_iban_masked && (
                      <span className="text-xs text-white/30">{t.counterparty_iban_masked}</span>
                    )}
                  </div>
                </div>
                <div
                  className={`text-sm font-semibold flex-shrink-0 ${
                    outgoing ? "text-white" : "text-bunq-green"
                  }`}
                >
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
