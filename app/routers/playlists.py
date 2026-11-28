from fastapi import APIRouter, Depends, HTTPException
from app.database import db
from app.core.dependencies import get_current_user
from app.models.schemas import PlaylistCreate
import uuid, firebase_admin.firestore

router = APIRouter(prefix="/playlists", tags=["Playlists"])

@router.post("/")
def create_playlist(data: PlaylistCreate, user=Depends(get_current_user)):
    pid = str(uuid.uuid4())
    db.collection("playlists").document(pid).set({
        "user_id": user["id"],
        "name": data.name,
        "video_ids": data.video_ids,
        "created_at": firebase_admin.firestore.SERVER_TIMESTAMP,
    })
    return {"id": pid}

@router.get("/")
def list_playlists(user=Depends(get_current_user)):
    docs = db.collection("playlists").where("user_id", "==", user["id"]).stream()
    return [{"id": d.id, **d.to_dict()} for d in docs]

@router.delete("/{playlist_id}")
def delete_playlist(playlist_id: str, user=Depends(get_current_user)):
    doc = db.collection("playlists").document(playlist_id).get()
    if not doc.exists or doc.to_dict()["user_id"] != user["id"]:
        raise HTTPException(status_code=403, detail="Not allowed")
    db.collection("playlists").document(playlist_id).delete()
    return {"message": "Deleted"}