from fastapi import APIRouter
from app.api.v1 import admin, auth, chat, health, messages, public, widget

api_router = APIRouter()
api_router.include_router(health.router, tags=["health"])
api_router.include_router(auth.router)
api_router.include_router(chat.router)
api_router.include_router(messages.router)
api_router.include_router(public.router)
api_router.include_router(admin.router)
api_router.include_router(widget.router)
