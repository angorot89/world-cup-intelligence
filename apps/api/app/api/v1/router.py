from fastapi import APIRouter

from app.api.v1.endpoints import (
    admin_providers,
    admin_users,
    auth,
    backtests,
    matches,
    simulations,
    tournaments,
)

router = APIRouter()
router.include_router(auth.router)
router.include_router(admin_users.router)
router.include_router(admin_providers.router)
router.include_router(tournaments.router)
router.include_router(matches.router)
router.include_router(simulations.router)
router.include_router(backtests.router)
