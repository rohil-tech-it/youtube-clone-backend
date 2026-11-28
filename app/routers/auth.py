from fastapi import APIRouter, HTTPException
from app.database import db
from app.models.schemas import RegisterRequest, LoginRequest, TokenResponse, RefreshRequest
from app.core.security import hash_password, verify_password, create_access_token, create_refresh_token, decode_token
import uuid, firebase_admin.firestore

router = APIRouter(prefix="/auth", tags=["Authentication"])

@router.post("/register", response_model=TokenResponse)
def register(data: RegisterRequest):
    existing = db.collection("users").where("email", "==", data.email).limit(1).get()
    if existing:
        raise HTTPException(status_code=400, detail="Email already registered")
    user_id = str(uuid.uuid4())
    db.collection("users").document(user_id).set({
        "name": data.name,
        "email": data.email,
        "password_hash": hash_password(data.password),
        "profile_image": "",
        "role": "user",
        "created_at": firebase_admin.firestore.SERVER_TIMESTAMP,
    })
    access = create_access_token({"sub": user_id})
    refresh = create_refresh_token({"sub": user_id})
    return TokenResponse(access_token=access, refresh_token=refresh)

@router.post("/login", response_model=TokenResponse)
def login(data: LoginRequest):
    users = db.collection("users").where("email", "==", data.email).limit(1).get()
    if not users:
        raise HTTPException(status_code=401, detail="Invalid credentials")
    user = users[0]
    udata = user.to_dict()
    if not verify_password(data.password, udata["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    access = create_access_token({"sub": user.id})
    refresh = create_refresh_token({"sub": user.id})
    return TokenResponse(access_token=access, refresh_token=refresh)

@router.post("/refresh", response_model=TokenResponse)
def refresh_token(data: RefreshRequest):
    payload = decode_token(data.refresh_token)
    if not payload or payload.get("type") != "refresh":
        raise HTTPException(status_code=401, detail="Invalid refresh token")
    user_id = payload.get("sub")
    access = create_access_token({"sub": user_id})
    refresh = create_refresh_token({"sub": user_id})
    return TokenResponse(access_token=access, refresh_token=refresh)