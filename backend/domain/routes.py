"""Expose service spans and statement confirmation."""
from fastapi import APIRouter
from domain import service_routes, statement_routes

router=APIRouter()
router.include_router(service_routes.router)
router.include_router(statement_routes.router)
