from fastapi import APIRouter

from app.api import health, invitations, organisations

api_router = APIRouter(prefix="/api")
api_router.include_router(health.router)
api_router.include_router(organisations.router)
api_router.include_router(invitations.router)
