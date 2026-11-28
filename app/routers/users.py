from fastapi import APIRouter, Depends, HTTPException
from app.database import db
from app.core.dependencies import get_current_user
from app.models.schemas import UserUpdate
import firebase_admin.firestore

router = APIRouter(prefix="/users", tags=["Users"])

@router.get("/me")
def get_me(user=Depends(get_current_user)):
    user.pop("password_hash", None)
    return user

@router.put("/me")
def update_me(data: UserUpdate, user=Depends(get_current_user)):
    updates = {k: v for k, v in data.dict().items() if v is not None}
    if updates:
        db.collection("users").document(user["id"]).update(updates)
    return {"message": "Profile updated"}

@router.get("/{user_id}")
def get_user(user_id: str):
    doc = db.collection("users").document(user_id).get()
    if not doc.exists:
        raise HTTPException(status_code=404, detail="User not found")
    data = doc.to_dict()
    data.pop("password_hash", None)
    return {"id": user_id, **data}