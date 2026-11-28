from fastapi import APIRouter, Depends
from app.database import db
from app.core.dependencies import get_current_user
import firebase_admin.firestore

router = APIRouter(prefix="/channels", tags=["Channels"])

@router.post("/{channel_id}/subscribe")
def subscribe(channel_id: str, user=Depends(get_current_user)):
    sub_id = f"{user['id']}_{channel_id}"
    ref = db.collection("subscriptions").document(sub_id)
    if ref.get().exists:
        ref.delete()
        return {"subscribed": False}
    ref.set({
        "subscriber_id": user["id"],
        "channel_id": channel_id,
        "created_at": firebase_admin.firestore.SERVER_TIMESTAMP,
    })
    return {"subscribed": True}

@router.get("/{channel_id}")
def channel_details(channel_id: str):
    user_doc = db.collection("users").document(channel_id).get()
    videos = db.collection("videos").where("user_id", "==", channel_id).where("status", "==", "published").stream()
    return {
        "channel": user_doc.to_dict() if user_doc.exists else {},
        "videos": [{"id": v.id, **v.to_dict()} for v in videos],
    }