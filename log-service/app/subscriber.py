import os
import json
from datetime import datetime, timezone

import nats

from .database import engine
from . import models
from sqlmodel import Session

NATS_URL = os.getenv("NATS_URL", "nats://nats:4222")
_nc = None

_KNOWN = {"service", "level", "action", "message", "timestamp"}


def _parse_ts(value):
    if not value:
        return datetime.now(timezone.utc)
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except Exception:
        return datetime.now(timezone.utc)


async def _handler(msg):
    try:
        data = json.loads(msg.data.decode())
    except Exception:
        return
    db = Session(engine)
    try:
        extra = {k: v for k, v in data.items() if k not in _KNOWN}
        entry = models.LogEntry(
            service=data.get("service", "inconnu"),
            level=data.get("level", "INFO"),
            action=data.get("action", ""),
            message=data.get("message", ""),
            extra=json.dumps(extra) if extra else None,
            event_time=_parse_ts(data.get("timestamp")),
        )
        db.add(entry)
        db.commit()
    except Exception as exc:
        print(f"[log-service] Erreur d'enregistrement : {exc}")
        db.rollback()
    finally:
        db.close()


async def start():
    global _nc
    try:
        _nc = await nats.connect(NATS_URL)
        await _nc.subscribe("logs.>", cb=_handler)
        print(f"[log-service] Abonné à NATS ({NATS_URL}) sur le sujet 'logs.>'")
    except Exception as exc:
        print(f"[log-service] Connexion NATS impossible : {exc}")


async def stop():
    if _nc is not None:
        try:
            await _nc.drain()
        except Exception:
            pass
