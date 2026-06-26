import os
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from jose import jwt, JWTError

SECRET_KEY = os.getenv("SECRET_KEY", "change-me")
ALGORITHM = "HS256"

bearer = HTTPBearer(auto_error=True)


class CurrentUser:
    def __init__(self, user_id: int, role: str, email: str, name: str):
        self.id = user_id
        self.role = role
        self.email = email
        self.name = name


def get_current_user(creds: HTTPAuthorizationCredentials = Depends(bearer)) -> CurrentUser:
    try:
        payload = jwt.decode(creds.credentials, SECRET_KEY, algorithms=[ALGORITHM])
        return CurrentUser(
            user_id=int(payload["sub"]),
            role=payload.get("role", "client"),
            email=payload.get("email", ""),
            name=payload.get("name", ""),
        )
    except (JWTError, KeyError, ValueError):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Jeton invalide.")


def require_agent(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
    if user.role != "agent":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Accès réservé aux agents.")
    return user
