from fastapi import APIRouter
from app.api.endpoints import resumes, auth

api_router = APIRouter()
api_router.include_router(resumes.router, prefix="/v1/resumes", tags=["resumes"])
api_router.include_router(auth.router, prefix="/v1/auth", tags=["auth"])
