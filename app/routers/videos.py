from fastapi import APIRouter, Depends, HTTPException, Query
from app.database import db
from app.core.dependencies import get_current_user
from app.models.schemas import VideoCreate, VideoUpdate
import uuid, firebase_admin.firestore

router = APIRouter(prefix="/videos", tags=["Videos"])

@router.post("/")
def create_video(data: VideoCreate, user=Depends(get_current_user)):
    video_id = str(uuid.uuid4())
    db.collection("videos").document(video_id).set({
        "user_id": user["id"],
        "title": data.title,
        "description": data.description,
        "video_uid": data.video_uid,
        "thumbnail_url": data.thumbnail_url,
        "category": data.category,
        "views": 0,
        "status": "draft",
        "created_at": firebase_admin.firestore.SERVER_TIMESTAMP,
    })
    return {"id": video_id, "message": "Video created (draft)"}

@router.get("/")
def list_videos(category: str = Query(None), limit: int = 20):
    query = db.collection("videos").where("status", "==", "published")
    if category:
        query = query.where("category", "==", category)
    docs = query.limit(limit).stream()
    return [{"id": d.id, **d.to_dict()} for d in docs]

@router.get("/{video_id}")
def get_video(video_id: str):
    doc = db.collection("videos").document(video_id).get()
    if not doc.exists:
        raise HTTPException(status_code=404, detail="Video not found")
    return {"id": video_id, **doc.to_dict()}

@router.put("/{video_id}")
def update_video(video_id: str, data: VideoUpdate, user=Depends(get_current_user)):
    doc = db.collection("videos").document(video_id).get()
    if not doc.exists:
        raise HTTPException(status_code=404, detail="Video not found")
    if doc.to_dict()["user_id"] != user["id"]:
        raise HTTPException(status_code=403, detail="You can only edit your own videos")
    updates = {k: v for k, v in data.dict().items() if v is not None}
    if updates:
        db.collection("videos").document(video_id).update(updates)
    return {"message": "Video updated"}

@router.delete("/{video_id}")
def delete_video(video_id: str, user=Depends(get_current_user)):
    doc = db.collection("videos").document(video_id).get()
    if not doc.exists:
        raise HTTPException(status_code=404, detail="Video not found")
    if doc.to_dict()["user_id"] != user["id"]:
        raise HTTPException(status_code=403, detail="You can only delete your own videos")
    db.collection("videos").document(video_id).delete()
    return {"message": "Video deleted"}