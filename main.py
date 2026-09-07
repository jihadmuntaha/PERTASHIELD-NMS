import os
import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.middleware.cors import CORSMiddleware
import uvicorn

from database import init_db
from services.health_checker import start_monitoring_scheduler, stop_monitoring_scheduler
from routers.monitoring import router as monitoring_router

# Configure Logger
logger = logging.getLogger("PertaminaShieldMain")
logging.basicConfig(level=logging.INFO, format="[%(asctime)s] [%(levelname)s] [Main] %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    FastAPI Lifespan context manager:
    - Runs database initialization (init_db())
    - Starts the background health checker scheduler
    - Handles graceful shutdown of tasks on app exit
    """
    logger.info("🚀 Starting Pertamina Shield NMS (FastAPI Service)...")
    
    # 1. Inisialisasi database tables
    try:
        init_db()
        logger.info("✅ Database tables successfully verified & created.")
    except Exception as e:
        logger.error(f"❌ Failed to initialize database: {e}")

    # 2. Start background health check scheduler (interval 30 seconds)
    try:
        start_monitoring_scheduler(interval_seconds=30)
        logger.info("⚡ Background Health Checker Scheduler active.")
    except Exception as e:
        logger.error(f"⚠️ Failed to start background health checker: {e}")

    yield  # Running server

    # 3. Graceful shutdown
    logger.info("🛑 Shutting down Pertamina Shield NMS...")
    try:
        stop_monitoring_scheduler()
        logger.info("✅ Background Health Checker Scheduler stopped.")
    except Exception as e:
        logger.error(f"Error stopping scheduler: {e}")


# Initialize FastAPI Application
app = FastAPI(
    title="Pertamina Shield NMS - Network Operations Center API",
    description="REST API Endpoints & NOC Command Center Dashboard for Pertamina Infrastructure Health Monitoring",
    version="1.0.0",
    lifespan=lifespan
)

# CORS Middleware Setup
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount Static Files
static_dir = os.path.join(os.path.dirname(__file__), "static")
if os.path.exists(static_dir):
    app.mount("/static", StaticFiles(directory=static_dir), name="static")

# Jinja2 Templates Setup
templates_dir = os.path.join(os.path.dirname(__file__), "templates")
templates = Jinja2Templates(directory=templates_dir)

# Register API Router
app.include_router(monitoring_router)


# -------------------------------------------------------------
# FRONTEND / HTML DASHBOARD ROUTES
# -------------------------------------------------------------

@app.get("/", response_class=HTMLResponse, summary="NOC Dashboard Root View")
@app.get("/noc", response_class=HTMLResponse, summary="NOC Dashboard View")
@app.get("/overview", response_class=HTMLResponse, include_in_schema=False)
@app.get("/monitoring", response_class=HTMLResponse, include_in_schema=False)
async def noc_dashboard_view(request: Request):
    """
    Tampilan Halaman Utama NOC Dashboard View (Pertamina Shield Command Center).
    """
    return templates.TemplateResponse(
        "noc_dashboard.html",
        {
            "request": request,
            "active_page": "noc",
            "session": {"user": "admin"}
        }
    )


@app.get("/incidents", response_class=HTMLResponse, summary="Incident Logs View")
async def incidents_view(request: Request):
    return templates.TemplateResponse("noc_dashboard.html", {"request": request, "active_page": "incidents", "session": {"user": "admin"}})


@app.get("/maintenance", response_class=HTMLResponse, summary="Maintenance Mode View")
async def maintenance_view(request: Request):
    return templates.TemplateResponse("noc_dashboard.html", {"request": request, "active_page": "maintenance", "session": {"user": "admin"}})


@app.get("/devices", response_class=HTMLResponse, summary="Device Management View")
async def devices_view(request: Request):
    return templates.TemplateResponse("devices.html", {"request": request, "active_page": "devices", "session": {"user": "admin"}})


@app.get("/settings/notifications", response_class=HTMLResponse, summary="WA Routing Settings View")
@app.get("/notifications", response_class=HTMLResponse, include_in_schema=False)
async def notifications_view(request: Request):
    return templates.TemplateResponse("system.html", {"request": request, "active_page": "notifications", "session": {"user": "admin"}})


@app.get("/system", response_class=HTMLResponse, summary="System Status View")
async def system_view(request: Request):
    return templates.TemplateResponse("system.html", {"request": request, "active_page": "system", "session": {"user": "admin"}})



@app.get("/api/health", response_class=JSONResponse, summary="FastAPI System Health Check")
async def system_health_check():
    """Endpoint status kesehatan backend service FastAPI."""
    return {
        "status": "online",
        "service": "Pertamina Shield NMS API",
        "system": "Operational"
    }


if __name__ == "__main__":
    from config import PORT, HOST
    uvicorn.run("main:app", host=HOST if HOST != "127.0.0.1" else "0.0.0.0", port=PORT or 8000, reload=True)
