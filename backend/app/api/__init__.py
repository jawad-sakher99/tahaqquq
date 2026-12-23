from fastapi import APIRouter

from app.api import api_keys, auth, health, live, v1, webhooks

api_router = APIRouter(prefix="/api")
api_router.include_router(health.router)
api_router.include_router(live.router)
api_router.include_router(api_keys.router)
api_router.include_router(webhooks.router)
api_router.include_router(v1.router)
api_router.include_router(auth.router)
