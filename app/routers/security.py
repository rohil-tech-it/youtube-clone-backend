"""Authentication helpers: verify the Firebase ID token sent by the Flutter app."""
from typing import Optional

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from firebase_admin import auth as firebase_auth

# Importing the database module makes sure firebase_admin is initialised first.
from app.database import db

bearer_scheme = HTTPBearer(auto_error=False)


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(status_code=401, detail=detail, headers={"WWW-Authenticate": "Bearer"})


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
) -> dict:
    """Returns the signed-in user or raises 401 / 403."""
    if credentials is None or not credentials.credentials:
        raise _unauthorized("Missing bearer token")

    try:
        decoded = firebase_auth.verify_id_token(credentials.credentials)
    except firebase_auth.ExpiredIdTokenError:
        raise _unauthorized("Token expired, please sign in again")
    except Exception:
        raise _unauthorized("Invalid token")

    uid = decoded["uid"]
    snap = db.collection("users").document(uid).get()
    profile = snap.to_dict() if snap.exists else {}

    if profile.get("banned") is True:
        raise HTTPException(status_code=403, detail="Account suspended")

    return {
        "uid": uid,
        "email": decoded.get("email"),
        "name": profile.get("name") or decoded.get("name"),
        "role": profile.get("role", "user"),
        "profile": profile,
    }


def require_admin(user: dict = Depends(get_current_user)) -> dict:
    """Use on admin-only endpoints: Depends(require_admin)."""
    if user["role"] != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    return user