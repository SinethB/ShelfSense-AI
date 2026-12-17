"""Seed a demo business with Dataset A (synthetic) through the real ETL pipeline, then run the models.

    python -m scripts.seed_demo --email demo@shelfsense.dev --products 120 --days 480

Writes the generated CSVs to ../data/generated/ so you can also try the upload screens.
"""

from __future__ import annotations

import argparse
import os
import time
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pandas as pd
from sqlalchemy import select

from app.api.deps import Tenant
from app.core.db import tenant_session
from app.core.logging import configure_logging
from app.core.security import Principal, local_user_id
from app.ml.synthetic import generate
from app.models import Branch, InventoryEvent, Product
from app.pipelines.ingestion.importer import run_import
from app.pipelines.validation.files import validate_and_read
from app.schemas.core import BranchCreate, BusinessCreate
from app.services import tenancy
from app.workers.prediction_jobs import queue_run, run_pipeline

OUT = Path(os.environ.get("SEED_OUTPUT_DIR") or Path(__file__).resolve().parents[2] / "data" / "generated")


def _import(tenant: Tenant, kind: str, df: pd.DataFrame, name: str) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / name
    df.to_csv(path, index=False)
    content = path.read_bytes()
    vf = validate_and_read(name, content, max_bytes=200 * 1024 * 1024, max_rows=2_000_000)
    t = time.perf_counter()
    with tenant_session(tenant.business_id, tenant.user_id) as db:
        job = run_import(db, tenant, kind=kind, filename=name, sha256=vf.sha256, raw=vf.frame, allow_duplicate_file=True)
        print(
            f"  {kind:<20} rows={job.row_count:>7} accepted={job.accepted_rows:>7} quality={job.quality_score:>5} "
            f"{job.summary} ({time.perf_counter() - t:.1f}s)"
        )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--email", default="demo@shelfsense.dev")
    ap.add_argument(
        "--user-id",
        type=uuid.UUID,
        help="Owner's user id. Use the Supabase Auth user's UUID in supabase mode; defaults to the local-mode id for --email",
    )
    ap.add_argument("--business", default="Lanka Hardware & Tile Centre (Demo)")
    ap.add_argument("--products", type=int, default=120)
    ap.add_argument("--days", type=int, default=480)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--skip-models", action="store_true")
    args = ap.parse_args()
    configure_logging("WARNING")

    principal = Principal(user_id=args.user_id or local_user_id(args.email), email=args.email.lower())
    with tenant_session(None, principal.user_id) as db:
        tenancy.ensure_user(db, principal, "Demo Owner")
        business = tenancy.create_business(db, principal, BusinessCreate(name=args.business), None)
        bid = business.id
    tenant = Tenant(business_id=bid, user_id=principal.user_id, role="owner")
    print(f"Business {bid} for {args.email}")

    ds = generate(n_products=args.products, days=args.days, seed=args.seed)
    print(f"Generated {len(ds.products)} products, {len(ds.sales):,} sales lines, {ds.start} -> {ds.end}")
    with tenant_session(bid, principal.user_id) as db:
        for b in ds.branches.itertuples():
            tenancy.create_branch(db, tenant, BranchCreate(name=b.name, code=b.code, city=b.city), None)

    _import(tenant, "suppliers", ds.suppliers, "suppliers.csv")
    _import(tenant, "products", ds.products, "products.csv")
    _import(tenant, "inventory_snapshots", ds.opening, "opening_stock.csv")
    _import(tenant, "purchases", ds.purchases, "purchases.csv")
    _import(tenant, "sales", ds.sales, "sales.csv")

    with tenant_session(bid, principal.user_id) as db:
        branches = {b.code: b.id for b in db.scalars(select(Branch).where(Branch.business_id == bid))}
        products = {p.sku: p for p in db.scalars(select(Product).where(Product.business_id == bid))}
        for a in ds.adjustments.itertuples():
            p = products[a.sku]
            db.add(
                InventoryEvent(
                    business_id=bid,
                    branch_id=branches[a.branch_code],
                    product_id=p.id,
                    event_type="adjustment",
                    quantity_delta=Decimal(str(a.quantity)),
                    unit_cost=p.unit_cost,
                    reference_type="manual",
                    note="Stock count write-off",
                    created_by=principal.user_id,
                    occurred_at=datetime.combine(a.date, datetime.min.time(), UTC).replace(hour=15),
                )
            )
    ds.labels.to_csv(OUT / "injected_anomalies.csv", index=False)
    print(f"  injected {len(ds.adjustments)} unexplained stock losses; labels in data/generated/injected_anomalies.csv")

    if not args.skip_models:
        with tenant_session(bid, principal.user_id) as db:
            run_id = queue_run(db, bid, principal.user_id).id
        t = time.perf_counter()
        metrics = run_pipeline(bid, run_id, user_id=principal.user_id)
        bt = metrics.get("forecast_backtest", {})
        print(f"Intelligence pipeline finished in {time.perf_counter() - t:.0f}s; forecast champion: {bt.get('champion')}")
        for name, m in bt.get("summary", {}).items():
            print(f"    {name:<22} WAPE={m['wape']:.3f}  MASE={m.get('mase', float('nan')):.3f}  bias={m['bias']:+.3f}")
        print(
            f"  stockout model: {metrics['stockout_model'].get('selected', 'analytic')}; anomalies: {metrics['anomalies']}; "
            f"replenishment: {metrics['replenishment']}"
        )
    print(f"\nDone. Sign in as {args.email} (dev login) to explore.")


if __name__ == "__main__":
    main()
