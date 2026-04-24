import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { addPlannedExpense, deletePlannedExpense } from "../api/trips";
import type { BucketCategory, PlannedExpense } from "../types";

interface Props {
  tripId: number;
  expenses: PlannedExpense[];
  currency: string;
}

const categories: BucketCategory[] = [
  "food",
  "transport",
  "accommodation",
  "activities",
  "shopping",
  "emergency",
  "other",
];

export default function PlannedExpenses({ tripId, expenses, currency }: Props) {
  const queryClient = useQueryClient();
  const [title, setTitle] = useState("");
  const [amount, setAmount] = useState("");
  const [category, setCategory] = useState<BucketCategory>("activities");
  const [busy, setBusy] = useState(false);

  const submit = async () => {
    if (!title.trim() || !amount) return;
    setBusy(true);
    try {
      await addPlannedExpense(tripId, {
        title,
        amount: amount as unknown as string,
        currency,
        category,
        is_paid: false,
      });
      setTitle("");
      setAmount("");
      queryClient.invalidateQueries({ queryKey: ["trip", tripId, "dashboard"] });
    } finally {
      setBusy(false);
    }
  };

  const remove = async (id: number) => {
    await deletePlannedExpense(tripId, id);
    queryClient.invalidateQueries({ queryKey: ["trip", tripId, "dashboard"] });
  };

  return (
    <div className="card">
      <h3 className="font-semibold mb-3">Planned expenses</h3>
      <div className="grid grid-cols-1 md:grid-cols-[1fr_120px_160px_auto] gap-2 mb-3">
        <input
          className="input"
          placeholder="Museum ticket"
          value={title}
          onChange={(e) => setTitle(e.target.value)}
        />
        <input
          className="input"
          type="number"
          placeholder="25"
          value={amount}
          onChange={(e) => setAmount(e.target.value)}
        />
        <select
          className="input"
          value={category}
          onChange={(e) => setCategory(e.target.value as BucketCategory)}
        >
          {categories.map((c) => (
            <option key={c} value={c}>
              {c}
            </option>
          ))}
        </select>
        <button className="btn-primary" onClick={submit} disabled={busy}>
          Add
        </button>
      </div>
      {expenses.length === 0 ? (
        <div className="text-sm text-bunq/60">
          Track tickets, tours and special dinners here so they show up on the dashboard.
        </div>
      ) : (
        <ul className="divide-y divide-bunq-soft">
          {expenses.map((e) => (
            <li key={e.id} className="py-2 flex items-center justify-between gap-2">
              <div>
                <div className="text-sm font-medium">{e.title}</div>
                <div className="text-xs text-bunq/60 flex gap-2">
                  <span className="chip">{e.category}</span>
                  {e.is_paid && <span className="chip text-bunq-accent">paid</span>}
                </div>
              </div>
              <div className="flex items-center gap-3">
                <div className="text-sm font-semibold">
                  {Number(e.amount).toFixed(2)} {e.currency}
                </div>
                <button
                  className="text-xs text-bunq/60 hover:text-bunq-danger"
                  onClick={() => remove(e.id)}
                >
                  remove
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
