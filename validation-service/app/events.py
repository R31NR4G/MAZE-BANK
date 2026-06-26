import os
import json
from datetime import datetime, timezone

import nats

NATS_URL = os.getenv("NATS_URL", "nats://nats:4222")
SERVICE_NAME = os.getenv("SERVICE_NAME", "service")

_nc = None


async def connect():
    """Connexion au broker NATS au démarrage du service."""
    global _nc
    try:
        _nc = await nats.connect(NATS_URL)
        print(f"[{SERVICE_NAME}] Connecté à NATS ({NATS_URL})")
    except Exception as exc:  # le service doit démarrer même si NATS est lent
        print(f"[{SERVICE_NAME}] NATS indisponible au démarrage : {exc}")


async def close():
    if _nc is not None:
        try:
            await _nc.drain()
        except Exception:
            pass


async def publish_log(level: str, action: str, message: str, **extra):
    """Publie un log applicatif sur le sujet logs.<service>."""
    if _nc is None:
        return
    payload = {
        "service": SERVICE_NAME,
        "level": level,
        "action": action,
        "message": message,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        **extra,
    }
    try:
        await _nc.publish(f"logs.{SERVICE_NAME}", json.dumps(payload).encode())
    except Exception as exc:
        print(f"[{SERVICE_NAME}] Échec publication log : {exc}")
