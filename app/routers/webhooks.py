from fastapi import APIRouter, Request, HTTPException
from app.database import db
from app.config import settings
import hmac, hashlib

router = APIRouter(prefix="/webhooks", tags=["Webhooks"])

@router.post("/cloudflare")
async def cloudflare_webhook(request: Request):
    body = await request.body()
    signature = request.headers.get("Webhook-Signature", "")
    expected = hmac.new(
        settings.CLOUDFLARE_WEBHOOK_SECRET.encode(),
        body,
        hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(signature, expected):
        raise HTTPException(status_code=401, detail="Invalid signature")
    data = await request.json()
    if data.get("status", {}).get("state") == "ready":
        uid = data["uid"]
        videos = db.collection("videos").where("video_uid", "==", uid).limit(1).get()
        if videos:
            doc = videos[0]
            doc.reference.update({
                "status": "published",
                "playback_url": data.get("playback", {}).get("hls", ""),
            })
    return {"status": "ok"}