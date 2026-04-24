import { useMemo, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { transferBetweenBuckets, updateBucket } from "../api/trips";
import type { BucketSummary } from "../types";

interface Props {
  tripId: number;
  buckets: BucketSummary[];
  currency: string;
}

export default function BucketEditor({ tripId, buckets, currency }: Props) {
  const queryClient = useQueryClient();
  const [fromId, setFromId] = useState<number | null>(buckets[0]?.bucket.id ?? null);
  const [toId, setToId] = useState<number | null>(buckets[1]?.bucket.id ?? null);
  const [amount, setAmount] = useState<string>("20");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const byId = useMemo(() => {
    const map = new Map<number, BucketSummary>();
    for (const b of buckets) map.set(b.bucket.id, b);
    return map;
  }, [buckets]);

  const doTransfer = async () => {
    if (!fromId || !toId || fromId === toId) {
      setError("Pick two different buckets.");
      return;
    }
    if (!amount || Number(amount) <= 0) {
      setError("Amount must be positive.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await transferBetweenBuckets(tripId, fromId, toId, amount);
      await queryClient.invalidateQueries({ queryKey: ["trip", tripId, "dashboard"] });
    } catch {
      setError("Transfer failed — check the amount and try again.");
    } finally {
      setBusy(false);
    }
  };

  const setAllocation = async (bucketId: number, value: string) => {
    setError(null);
    try {
      await updateBucket(tripId, bucketId, { allocated: value });
      await queryClient.invalidateQueries({ queryKey: ["trip", tripId, "dashboard"] });
    } catch {
      setError("Could not update allocation.");
    }
  };

  return (
    <div className="card space-y-3">
      <div className="flex items-center justify-between">
        <h3 className="font-semibold">Tune buckets</h3>
      </div>
      <div className="grid md:grid-cols-4 gap-2">
        <select
          className="input"
          value={fromId ?? ""}
          onChange={(e) => setFromId(Number(e.target.value) || null)}
        >
          <option value="">from…</option>
          {buckets.map((b) => (
            <option key={b.bucket.id} value={b.bucket.id}>
              {b.bucket.name}
            </option>
          ))}
        </select>
        <select
          className="input"
          value={toId ?? ""}
          onChange={(e) => setToId(Number(e.target.value) || null)}
        >
          <option value="">to…</option>
          {buckets.map((b) => (
            <option key={b.bucket.id} value={b.bucket.id}>
              {b.bucket.name}
            </option>
          ))}
        </select>
        <input
          className="input"
          type="number"
          min="0"
          step="0.01"
          value={amount}
          onChange={(e) => setAmount(e.target.value)}
        />
        <button className="btn-primary" onClick={doTransfer} disabled={busy}>
          {busy ? "Moving…" : `Move ${currency}${amount}`}
        </button>
      </div>
      {error && <div className="text-xs text-bunq-danger">{error}</div>}
      <div className="border-t border-bunq-soft pt-3 grid md:grid-cols-2 gap-2">
        {buckets.map((b) => (
          <div key={b.bucket.id} className="flex items-center justify-between gap-2">
            <span className="text-sm">{b.bucket.name}</span>
            <input
              className="input w-24 text-right"
              type="number"
              defaultValue={b.bucket.allocated}
              onBlur={(e) => {
                const next = e.target.value;
                if (next !== b.bucket.allocated) void setAllocation(b.bucket.id, next);
              }}
            />
          </div>
        ))}
      </div>
    </div>
  );
}
