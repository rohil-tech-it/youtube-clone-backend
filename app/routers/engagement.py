from fastapi import APIRouter, Depends, HTTPException
from app.database import db
from app.core.dependencies import get_current_user
from app.models.schemas import CommentCreate
import uuid, firebase_admin.firestore

router = APIRouter(tags=["Engagement"])

@router.post("/videos/{video_id}/like")
def like_video(video_id: str, user=Depends(get_current_user)):
    like_id = f"{user['id']}_{video_id}"
    ref = db.collection("likes").document(like_id)
    if ref.get().exists:
        ref.delete()
        return {"liked": False}
    ref.set({
        "user_id": user["id"],
        "video_id": video_id,
        "created_at": firebase_admin.firestore.SERVER_TIMESTAMP,
    })
    return {"liked": True}

@router.post("/videos/{video_id}/comments")
def add_comment(video_id: str, data: CommentCreate, user=Depends(get_current_user)):
    comment_id = str(uuid.uuid4())
    db.collection("comments").document(comment_id).set({
        "video_id": video_id,
        "user_id": user["id"],
        "text": data.text,
        "parent_id": data.parent_id,
        "created_at": firebase_admin.firestore.SERVER_TIMESTAMP,
    })
    return {"id": comment_id, "message": "Comment added"}

@router.get("/videos/{video_id}/comments")
def list_comments(video_id: str, limit: int = 50):
    docs = db.collection("comments").where("video_id", "==", video_id).limit(limit).stream()
    return [{"id": d.id, **d.to_dict()} for d in docs]