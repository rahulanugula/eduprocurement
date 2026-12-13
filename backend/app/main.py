from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.core.config import settings
from app.core.database import db_manager
from app.core.exceptions import register_exception_handlers
from app.routers import (
    admin,
    assets,
    auth,
    budgets,
    contracts,
    inventory,
    invoices_payments,
    notifications,
    planning,
    purchase_orders,
    receiving,
    reports,
    requirements,
    requisitions,
    sourcing,
    vendors,
)
from app.seed import seed_demo_data


@asynccontextmanager
async def lifespan(app: FastAPI):
    await db_manager.connect()
    await seed_demo_data()
    yield
    await db_manager.close()


app = FastAPI(
    title="EduProcure — School Procurement, Stores & Inventory ERP",
    description="Complete Procurement, Stores, Inventory, Asset & Contract Management System based on the Prakriti School Process Blueprint.",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list + ["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

register_exception_handlers(app)

app.mount("/uploads", StaticFiles(directory=settings.UPLOAD_DIR), name="uploads")

app.include_router(auth.router)
app.include_router(admin.router)
app.include_router(notifications.router)
app.include_router(inventory.router)
app.include_router(requirements.router)
app.include_router(budgets.router)
app.include_router(requisitions.router)
app.include_router(vendors.router)
app.include_router(sourcing.router)
app.include_router(purchase_orders.router)
app.include_router(receiving.router)
app.include_router(invoices_payments.router)
app.include_router(assets.router)
app.include_router(contracts.router)
app.include_router(planning.router)
app.include_router(reports.router)


@app.get("/api/health")
async def health_check():
    return {
        "status": "ok",
        "app": settings.APP_NAME,
        "database_mode": db_manager.backend_mode,
    }
