from contextlib import asynccontextmanager

from fastapi import FastAPI, Depends, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from jose import jwt, JWTError
from sqlmodel import select
from sqlmodel import Session

from .database import engine, get_db, init_db
from . import models, schemas, events
from .security import hash_password, verify_password, create_access_token, SECRET_KEY, ALGORITHM

bearer = HTTPBearer(auto_error=True)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    print("[auth] Base de données prête.")
    await events.connect()
    yield
    await events.close()


app = FastAPI(title="MAZE BANK — Auth Service", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def current_user(creds: HTTPAuthorizationCredentials = Depends(bearer), db: Session = Depends(get_db)) -> models.User:
    try:
        payload = jwt.decode(creds.credentials, SECRET_KEY, algorithms=[ALGORITHM])
        user_id = int(payload["sub"])
    except (JWTError, KeyError, ValueError):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Jeton invalide.")
    user = db.get(models.User, user_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Utilisateur introuvable.")
    return user


@app.get("/health")
def health():
    return {"status": "ok", "service": "auth"}


@app.post("/register", response_model=schemas.UserOut, status_code=201)
async def register(payload: schemas.RegisterIn, db: Session = Depends(get_db)):
    existing = db.exec(select(models.User).where(models.User.email == payload.email)).first()
    if existing:
        raise HTTPException(status_code=400, detail="Cet e-mail est déjà utilisé.")

    user = models.User(
        full_name=payload.full_name,
        email=payload.email,
        hashed_password=hash_password(payload.password),
        role=payload.role,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    await events.publish_log("INFO", "register", f"Nouveau compte {user.role} : {user.email}", user_id=user.id)
    return user


@app.post("/login", response_model=schemas.TokenOut)
async def login(payload: schemas.LoginIn, db: Session = Depends(get_db)):
    user = db.exec(select(models.User).where(models.User.email == payload.email)).first()
    if not user or not verify_password(payload.password, user.hashed_password):
        await events.publish_log("WARNING", "login_failed", f"Échec de connexion : {payload.email}")
        raise HTTPException(status_code=401, detail="Identifiants invalides.")

    token = create_access_token(
        {"sub": str(user.id), "role": user.role, "email": user.email, "name": user.full_name}
    )
    await events.publish_log("INFO", "login", f"Connexion réussie : {user.email}", user_id=user.id)
    return {
        "access_token": token,
        "token_type": "bearer",
        "role": user.role,
        "full_name": user.full_name,
        "user_id": user.id,
    }


@app.get("/me", response_model=schemas.UserOut)
def me(user: models.User = Depends(current_user)):
    return user


@app.get("/clients", response_model=list[schemas.UserOut])
def list_clients(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    """Liste des clients — réservée aux agents (pour consulter leurs comptes)."""
    if user.role != "agent":
        raise HTTPException(status_code=403, detail="Accès réservé aux agents.")
    return db.exec(select(models.User).where(models.User.role == "client")).all()
