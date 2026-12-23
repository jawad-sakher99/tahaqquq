from fastapi import APIRouter

from app.api import audit, auth, health, invitations, live, organisations

api_router = APIRouter(prefix="/api")
api_router.include_router(health.router)
api_router.include_router(audit.router)
api_router.include_router(live.router)
api_router.include_router(organisations.router)
api_router.include_router(invitations.router)
api_router.include_router(auth.router)
