from fastapi import APIRouter, Depends
from app.database import db
from app.core.dependencies import get_current_user
from app.models.schemas import HistoryCreate
import firebase_admin.firestore

router = APIRouter(prefix="/history", tags=["Watch History"])

@router.post("/")
def add_history(data: HistoryCreate, user=Depends(get_current_user)):
    history_id = f"{user['id']}_{data.video_id}"
    db.collection("watch_history").document(history_id).set({
        "user_id": user["id"],
        "video_id": data.video_id,
        "progress_seconds": data.progress_seconds,
        "watched_at": firebase_admin.firestore.SERVER_TIMESTAMP,
    })
    return {"message": "History saved"}

@router.get("/")
def get_history(user=Depends(get_current_user)):
    docs = db.collection("watch_history").where("user_id", "==", user["id"]).stream()
    return [{"id": d.id, **d.to_dict()} for d in docs]