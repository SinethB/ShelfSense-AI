from fastapi import APIRouter

from app.api.v1 import analytics, assistant, auth, imports, inventory, products, recommendations

api_router = APIRouter(prefix="/api/v1")
for module in (auth, products, inventory, imports, analytics, recommendations, assistant):
    api_router.include_router(module.router)
