// Subset of backend/app/schemas/core.py used by the mobile app.

export type Role = "owner" | "admin" | "manager" | "viewer";
export type Membership = { business_id: string; business_name: string; role: Role; base_currency: string };
export type Me = { id: string; email: string | null; full_name: string | null; memberships: Membership[] };
export type Page<T> = { items: T[]; total: number; limit: number; offset: number };

export type KPI = { key: string; label: string; value: number | null; unit: string | null; change_pct: number | null; hint: string | null };
export type Dashboard = { currency: string; as_of: string | null; kpis: KPI[] };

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
};

export type Recommendation = {
  id: string;
  rec_type: "reorder" | "transfer";
  sku: string;
  name: string;
  branch_code: string;
  source_branch_code: string | null;
  suggested_quantity: number;
  estimated_cost: number | null;
  order_by_date: string | null;
  explanation: string;
  status: string;
};

export type Notification = { id: string; severity: string; title: string; body: string; read_at: string | null; created_at: string };

export type ChatReply = { conversation_id: string; answer: string; generated_by: "llm" | "template"; suggestions: string[] };
