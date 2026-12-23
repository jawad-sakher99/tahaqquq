from fastapi import APIRouter

from app.api import health, live, payment_requests

api_router = APIRouter(prefix="/api")
api_router.include_router(health.router)
api_router.include_router(live.router)
api_router.include_router(payment_requests.router)
