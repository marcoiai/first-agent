from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from routes.agents import router as agents_router
from routes.agent import router as agent_router
from routes.admin import ADMIN_STATIC_DIR
from routes.admin import router as admin_router
from routes.autonomy import router as autonomy_router
from routes.auth import router as auth_router
from routes.auth_users import router as auth_users_router
from routes.catalog import router as catalog_router
from routes.health import router as health_router
from routes.operations import router as operations_router
from routes.pricing import router as pricing_router
from routes.questions import router as questions_router
from routes.records import router as records_router
from routes.webhooks import router as webhooks_router


app = FastAPI(
    title="Mercado Livre AI Selling Agent",
    version="0.1.0",
    description="Backend API for listing optimization, pricing, and buyer engagement.",
)

app.mount("/admin/static", StaticFiles(directory=str(ADMIN_STATIC_DIR)), name="admin-static")

app.include_router(admin_router)
app.include_router(agents_router)
app.include_router(auth_router)
app.include_router(auth_users_router)
app.include_router(autonomy_router)
app.include_router(catalog_router)
app.include_router(health_router)
app.include_router(agent_router)
app.include_router(operations_router)
app.include_router(pricing_router)
app.include_router(questions_router)
app.include_router(records_router)
app.include_router(webhooks_router)
