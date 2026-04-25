// Types mirror the backend Pydantic schemas.
// Keep names in sync when the backend changes.

export type SpendingStyle = "budget" | "balanced" | "comfortable";

export type BucketCategory =
  | "food"
  | "transport"
  | "accommodation"
  | "activities"
  | "shopping"
  | "emergency"
  | "other";

export type TransactionSource = "bunq" | "manual" | "simulated";

export type TripStatus = "draft" | "planning" | "active" | "completed";

export interface Trip {
  id: number;
  name: string;
  destination: string | null;
  start_date: string | null;
  end_date: string | null;
  total_budget: string | null;
  currency: string;
  spending_style: SpendingStyle;
  companions: number;
  companions_note: string | null;
  emergency_buffer_pct: number;
  status: TripStatus;
  bunq_account_id: number | null;
  created_at: string;
  updated_at: string;
}

export interface Bucket {
  id: number;
  trip_id: number;
  name: string;
  category: BucketCategory;
  allocated: string;
  sort_order: number;
  note: string | null;
}

export interface BucketSummary {
  bucket: Bucket;
  spent: string;
  remaining: string;
  percent_spent: number;
}

export interface Transaction {
  id: number;
  trip_id: number;
  bucket_id: number | null;
  amount: string;
  currency: string;
  description: string | null;
  merchant_name: string | null;
  occurred_at: string;
  category: BucketCategory;
  source: TransactionSource;
  counterparty_iban_masked: string | null;
  split_with: string | null;
  split_share: string | null;
  note: string | null;
  llm_categorized: boolean;
}

export interface PlannedExpense {
  id: number;
  trip_id: number;
  title: string;
  amount: string;
  currency: string;
  category: BucketCategory;
  is_paid: boolean;
  note: string | null;
  created_at: string;
}

export interface TripDashboard {
  trip: Trip;
  total_spent: string;
  total_remaining: string;
  unallocated: string;
  days_left: number | null;
  daily_safe_spend: string | null;
  buckets: BucketSummary[];
  recent_transactions: Transaction[];
  planned_expenses: PlannedExpense[];
  alerts: string[];
}

export interface ChecklistItem {
  id: string;
  label: string;
  status: "pending" | "answered" | "skipped";
  value: string | null;
}

export interface Checklist {
  items: ChecklistItem[];
}

export interface AgentMessage {
  id: number;
  trip_id: number;
  role: "user" | "assistant" | "system";
  content: string;
  created_at: string;
  extracted_json?: string | null;
  upload_id?: number | null;
}

export interface AgentAction {
  tool: string;
  result: { ok: boolean; data?: unknown; error_code?: string; message?: string };
}

export interface AgentChatResponse {
  assistant_message: AgentMessage;
  checklist: Checklist;
  trip: Trip;
  actions: AgentAction[];
}

export interface LocationDetect {
  is_travelling: boolean;
  home_city: string;
  current_city: string;
  suggested_trip_name: string | null;
  suggested_destination: string | null;
}
