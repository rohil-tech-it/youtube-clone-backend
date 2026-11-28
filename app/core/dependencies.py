from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from firebase_admin import auth as fb_auth, firestore

from app.core.security import decode_token
from app.database import db

security = HTTPBearer()


async def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials

    # 1) Backend's own access token (admin user, /auth/login)
    try:
        payload = decode_token(token)
    except Exception:
        payload = None

    if payload and payload.get("type") == "access":
        user_id = payload.get("sub")
        doc = db.collection("users").document(user_id).get()
        if not doc.exists:
            raise HTTPException(status_code=404, detail="User not found")
        return {"id": user_id, **doc.to_dict()}

    # 2) Firebase ID token (Flutter app: email login and Google sign-in)
    try:
        decoded = fb_auth.verify_id_token(token)
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
        )

    uid = decoded["uid"]
    ref = db.collection("users").document(uid)
    doc = ref.get()
    if not doc.exists:
        # First request from this Firebase user: create the profile
        email = decoded.get("email") or ""
        ref.set({
            "name": decoded.get("name") or (email.split("@")[0] or "User"),
            "email": email,
            "profile_image": decoded.get("picture", ""),
            "role": "user",                      # never trust a role sent by the client
            "created_at": firestore.SERVER_TIMESTAMP,
        })
        doc = ref.get()

    # role defaults to "user" if the Flutter profile doc has no role field
    return {"id": uid, "role": "user", **doc.to_dict()}


def require_role(*roles):
    async def checker(user=Depends(get_current_user)):
        if user.get("role") not in roles:
            raise HTTPException(status_code=403, detail="Insufficient permissions")
        return user
    return checker