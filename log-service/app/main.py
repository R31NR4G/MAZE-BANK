from contextlib import asynccontextmanager
from datetime import datetime
from typing import Optional

from fastapi import FastAPI, Depends, Query
from fastapi.middleware.cors import CORSMiddleware
from sqlmodel import select
from sqlalchemy import func
from sqlmodel import Session

from .database import engine, get_db, init_db
from . import models, schemas, subscriber
from .auth import require_agent, CurrentUser


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    print("[log-service] Base de données prête.")
    await subscriber.start()
    yield
    await subscriber.stop()


app = FastAPI(title="MAZE BANK — Log Service", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


@app.get("/health")
def health():
    return {"status": "ok", "service": "log"}


@app.get("/logs", response_model=list[schemas.LogOut])
def list_logs(
    user: CurrentUser = Depends(require_agent),
    db: Session = Depends(get_db),
    service: Optional[str] = None,
    level: Optional[str] = None,
    action: Optional[str] = None,
    date_from: Optional[datetime] = Query(default=None),
    date_to: Optional[datetime] = Query(default=None),
    limit: int = Query(default=200, le=1000),
):
    """Consultation des logs avec sélection du type et de la période (agents)."""
    stmt = select(models.LogEntry)
    if service:
        stmt = stmt.where(models.LogEntry.service == service)
    if level:
        stmt = stmt.where(models.LogEntry.level == level)
    if action:
        stmt = stmt.where(models.LogEntry.action == action)
    if date_from:
        stmt = stmt.where(models.LogEntry.event_time >= date_from)
    if date_to:
        stmt = stmt.where(models.LogEntry.event_time <= date_to)
    stmt = stmt.order_by(models.LogEntry.event_time.desc()).limit(limit)
    return db.exec(stmt).all()


@app.get("/stats")
def stats(user: CurrentUser = Depends(require_agent), db: Session = Depends(get_db)):
    """Statistiques simples sur les logs collectés."""
    total = db.exec(select(func.count()).select_from(models.LogEntry)).one() or 0

    by_service = dict(
        db.exec(select(models.LogEntry.service, func.count()).group_by(models.LogEntry.service)).all()
    )
    by_level = dict(
        db.exec(select(models.LogEntry.level, func.count()).group_by(models.LogEntry.level)).all()
    )
    by_action = dict(
        db.exec(select(models.LogEntry.action, func.count()).group_by(models.LogEntry.action)).all()
    )
    return {
        "total": total,
        "par_service": by_service,
        "par_niveau": by_level,
        "par_action": by_action,
    }
