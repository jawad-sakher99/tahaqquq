from fastapi import APIRouter

from app.api import health, public_payments

api_router = APIRouter(prefix="/api")
api_router.include_router(health.router)
api_router.include_router(public_payments.router)
