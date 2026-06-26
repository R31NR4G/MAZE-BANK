import os
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Depends, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from sqlmodel import select
from sqlmodel import Session

from .database import engine, get_db, init_db
from . import models, schemas, events
from .auth import require_agent, CurrentUser

INTERNAL_TOKEN = os.getenv("INTERNAL_TOKEN", "change-me")
ACCOUNT_URL = os.getenv("ACCOUNT_SERVICE_URL", "http://account-service:8000")
OPERATION_URL = os.getenv("OPERATION_SERVICE_URL", "http://operation-service:8000")


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    print("[validation] Base de données prête.")
    await events.connect()
    yield
    await events.close()


app = FastAPI(title="MAZE BANK — Validation Service", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

INTERNAL_HEADERS = {"X-Internal-Token": INTERNAL_TOKEN}


@app.get("/health")
def health():
    return {"status": "ok", "service": "validation"}


@app.get("/pending")
async def list_pending(request: Request, user: CurrentUser = Depends(require_agent)):
    auth = request.headers.get("authorization", "")
    async with httpx.AsyncClient(timeout=10) as client:
        r = await client.get(f"{OPERATION_URL}/operations/pending", headers={"Authorization": auth})
    if r.status_code != 200:
        raise HTTPException(status_code=502, detail="Impossible de récupérer les opérations en attente.")
    return r.json()


async def _fetch_operation(operation_id: int, auth: str):
    async with httpx.AsyncClient(timeout=10) as client:
        r = await client.get(f"{OPERATION_URL}/operations/{operation_id}", headers={"Authorization": auth})
    if r.status_code != 200:
        raise HTTPException(status_code=404, detail="Opération introuvable.")
    return r.json()


async def _set_status(operation_id: int, status: str):
    async with httpx.AsyncClient(timeout=10) as client:
        r = await client.patch(
            f"{OPERATION_URL}/operations/{operation_id}/status",
            headers=INTERNAL_HEADERS,
            json={"status": status},
        )
    if r.status_code != 200:
        raise HTTPException(status_code=502, detail="Mise à jour du statut impossible.")
    return r.json()


@app.post("/{operation_id}/approve", response_model=schemas.ValidationOut)
async def approve(operation_id: int, request: Request, user: CurrentUser = Depends(require_agent), db: Session = Depends(get_db)):
    auth = request.headers.get("authorization", "")
    op = await _fetch_operation(operation_id, auth)
    if op["status"] != "pending":
        raise HTTPException(status_code=400, detail="Cette opération a déjà été traitée.")

    # Application des mouvements d'argent au moment de la validation
    async with httpx.AsyncClient(timeout=10) as client:
        if op["type"] == "withdrawal":
            mv = await client.post(
                f"{ACCOUNT_URL}/internal/debit",
                headers=INTERNAL_HEADERS,
                json={"account_id": op["account_id"], "amount": op["amount"]},
            )
        elif op["type"] == "transfer":
            mv = await client.post(
                f"{ACCOUNT_URL}/internal/transfer",
                headers=INTERNAL_HEADERS,
                json={"from_id": op["account_id"], "to_id": op["target_account_id"], "amount": op["amount"]},
            )
        else:  # dépôt éventuellement resté en attente
            mv = await client.post(
                f"{ACCOUNT_URL}/internal/credit",
                headers=INTERNAL_HEADERS,
                json={"account_id": op["account_id"], "amount": op["amount"]},
            )
    if mv.status_code != 200:
        detail = mv.json().get("detail", "Mouvement refusé (solde insuffisant ?)")
        await events.publish_log("WARNING", "validation_failed", f"Op #{operation_id} : {detail}", operation_id=operation_id)
        raise HTTPException(status_code=400, detail=detail)

    await _set_status(operation_id, "approved")

    record = models.Validation(
        operation_id=operation_id, decision="approved",
        agent_id=user.id, agent_name=user.name, detail=f"{op['type']} de {op['amount']}",
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    await events.publish_log("INFO", "validation", f"Op #{operation_id} approuvée par {user.name}", operation_id=operation_id)
    return record


@app.post("/{operation_id}/reject", response_model=schemas.ValidationOut)
async def reject(operation_id: int, request: Request, user: CurrentUser = Depends(require_agent), db: Session = Depends(get_db)):
    auth = request.headers.get("authorization", "")
    op = await _fetch_operation(operation_id, auth)
    if op["status"] != "pending":
        raise HTTPException(status_code=400, detail="Cette opération a déjà été traitée.")

    await _set_status(operation_id, "rejected")

    record = models.Validation(
        operation_id=operation_id, decision="rejected",
        agent_id=user.id, agent_name=user.name, detail=f"{op['type']} de {op['amount']}",
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    await events.publish_log("INFO", "validation", f"Op #{operation_id} rejetée par {user.name}", operation_id=operation_id)
    return record


@app.get("/history", response_model=list[schemas.ValidationOut])
def history(user: CurrentUser = Depends(require_agent), db: Session = Depends(get_db)):
    return db.exec(select(models.Validation).order_by(models.Validation.decided_at.desc())).all()
