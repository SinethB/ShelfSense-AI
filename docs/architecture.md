# Architecture

```
 Browser ──► Next.js (web) ──BFF proxy──►                     ┌──────────────────────────┐
             httpOnly cookie              FastAPI  /api/v1 ──►│ PostgreSQL               │
 Phone ────► Expo app ──Bearer token────►  (modular monolith) │  RLS on every tenant row │
             SecureStore                      │               └──────────────────────────┘
                                              ├─► ML pipeline (background task) ─► ml/artifacts
                                              └─► optional OpenAI-compatible LLM (wording only)
 Supabase Auth (production) issues the JWTs; the API verifies them against the project's JWKS.
```

## Backend (`backend/app`)

There is one deployable FastAPI service, split into modules with one-way dependencies:

| Module | Responsibility |
| --- | --- |
| `core/` | Settings (env vars only), DB engines and tenant sessions, JWT verification, structured logging, errors, rate limiter |
| `api/v1/` | HTTP layer: auth and tenancy, products, inventory, imports, analytics and ML, recommendations, assistant |
| `services/` | Business rules: tenancy and roles, catalog, inventory ledger, analytics queries |
| `pipelines/` | ETL: file validation → column mapping → parsing → data-quality issues → idempotent load |
| `ml/` | Forecasting, baselines, backtests, stockout risk, anomalies, segmentation, replenishment, monitoring, synthetic data |
| `workers/` | `prediction_jobs.run_pipeline`: extract from the DB, compute everything, store results and notifications |
| `ai/` | Grounded assistant: intent classification, evidence tools, template answer, optional LLM rewording with a number check |

The pipeline runs as a FastAPI background task, which suits a single free-tier instance. The
worker functions take only a business id and a session, so moving them to a queue (RQ, Celery,
Cloud Tasks) later does not change their code.

## Data model

- **Tenancy**:
  - `users`, `businesses`, `business_memberships` (role is owner, admin, manager or viewer);
  - `branches`;
  - `audit_logs`.
- **Catalog**:
  - `categories`, `suppliers`, `products` (unit, MOQ, pack size, lead time, price and cost).
- **Ledger**:
  - `inventory_events` is append-only. Its event types are `opening_balance`, `sale`, `return`,
    `purchase_receipt`, `adjustment`, `transfer_in`, `transfer_out` and `correction`.
  - Balances are derived by summing events. `stock_snapshots` holds imported counts, which are
    reconciled against the ledger and produce `correction` events only when the user asks.
- **Sales and purchasing**:
  - `sales`, `sale_items`, `purchase_orders`, `purchase_order_items`.
- **Imports**:
  - `import_jobs` stores the file hash, mapping, counts and quality score;
  - `data_quality_issues` stores one row per problem found.
- **ML outputs**:
  - `model_runs` stores params, metrics and versions;
  - forecasts, stockout risk, anomalies, segments and recommendations are each tied to a run;
  - also `notifications` and assistant conversations.

Money is `NUMERIC`. Timestamps are `timestamptz`, and business-day dates use the business's time
zone (Asia/Colombo by default).

## Security

**Tenant isolation, layer 1 (API).** Each request resolves the caller from the JWT. It then reads
`X-Business-Id` and checks the caller's membership, and their role for writes, before any query
runs.

**Tenant isolation, layer 2 (database).** The API connects as `shelfsense_app`, a role that does
not own the tables and has no `BYPASSRLS`. After the membership check, the session sets
`app.business_id` and `app.user_id` with transaction-local `set_config`. RLS policies with
`FORCE ROW LEVEL SECURITY` on every tenant table compare against those values. Even a missing
`WHERE` clause cannot leak another tenant's rows. Migrations run as the owner role, separately.
`tests/test_tenancy.py` and `tests/test_security.py` cover cross-tenant reads and writes.

**Immutable ledger and audit trail.** The runtime role has no `UPDATE` or `DELETE` privilege on
`inventory_events` or `audit_logs`, and triggers reject those statements from every other role too
(migrations `0002` and `0003`). Corrections are new events whose `reference_type` and
`reference_id` point at what they correct.

**Authentication.**
- In production, Supabase Auth issues JWTs. The API verifies the signature through the project's
  JWKS (or the HS256 secret on legacy projects) and checks the audience and expiry.
- `AUTH_MODE=local` issues development tokens from `/auth/dev-login`. The API refuses that mode
  when `APP_ENV=production`, and the web proxy never forwards that route.

**Web client (BFF).**
- The access token sits in an `httpOnly`, `Secure`, `SameSite=Lax` cookie with the `__Host-`
  prefix in production. JavaScript never sees it.
- All API calls go through `web/src/app/api/v1/[...path]`, which:
  - validates path segments;
  - rejects cross-site mutations (Origin and `Sec-Fetch-Site` checks) as CSRF protection;
  - caps body size;
  - attaches the token and business id server-side.
- Responses carry a strict CSP, `X-Frame-Options: DENY`, `nosniff`, a referrer policy,
  a permissions policy, COOP and, in production, HSTS. The login route is throttled per IP.

**Mobile client.** The token is stored in the OS keychain through `expo-secure-store`. Release
builds require an `https` API URL. Android backups are disabled.

**Uploads.**
- Only `.csv` and `.xlsx` files are accepted.
- The file type is checked from its content (the XLSX zip signature, CSV decoding), never from the
  client's content type.
- Size and row-count limits apply.
- A file whose SHA-256 matches an earlier completed import is refused, and invoices or purchase
  orders already in the database are skipped, so nothing is counted twice.
- Every row is validated, and problems are stored as data-quality issues, before anything is
  loaded.

**Other controls.**
- Every write is recorded in `audit_logs` with actor, action, entity and IP.
- ML runs and assistant chat are rate limited per user. The in-process limiter suits one instance;
  use Redis behind the same interface when scaling out.
- Secrets live only in environment variables. Containers run as a non-root user.
- Errors return a request id, never stack traces.

## Web (`web/`)

Built with Next.js App Router, Cache Components and Tailwind v4.

- **Pages**: overview, inventory, products, forecasts, insights, reorders, imports, assistant,
  models, settings and notifications.
- **Data fetching**: client components fetch through SWR from the same-origin proxy.
- **Overview**: the "shelf wall" shows every product × branch as a tile coloured by days of cover,
  so problems are visible at a glance.
- **Roles**: the UI hides actions the user's role cannot perform. The API enforces the same rules
  regardless.

## Mobile (`mobile/`)

Built with Expo Router: tabs for Today, Running out, Reorders (approve or dismiss) and Ask. It uses
the same API with a bearer token and `X-Business-Id`.
