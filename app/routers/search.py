from fastapi import APIRouter, Query
from app.database import db

router = APIRouter(prefix="/search", tags=["Search"])

@router.get("/")
def search(q: str = Query(..., min_length=1)):
    # Firestore la full-text search illa, so title prefix match
    videos = db.collection("videos").where("status", "==", "published").stream()
    results = []
    for v in videos:
        data = v.to_dict()
        if q.lower() in data.get("title", "").lower():
            results.append({"id": v.id, **data})
    return {"query": q, "results": results}

@router.get("/categories")
def categories():
    return {"categories": ["Music", "Gaming", "News", "Movies", "Sports", "General"]}