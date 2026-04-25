import { apiDelete, apiGet, apiPatch, apiPost } from "./client";
import type {
  Bucket,
  LocationDetect,
  PlannedExpense,
  Transaction,
  Trip,
  TripDashboard,
} from "../types";

export function listTrips() {
  return apiGet<Trip[]>("/api/trips");
}

export function createTrip(payload: Partial<Trip>) {
  return apiPost<Trip>("/api/trips", payload);
}

export function updateTrip(tripId: number, payload: Partial<Trip>) {
  return apiPatch<Trip>(`/api/trips/${tripId}`, payload);
}

export function deleteTrip(tripId: number) {
  return apiDelete(`/api/trips/${tripId}`);
}

export function getDashboard(tripId: number) {
  return apiGet<TripDashboard>(`/api/trips/${tripId}/dashboard`);
}

export function listBuckets(tripId: number) {
  return apiGet<Bucket[]>(`/api/trips/${tripId}/buckets`);
}

export function buildBuckets(
  tripId: number,
  allocations?: Array<{ category: string; allocated: string; name?: string }>,
) {
  return apiPost<Bucket[]>(`/api/trips/${tripId}/buckets`, {
    allocations: allocations ?? null,
  });
}

export function updateBucket(tripId: number, bucketId: number, patch: Partial<Bucket>) {
  return apiPatch<Bucket>(`/api/trips/${tripId}/buckets/${bucketId}`, patch);
}

export function deleteBucket(tripId: number, bucketId: number) {
  return apiDelete(`/api/trips/${tripId}/buckets/${bucketId}`);
}

export function transferBetweenBuckets(
  tripId: number,
  fromBucketId: number,
  toBucketId: number,
  amount: string,
) {
  return apiPost<Bucket[]>(`/api/trips/${tripId}/buckets/transfer`, {
    from_bucket_id: fromBucketId,
    to_bucket_id: toBucketId,
    amount,
  });
}

export function listPlannedExpenses(tripId: number) {
  return apiGet<PlannedExpense[]>(`/api/trips/${tripId}/planned_expenses`);
}

export function addPlannedExpense(tripId: number, payload: Partial<PlannedExpense>) {
  return apiPost<PlannedExpense>(`/api/trips/${tripId}/planned_expenses`, payload);
}

export function deletePlannedExpense(tripId: number, expenseId: number) {
  return apiDelete(`/api/trips/${tripId}/planned_expenses/${expenseId}`);
}

export function listTransactions(tripId: number) {
  return apiGet<Transaction[]>(`/api/trips/${tripId}/transactions`);
}

export function syncTransactions(tripId: number, opts: { limit?: number; simulate?: boolean } = {}) {
  return apiPost<Transaction[]>(`/api/trips/${tripId}/transactions/sync`, {
    limit: opts.limit ?? 25,
    simulate: !!opts.simulate,
  });
}

export function simulateIncoming(tripId: number) {
  return apiPost<Transaction>(`/api/trips/${tripId}/transactions/incoming`, {});
}

export function recategorizeOther(tripId: number) {
  return apiPost<Transaction[]>(`/api/trips/${tripId}/transactions/recategorize`, {});
}

export function updateTransactionCategory(
  tripId: number,
  transactionId: number,
  category: string,
) {
  return apiPatch<Transaction>(
    `/api/trips/${tripId}/transactions/${transactionId}/category`,
    { category },
  );
}

export function splitTransaction(tripId: number, transactionId: number, names: string[]) {
  return apiPost<Transaction>(`/api/trips/${tripId}/transactions/split`, {
    transaction_id: transactionId,
    with_names: names,
  });
}

export function detectLocation() {
  return apiPost<LocationDetect>("/api/location/detect", {});
}
