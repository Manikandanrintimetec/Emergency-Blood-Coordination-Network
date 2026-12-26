from fastapi import APIRouter

from app.api.v1 import (
    admin,
    ai,
    audit,
    auth,
    donations,
    donors,
    inventory,
    notifications,
    offers,
    public,
    requests,
    share,
    transfers,
)

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(auth.router)
api_router.include_router(admin.router)
api_router.include_router(inventory.router)
api_router.include_router(requests.router)
api_router.include_router(offers.router)
api_router.include_router(transfers.router)
api_router.include_router(public.router)
api_router.include_router(notifications.router)
api_router.include_router(donors.router)
api_router.include_router(donations.router)
api_router.include_router(share.router)
api_router.include_router(ai.router)
api_router.include_router(audit.router)
