from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.agent.graph import get_support_graph
from app.api import chat, tickets
from app.config import get_settings
from app.db.seed import seed_database


@asynccontextmanager
async def lifespan(_app: FastAPI):
    get_settings()
    seed_database()
    tickets.init_thread_mapping_table()
    get_support_graph()
    yield


app = FastAPI(
    title="VoltGear AI Customer Support & Ticketing API",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(chat.router, prefix="/api")
app.include_router(tickets.router, prefix="/api")


@app.get("/health")
def health_check() -> dict[str, Any]:
    settings = get_settings()
    return {
        "status": "ok",
        "model": settings.gemini_model,
        "db_path": settings.app_db_path,
    }