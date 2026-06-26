import os
import random
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from decimal import Decimal

from fastapi import FastAPI, Depends, HTTPException, Header
from fastapi.middleware.cors import CORSMiddleware
from sqlmodel import select
from sqlmodel import Session

from .database import engine, get_db, init_db
from . import models, schemas, events
from .auth import get_current_user, CurrentUser

INTERNAL_TOKEN = os.getenv("INTERNAL_TOKEN", "change-me")


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    print("[account] Base de données prête.")
    await events.connect()
    yield
    await events.close()


app = FastAPI(title="MAZE BANK — Account Service", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


def check_internal(x_internal_token: str = Header(default="")):
    if x_internal_token != INTERNAL_TOKEN:
        raise HTTPException(status_code=403, detail="Appel interne non autorisé.")


def gen_iban() -> str:
    return "FR76" + "".join(str(random.randint(0, 9)) for _ in range(18))


@app.get("/health")
def health():
    return {"status": "ok", "service": "account"}


@app.get("/accounts", response_model=list[schemas.AccountOut])
def my_accounts(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.exec(select(models.Account).where(models.Account.owner_id == user.id)).all()
    return rows


@app.post("/accounts", response_model=schemas.AccountOut, status_code=201)
async def create_account(payload: schemas.AccountCreate, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    # Un client crée son propre compte ; un agent peut le créer pour un client.
    if user.role == "agent" and payload.owner_id:
        owner_id = payload.owner_id
        owner_name = payload.owner_name or f"Client #{payload.owner_id}"
    else:
        owner_id = user.id
        owner_name = user.name

    account = models.Account(
        owner_id=owner_id,
        owner_name=owner_name,
        number=gen_iban(),
        label=payload.label,
        balance=Decimal("0.00"),
    )
    db.add(account)
    db.commit()
    db.refresh(account)
    await events.publish_log("INFO", "account_created", f"Compte {account.number} créé pour {owner_name}", account_id=account.id)
    return account


@app.get("/accounts/{account_id}", response_model=schemas.AccountOut)
def get_account(account_id: int, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    account = db.get(models.Account, account_id)
    if not account:
        raise HTTPException(status_code=404, detail="Compte introuvable.")
    if user.role != "agent" and account.owner_id != user.id:
        raise HTTPException(status_code=403, detail="Accès refusé à ce compte.")
    return account


@app.delete("/accounts/{account_id}")
async def delete_account(account_id: int, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    account = db.get(models.Account, account_id)
    if not account:
        raise HTTPException(status_code=404, detail="Compte introuvable.")
    # Un client ne supprime que ses propres comptes ; un agent peut supprimer n'importe quel compte.
    if user.role != "agent" and account.owner_id != user.id:
        raise HTTPException(status_code=403, detail="Vous ne pouvez supprimer que vos propres comptes.")
    if Decimal(str(account.balance)) != Decimal("0"):
        raise HTTPException(
            status_code=400,
            detail="Impossible de supprimer un compte dont le solde n'est pas nul. Videz-le d'abord.",
        )
    number = account.number
    db.delete(account)
    db.commit()
    await events.publish_log("INFO", "account_deleted", f"Compte {number} supprimé par {user.name}", account_id=account_id)
    return {"deleted": True, "id": account_id, "number": number}


@app.get("/clients/{client_id}/accounts", response_model=list[schemas.AccountOut])
def client_accounts(client_id: int, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    """Réservé aux agents : voir les comptes d'un client (solde, dernière opération)."""
    if user.role != "agent":
        raise HTTPException(status_code=403, detail="Accès réservé aux agents.")
    return db.exec(select(models.Account).where(models.Account.owner_id == client_id)).all()


@app.patch("/accounts/{account_id}", response_model=schemas.AccountOut)
async def update_account(account_id: int, payload: schemas.AccountUpdate, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    """Renommer un compte (le propriétaire ou un agent)."""
    account = db.get(models.Account, account_id)
    if not account:
        raise HTTPException(status_code=404, detail="Compte introuvable.")
    if user.role != "agent" and account.owner_id != user.id:
        raise HTTPException(status_code=403, detail="Vous ne pouvez modifier que vos propres comptes.")
    account.label = payload.label.strip()
    db.commit()
    db.refresh(account)
    await events.publish_log("INFO", "account_renamed", f"Compte {account.number} renommé en « {account.label} »", account_id=account.id)
    return account


# ---------------- Endpoints internes (service-à-service) ----------------

@app.get("/internal/resolve/{number}", dependencies=[Depends(check_internal)])
def resolve_by_number(number: str, db: Session = Depends(get_db)):
    account = db.exec(select(models.Account).where(models.Account.number == number)).first()
    if not account:
        raise HTTPException(status_code=404, detail="IBAN destinataire introuvable.")
    return {"id": account.id, "number": account.number, "owner_name": account.owner_name}


@app.post("/internal/credit", dependencies=[Depends(check_internal)])
async def credit(payload: schemas.MoveIn, db: Session = Depends(get_db)):
    account = db.get(models.Account, payload.account_id)
    if not account:
        raise HTTPException(status_code=404, detail="Compte introuvable.")
    account.balance = Decimal(str(account.balance)) + Decimal(str(payload.amount))
    account.last_operation_at = datetime.now(timezone.utc)
    db.commit()
    await events.publish_log("INFO", "credit", f"+{payload.amount} sur {account.number}", account_id=account.id)
    return {"balance": float(account.balance)}


@app.post("/internal/debit", dependencies=[Depends(check_internal)])
async def debit(payload: schemas.MoveIn, db: Session = Depends(get_db)):
    account = db.get(models.Account, payload.account_id)
    if not account:
        raise HTTPException(status_code=404, detail="Compte introuvable.")
    if Decimal(str(account.balance)) < Decimal(str(payload.amount)):
        raise HTTPException(status_code=400, detail="Solde insuffisant.")
    account.balance = Decimal(str(account.balance)) - Decimal(str(payload.amount))
    account.last_operation_at = datetime.now(timezone.utc)
    db.commit()
    await events.publish_log("INFO", "debit", f"-{payload.amount} sur {account.number}", account_id=account.id)
    return {"balance": float(account.balance)}


@app.post("/internal/transfer", dependencies=[Depends(check_internal)])
async def transfer(payload: schemas.TransferIn, db: Session = Depends(get_db)):
    src = db.get(models.Account, payload.from_id)
    dst = db.get(models.Account, payload.to_id)
    if not src or not dst:
        raise HTTPException(status_code=404, detail="Compte source ou destination introuvable.")
    amount = Decimal(str(payload.amount))
    if Decimal(str(src.balance)) < amount:
        raise HTTPException(status_code=400, detail="Solde insuffisant.")
    now = datetime.now(timezone.utc)
    src.balance = Decimal(str(src.balance)) - amount
    dst.balance = Decimal(str(dst.balance)) + amount
    src.last_operation_at = now
    dst.last_operation_at = now
    db.commit()
    await events.publish_log("INFO", "transfer", f"Virement de {amount} : {src.number} -> {dst.number}")
    return {"from_balance": float(src.balance), "to_balance": float(dst.balance)}
