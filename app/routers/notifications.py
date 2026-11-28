from fastapi import APIRouter, Depends
from app.database import db
from app.core.dependencies import get_current_user
import uuid, firebase_admin.firestore

router = APIRouter(prefix="/notifications", tags=["Notifications"])

@router.get("/")
def my_notifications(user=Depends(get_current_user)):
    docs = db.collection("notifications").where("user_id", "==", user["id"]).stream()
    return [{"id": d.id, **d.to_dict()} for d in docs]

@router.post("/send")
def send_notification(user_id: str, title: str, body: str, admin=Depends(get_current_user)):
    nid = str(uuid.uuid4())
    db.collection("notifications").document(nid).set({
        "user_id": user_id,
        "title": title,
        "body": body,
        "read": False,
        "created_at": firebase_admin.firestore.SERVER_TIMESTAMP,
    })
    return {"id": nid}