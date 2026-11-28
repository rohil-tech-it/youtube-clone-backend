from fastapi import APIRouter, Depends, HTTPException
from app.database import db
from app.core.dependencies import require_role

router = APIRouter(prefix="/admin", tags=["Admin"])

@router.get("/users")
def list_users(admin=Depends(require_role("admin"))):
    docs = db.collection("users").stream()
    result = []
    for d in docs:
        data = d.to_dict()
        data.pop("password_hash", None)
        result.append({"id": d.id, **data})
    return result

@router.get("/videos")
def list_all_videos(admin=Depends(require_role("admin"))):
    docs = db.collection("videos").stream()
    return [{"id": d.id, **d.to_dict()} for d in docs]

@router.post("/videos/{video_id}/approve")
def approve_video(video_id: str, admin=Depends(require_role("admin"))):
    db.collection("videos").document(video_id).update({"status": "published"})
    return {"message": "Video approved"}

@router.post("/videos/{video_id}/reject")
def reject_video(video_id: str, admin=Depends(require_role("admin"))):
    db.collection("videos").document(video_id).update({"status": "rejected"})
    return {"message": "Video rejected"}

@router.get("/reports")
def list_reports(admin=Depends(require_role("admin"))):
    docs = db.collection("reports").stream()
    return [{"id": d.id, **d.to_dict()} for d in docs]