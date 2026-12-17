// Mirrors backend/app/schemas/core.py. Decimals arrive as strings.

export type Role = "owner" | "admin" | "manager" | "viewer";

export type Page<T> = { items: T[]; total: number; limit: number; offset: number };

export type Membership = { business_id: string; business_name: string; role: Role; base_currency: string };
export type Session = {
  user: { id: string; email: string | null; full_name: string | null };
  memberships: Membership[];
  active: Membership | null;
};

export type Branch = { id: string; name: string; code: string; city: string | null; is_active: boolean };
export type Member = { user_id: string; email: string | null; full_name: string | null; role: Role };

export type Product = {
  id: string;
  sku: string;
  name: string;
  category: string | null;
  brand: string | null;
  unit: string;
  attributes: Record<string, unknown> | null;
  selling_price: string | null;
  unit_cost: string | null;
  lead_time_days: number | null;
  minimum_order_qty: string | null;
  pack_size: string | null;
  is_active: boolean;
  stock_on_hand: number | null;
  segment: string | null;
};

export type Balance = {
  product_id: string;
  sku: string;
  name: string;
  category: string | null;
  branch_id: string;
  branch_code: string;
  quantity: number;
  stock_value: number;
  avg_daily_demand: number;
  days_of_cover: number | null;
};

export type InventoryEvent = {
  id: string;
  branch_id: string;
  product_id: string;
  event_type: string;
  quantity_delta: string;
  reference_type: string | null;
  note: string | null;
  occurred_at: string;
};

export type KPI = { key: string; label: string; value: number | null; unit: string | null; change_pct: number | null; hint: string | null };
export type TrendPoint = { date: string; value: number };
export type BranchPerformance = {
  branch_id: string;
  branch_name: string;
  sales_value: number;
  stock_value: number;
  stockout_risks: number;
  turnover: number | null;
};
export type Dashboard = {
  period_days: number;
  currency: string;
  as_of: string | null;
  kpis: KPI[];
  sales_trend: TrendPoint[];
  branches: BranchPerformance[];
  top_risks: Array<Record<string, unknown>>;
  category_mix: Array<Record<string, unknown>>;
  last_model_run: Record<string, unknown> | null;
};

export type ForecastRow = {
  product_id: string;
  sku: string;
  name: string;
  branch_id: string;
  branch_code: string;
  d7: number;
  d14: number;
  d30: number;
  d30_p10: number;
  d30_p90: number;
};
export type ForecastPoint = { date: string; p10: number; p50: number; p90: number };
export type ForecastSeries = {
  product_id: string;
  sku: string;
  name: string;
  branch_id: string;
  branch_code: string;
  model_version: string;
  history: TrendPoint[];
  forecast: ForecastPoint[];
  totals: Record<string, Record<string, number>>;
  explanation: Record<string, unknown> | null;
};

export type Anomaly = {
  id: string;
  sku: string;
  product_name: string;
  branch_code: string;
  anomaly_date: string;
  anomaly_type: string;
  observed: number;
  expected: number;
  score: number;
  severity: string;
  detection_model: string;
  explanation: string;
  status: string;
};

export type Segment = { product_id: string; sku: string; name: string; segment: string; features: Record<string, number>; rationale: string };

export type StockoutRisk = {
  product_id: string;
  sku: string;
  name: string;
  branch_id: string;
  branch_code: string;
  probability: number;
  risk_level: "critical" | "high" | "medium" | "low";
  days_of_cover: number | null;
  available_stock: number;
  horizon_days: number;
  model_version: string;
};

export type Recommendation = {
  id: string;
  rec_type: "reorder" | "transfer";
  product_id: string;
  sku: string;
  name: string;
  branch_id: string;
  branch_code: string;
  source_branch_code: string | null;
  suggested_quantity: number;
  reorder_point: number | null;
  safety_stock: number | null;
  inventory_position: number | null;
  estimated_cost: number | null;
  order_by_date: string | null;
  priority: number;
  inputs: Record<string, unknown>;
  explanation: string;
  status: string;
  created_at: string;
};

export type ModelRun = {
  id: string;
  model_name: string;
  model_version: string;
  run_status: "queued" | "running" | "succeeded" | "failed";
  metrics: Record<string, unknown> | null;
  error: string | null;
  started_at: string | null;
  completed_at: string | null;
};

export type QualityIssue = {
  row_number: number | null;
  field: string | null;
  issue_type: string;
  severity: string;
  message: string;
  raw_value: string | null;
};
export type ImportKind = "products" | "sales" | "inventory_snapshots" | "suppliers" | "purchases";
export type ImportJob = {
  id: string;
  kind: ImportKind;
  filename: string;
  status: string;
  row_count: number;
  accepted_rows: number;
  rejected_rows: number;
  quality_score: number | null;
  column_mapping: Record<string, string | null> | null;
  summary: Record<string, unknown> | null;
  error: string | null;
  created_at: string;
  completed_at: string | null;
};
export type ImportJobDetail = ImportJob & { issues: QualityIssue[] };
export type ImportPreview = {
  kind: ImportKind;
  detected_columns: string[];
  column_mapping: Record<string, string | null>;
  missing_required: string[];
  sample_rows: Array<Record<string, unknown>>;
  row_count: number;
  issues: QualityIssue[];
  quality_score: number;
};
export type ImportTemplateField = { field: string; required: boolean; synonyms?: string[]; description?: string };

export type Notification = {
  id: string;
  kind: string;
  severity: string;
  title: string;
  body: string;
  entity_type: string | null;
  entity_id: string | null;
  read_at: string | null;
  created_at: string;
};

export type Evidence = { tool: string; title?: string; data?: unknown; [key: string]: unknown };
export type ChatReply = {
  conversation_id: string;
  answer: string;
  intent: string;
  evidence: Evidence[];
  generated_by: "llm" | "template";
  suggestions: string[];
};
