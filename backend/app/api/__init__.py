from fastapi import APIRouter, Depends

from app.api import (
    api_keys,
    audit,
    auth,
    collections,
    demo,
    health,
    imports,
    invitations,
    live,
    organisations,
    payment_requests,
    public_payments,
    reports,
    review,
    v1,
    webhooks,
)

api_router = APIRouter(prefix="/api", dependencies=[Depends(demo.refuse_in_demo)])
api_router.include_router(demo.router)
api_router.include_router(health.router)
api_router.include_router(review.router)
api_router.include_router(public_payments.router)
api_router.include_router(collections.router)
api_router.include_router(audit.router)
api_router.include_router(live.router)
api_router.include_router(api_keys.router)
api_router.include_router(webhooks.router)
api_router.include_router(v1.router)
api_router.include_router(reports.router)
api_router.include_router(imports.router)
api_router.include_router(organisations.router)
api_router.include_router(invitations.router)
api_router.include_router(auth.router)
api_router.include_router(payment_requests.router)
