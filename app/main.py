from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import settings
from app.core.scheduler import start_scheduler, stop_scheduler
from app.routers import auth, bookings, branches, members, organizations, public, schedule, services, staff


@asynccontextmanager
async def lifespan(app: FastAPI):
    start_scheduler()
    yield
    stop_scheduler()


app = FastAPI(title="BookMe API", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_url],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(organizations.router)
app.include_router(branches.router)
app.include_router(services.router)
app.include_router(staff.router)
app.include_router(schedule.router)
app.include_router(bookings.router)
app.include_router(members.router)
app.include_router(public.router)


@app.get("/health")
async def health():
    return {"status": "ok"}
