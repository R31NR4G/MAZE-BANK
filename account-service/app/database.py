import os
import time

from sqlmodel import SQLModel, create_engine, Session
from sqlalchemy.exc import OperationalError

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./local.db")

# echo=False en production (cf. TD5 : echo=True affiche toutes les requêtes SQL)
engine = create_engine(DATABASE_URL, echo=False, pool_pre_ping=True)


def get_db():
    """Fournit une session SQLModel (cf. TD5 : Session(engine))."""
    with Session(engine) as session:
        yield session


def init_db(retries: int = 30, delay: int = 2):
    """Crée les tables (SQLModel.metadata.create_all) en attendant que la base soit prête.

    Au démarrage de la stack, PostgreSQL n'accepte pas encore les connexions :
    on réessaie plusieurs fois avant d'abandonner (évite le crash « Connection refused »).
    """
    last_error = None
    for attempt in range(1, retries + 1):
        try:
            SQLModel.metadata.create_all(engine)
            print("[db] Schéma synchronisé, base prête.")
            return
        except OperationalError as exc:
            last_error = exc
            print(f"[db] Base indisponible (tentative {attempt}/{retries}), nouvel essai dans {delay}s…")
            time.sleep(delay)
    print("[db] Impossible de joindre la base après plusieurs tentatives.")
    raise last_error
