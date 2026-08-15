from fastapi import APIRouter

from src.api.v1.generate import generate_router, status_router
from src.api.v1.ingest import router as ingest_router

api_router = APIRouter()

api_router.include_router(ingest_router)
api_router.include_router(generate_router)
api_router.include_router(status_router)
