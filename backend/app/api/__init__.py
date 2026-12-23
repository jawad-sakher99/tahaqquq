from fastapi import APIRouter

from app.api import auth, health, imports, live

api_router = APIRouter(prefix="/api")
api_router.include_router(health.router)
api_router.include_router(live.router)
api_router.include_router(imports.router)
api_router.include_router(auth.router)
