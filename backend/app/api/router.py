from fastapi import APIRouter

from app.api.routes.actions import router as actions_router
from app.api.routes.auth import router as auth_router
from app.api.routes.chat import router as chat_router
from app.api.routes.documents import router as documents_router
from app.api.routes.guests import router as guests_router
from app.api.routes.health import router as health_router
from app.api.routes.management import router as management_router
from app.api.routes.pms import router as pms_router
from app.api.routes.properties import router as properties_router
from app.api.routes.search import router as search_router

api_router = APIRouter(prefix="/api")
api_router.include_router(health_router)
api_router.include_router(auth_router)
api_router.include_router(properties_router)
api_router.include_router(documents_router)
api_router.include_router(search_router)
api_router.include_router(pms_router)
api_router.include_router(guests_router)
api_router.include_router(chat_router)
api_router.include_router(actions_router)
api_router.include_router(management_router)
