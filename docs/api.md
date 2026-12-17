# API

Base path: `/api/v1`. Outside production, the live OpenAPI schema and interactive docs are at
`/docs` and `/openapi.json`.

## Conventions

- **Auth**: send `Authorization: Bearer <JWT>`. In production that is a Supabase Auth access token.
- **Tenant**: every business-scoped call needs `X-Business-Id: <uuid>`. The API checks that the
  caller is a member before it runs any query.
- **Roles**: viewer < manager < admin < owner.
  - Reads need viewer.
  - Product and supplier edits, stock changes, imports, reorder decisions, anomaly reviews and ML
    runs need manager.
  - Branch and member management needs admin. Only an owner can add another owner.
- **Errors**: `{"error": {"code", "message", "request_id"}}`. The `X-Request-Id` header is echoed
  back.
- **Pagination**: `?limit=&offset=` (limit up to 200) returns `{items, total, limit, offset}`.
- **Rate limits**: `POST /ml/forecast/run` and `POST /assistant/chat` return `429` with
  `Retry-After` when exceeded.

## Endpoints

### Identity and tenancy

| Method | Path | Notes |
| --- | --- | --- |
| POST | `/auth/dev-login` | Local mode only. Refused in production and never proxied by the web app |
| GET | `/auth/me` | User and memberships |
| POST | `/auth/business` | Create a business. The caller becomes owner |
| GET, POST | `/business/members` | List members; add an existing user by email with a role (admin) |
| GET, POST | `/branches` | List and create branches |
| PATCH | `/branches/{id}` | Rename or deactivate a branch |

### Catalog

| Method | Path | Notes |
| --- | --- | --- |
| GET, POST | `/products` | Search, filter by category and paginate; create |
| GET, PATCH | `/products/{id}` | Read and update |
| GET | `/products/categories` | Category names |
| GET, POST | `/suppliers` | List and create |

### Inventory ledger

| Method | Path | Notes |
| --- | --- | --- |
| GET | `/inventory` | Balances derived from the ledger, with days of cover and value |
| GET | `/inventory/movements` | Ledger events for one product and branch |
| POST | `/inventory/adjustments` | Signed quantity with a reason. Appends an `adjustment` event |
| POST | `/inventory/transfers` | Appends a `transfer_out` and `transfer_in` pair |

### Imports

| Method | Path | Notes |
| --- | --- | --- |
| GET | `/imports/templates` | Expected fields and accepted header synonyms for each import type |
| POST | `/imports/preview` | Multipart `file`, `import_type`. Returns the proposed mapping, sample rows and issues. Nothing is written |
| POST | `/imports/upload` | Multipart `file`, `import_type`, optional `column_mapping` (JSON `{field: column}`) and `apply_corrections` (stock snapshots) |
| GET | `/imports`, `/imports/{id}` | Job history, and one job with its data-quality issues |

Import types are `products`, `suppliers`, `sales`, `purchases` and `inventory_snapshots`.

### Analytics and ML

| Method | Path | Notes |
| --- | --- | --- |
| GET | `/dashboard/summary` | KPIs, sales trend, categories, top risks, branch figures |
| GET | `/sales/summary` | Sales over a date range |
| POST | `/ml/forecast/run` | Queues the whole intelligence pipeline and returns `202` with the run |
| GET | `/ml/runs`, `/ml/runs/{id}` | Run history, with metrics and backtests |
| GET | `/ml/registry` | Champion model and versions per task |
| GET | `/ml/forecast` | 7, 14 and 30-day totals with P10–P90 for each product and branch |
| GET | `/ml/forecast/{product_id}/{branch_id}` | Daily history, forecast band and SHAP drivers |
| GET, PATCH | `/ml/anomalies`, `/ml/anomalies/{id}` | List; mark as reviewed or dismissed |
| GET | `/ml/segments` | Segment for each product, with rationale and suggested action |
| GET | `/ml/stockout-risk` | Calibrated 7-day stockout probability |

### Recommendations

| Method | Path | Notes |
| --- | --- | --- |
| GET | `/recommendations` | Reorders and transfers, with the inputs behind each one |
| POST | `/recommendations/{id}/approve` | Manager decision, recorded in the audit log. Nothing is sent to suppliers automatically |
| POST | `/recommendations/{id}/dismiss` | Takes an optional reason |

### Assistant and notifications

| Method | Path | Notes |
| --- | --- | --- |
| POST | `/assistant/chat` | `{question, conversation_id?}` returns the answer, its evidence table and a recommended action |
| GET | `/assistant/suggestions` | Example questions |
| GET | `/notifications` | Newest first |
| POST | `/notifications/{id}/read` | Mark as read |

## Example

```bash
curl -s https://api.example.com/api/v1/ml/stockout-risk \
  -H "Authorization: Bearer $TOKEN" -H "X-Business-Id: $BUSINESS_ID"
```
