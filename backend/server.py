from dotenv import load_dotenv
from pathlib import Path

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / ".env")

import logging  # noqa: E402
from fastapi import FastAPI, APIRouter  # noqa: E402
from starlette.middleware.cors import CORSMiddleware  # noqa: E402

from core import db  # noqa: E402
from auth_routes import router as auth_router  # noqa: E402
from master_routes import router as master_router  # noqa: E402
from pricing_routes import router as pricing_router  # noqa: E402
from customer_routes import router as customer_router  # noqa: E402
from dashboard_routes import router as dashboard_router  # noqa: E402
from staff_routes import router as staff_router  # noqa: E402
from fleet_routes import router as fleet_router  # noqa: E402
from operations_routes import router as operations_router  # noqa: E402
from qr_routes import router as qr_router  # noqa: E402
from disposal_routes import router as disposal_router  # noqa: E402
from live_routes import router as live_router  # noqa: E402
from fraud_routes import router as fraud_router, start_background as fraud_start  # noqa: E402
from finance_routes import router as finance_router  # noqa: E402
from crm_routes import router as crm_router  # noqa: E402
from analytics_routes import router as analytics_router  # noqa: E402
from certificates_routes import router as cert_router  # noqa: E402
from settings_routes import router as settings_router  # noqa: E402
from franchise_routes import router as franchise_router  # noqa: E402
from customer_app_routes import router as customer_app_router  # noqa: E402
from staff_app_routes import router as staff_app_router  # noqa: E402
from seed import seed, create_indexes  # noqa: E402

app = FastAPI(title="Rescigo Health Admin API", version="1.0.0")

api_router = APIRouter(prefix="/api")


@api_router.get("/")
async def root():
    return {"service": "rescigo-admin", "status": "ok"}


@api_router.get("/health")
async def health():
    return {"status": "ok"}


# Mount sub-routers under /api
api_router.include_router(auth_router)
api_router.include_router(master_router)
api_router.include_router(pricing_router)
api_router.include_router(customer_router)
api_router.include_router(dashboard_router)
api_router.include_router(staff_router)
api_router.include_router(fleet_router)
api_router.include_router(operations_router)
api_router.include_router(qr_router)
api_router.include_router(disposal_router)
api_router.include_router(live_router)
api_router.include_router(fraud_router)
api_router.include_router(finance_router)
api_router.include_router(crm_router)
api_router.include_router(analytics_router)
api_router.include_router(cert_router)
api_router.include_router(settings_router)
api_router.include_router(franchise_router)
api_router.include_router(customer_app_router)
api_router.include_router(staff_app_router)

app.include_router(api_router)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,  # using Bearer token primarily; set False to allow wildcard
    allow_methods=["*"],
    allow_headers=["*"],
)

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger("rescigo")


@app.on_event("startup")
async def startup_event():
    logger.info("Creating indexes & seeding data...")
    await create_indexes()
    await seed()
    fraud_start()
    logger.info("Startup complete. Fraud detection loop running.")


@app.on_event("shutdown")
async def shutdown():
    pass
