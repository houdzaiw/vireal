from fastapi import APIRouter

from app.api.routes import (
    admin_app,
    admin_catalog,
    admin_uploads,
    admin_video_reports,
    admin_video_tasks,
    app_auth,
    app_catalog,
    app_configs,
    app_contents,
    app_generations,
    app_media,
    app_orders,
    app_paypal,
    app_uploads,
    app_users,
    app_video_tasks,
    app_wallet,
    items,
    login,
    operations,
    payment_webhooks,
    paypal_webhooks,
    private,
    replicate_webhooks,
    users,
    utils,
)
from app.core.config import settings

api_router = APIRouter()
api_router.include_router(login.router)
api_router.include_router(operations.router)
api_router.include_router(users.router)
api_router.include_router(utils.router)
api_router.include_router(items.router)
api_router.include_router(app_auth.router)
api_router.include_router(app_catalog.router)
api_router.include_router(app_users.router)
api_router.include_router(app_uploads.router)
api_router.include_router(app_contents.router)
api_router.include_router(app_generations.router)
api_router.include_router(app_media.router)
api_router.include_router(app_configs.router)
api_router.include_router(app_orders.router)
api_router.include_router(app_paypal.router)
api_router.include_router(app_video_tasks.router)
api_router.include_router(app_wallet.router)
api_router.include_router(admin_app.router)
api_router.include_router(admin_catalog.router)
api_router.include_router(admin_uploads.router)
api_router.include_router(admin_video_reports.router)
api_router.include_router(admin_video_tasks.router)
api_router.include_router(payment_webhooks.router)
api_router.include_router(paypal_webhooks.router)
api_router.include_router(replicate_webhooks.router)


if settings.FASTAPI_ENV == "development":
    api_router.include_router(private.router)
