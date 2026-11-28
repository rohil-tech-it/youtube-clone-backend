
"""
File location:
backend/app/routers/media.py

Flow:
  POST /media/sign
      -> Generate Cloudinary upload signature (login required)

  POST /media/complete
      -> Verify ownership, rights, text, duplicate video
      -> Save Firestore document as checking
      -> Run video and thumbnail moderation in background

MODERATION_MODE (.env):
  auto   = Doubtful videos become Unlisted / limited
  manual = Doubtful videos become Pending for admin review
"""

import logging
import os
import threading
import time
from pathlib import Path
from typing import Literal

import cloudinary
import cloudinary.api
import cloudinary.uploader
import cloudinary.utils

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from firebase_admin import firestore
from google.cloud.firestore_v1.base_query import FieldFilter
from pydantic import BaseModel, Field

from app import moderation
from app.core.dependencies import get_current_user
from app.database import db


# ---------------------------------------------------------------
# Logging
# ---------------------------------------------------------------

log = logging.getLogger("uvicorn.error")


# ---------------------------------------------------------------
# Upload directory
# Required by main.py
# ---------------------------------------------------------------

BASE_DIR = Path(__file__).resolve().parents[2]

UPLOAD_DIR = str(BASE_DIR / "uploads")

os.makedirs(UPLOAD_DIR, exist_ok=True)


# ---------------------------------------------------------------
# Cloudinary configuration
# ---------------------------------------------------------------

CLOUD = os.getenv("CLOUDINARY_CLOUD_NAME")

cloudinary.config(
    cloud_name=CLOUD,
    api_key=os.getenv("CLOUDINARY_API_KEY"),
    api_secret=os.getenv("CLOUDINARY_API_SECRET"),
    secure=True,
)

AUTO = os.getenv("MODERATION_MODE", "auto").lower() == "auto"

router = APIRouter(tags=["Media"])


# ---------------------------------------------------------------
# Cloudinary URLs
# ---------------------------------------------------------------

def video_url(public_id: str) -> str:
    """
    Fixed video transformation.
    Uses MP4 + H264 for browser compatibility.
    """

    return (
        f"https://res.cloudinary.com/{CLOUD}/video/upload/"
        f"f_mp4,vc_h264,q_auto/{public_id}.mp4"
    )


def thumb_url(public_id: str) -> str:
    """
    Generate a video thumbnail.
    """

    return (
        f"https://res.cloudinary.com/{CLOUD}/video/upload/"
        f"so_0,c_fill,w_640,h_360,q_auto,f_jpg/"
        f"{public_id}.jpg"
    )


# ---------------------------------------------------------------
# Duration formatter
# ---------------------------------------------------------------

def fmt_duration(secs: int) -> str:
    h, rem = divmod(secs, 3600)
    m, s = divmod(rem, 60)

    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


# ---------------------------------------------------------------
# Delete Cloudinary asset
# ---------------------------------------------------------------

def _drop(
    public_id: str,
    resource_type: str = "video",
):
    """
    Deletes a Cloudinary file.
    Errors are logged but ignored.
    """

    try:
        cloudinary.uploader.destroy(
            public_id,
            resource_type=resource_type,
            invalidate=True,
        )

    except Exception:
        log.warning(
            "Could not delete %s from Cloudinary",
            public_id,
        )


# ---------------------------------------------------------------
# Cloudinary upload signature
# POST /media/sign
# ---------------------------------------------------------------

@router.post("/media/sign")
def sign_upload(
    user=Depends(get_current_user),
):
    if not CLOUD:
        raise HTTPException(
            status_code=500,
            detail="Cloudinary is not configured",
        )

    api_secret = os.getenv("CLOUDINARY_API_SECRET")

    if not api_secret:
        raise HTTPException(
            status_code=500,
            detail="Cloudinary API secret is missing",
        )

    ts = int(time.time())

    folder = f"minitube/videos/{user['id']}"

    signature = cloudinary.utils.api_sign_request(
        {
            "folder": folder,
            "timestamp": ts,
        },
        api_secret,
    )

    return {
        "cloudName": CLOUD,
        "apiKey": os.getenv("CLOUDINARY_API_KEY"),
        "timestamp": ts,
        "folder": folder,
        "signature": signature,
    }


# ---------------------------------------------------------------
# Complete upload request model
# ---------------------------------------------------------------

class CompleteUpload(BaseModel):

    public_id: str

    title: str = Field(
        min_length=1,
        max_length=120,
    )

    description: str = Field(
        "",
        max_length=5000,
    )

    category: str

    visibility: Literal[
        "Public",
        "Unlisted",
        "Private",
    ] = "Public"

    is_short: bool = False

    rights_confirmed: bool = False

    age_restricted: bool = False

    thumb_url: str | None = None

    thumb_public_id: str | None = None


# ---------------------------------------------------------------
# Duplicate video detection
# ---------------------------------------------------------------

def _duplicate_check(
    file_hash: str | None,
    uid: str,
) -> tuple[str, str] | None:

    """
    Checks whether the same video was rejected previously
    or already uploaded on another channel.
    """

    if not file_hash:
        return None

    docs = (
        db.collection("videos")
        .where(
            filter=FieldFilter(
                "fileHash",
                "==",
                file_hash,
            )
        )
        .limit(10)
        .stream()
    )

    other_channel = False

    for doc in docs:

        data = doc.to_dict() or {}

        if data.get("status") == "rejected":

            return (
                "reject",
                "This video was rejected before and cannot be uploaded again",
            )

        if data.get("channelId") != uid:
            other_channel = True

    if other_channel:

        return (
            "review",
            "The same video already exists on another channel",
        )

    return None


# ---------------------------------------------------------------
# Video moderation with retry
# ---------------------------------------------------------------

def _check_with_retry(
    public_id: str,
) -> dict:

    """
    Retries moderation 3 times if the model or network fails.
    """

    for attempt in range(3):

        try:
            return moderation.check_video(public_id)

        except Exception as error:

            log.warning(
                "Moderation attempt %s failed: %s",
                attempt + 1,
                error,
            )

            time.sleep(4)

    return {
        "decision": "review",
        "reason": "The automatic check could not run",
        "score": None,
        "sexy": None,
    }


# ---------------------------------------------------------------
# Moderation ranking
# ---------------------------------------------------------------

_RANK = {
    "safe": 0,
    "review": 1,
    "reject": 2,
}


# ---------------------------------------------------------------
# Background moderation
# ---------------------------------------------------------------

def _moderate(
    video_id: str,
    public_id: str,
    requested: str,
    force_review: str | None,
    custom_thumb_url: str | None = None,
    custom_thumb_pid: str | None = None,
):
    """
    Runs after the upload response has been sent.
    """

    ref = db.collection("videos").document(video_id)

    video_result = _check_with_retry(public_id)

    # -----------------------------------------------------------
    # Check custom thumbnail
    # -----------------------------------------------------------

    if custom_thumb_url:

        try:

            thumb_result = moderation.check_image(
                custom_thumb_url
            )

        except Exception:

            thumb_result = {
                "decision": "review",
                "reason": "The thumbnail could not be checked",
                "score": None,
                "sexy": None,
            }

        if (
            _RANK[thumb_result["decision"]]
            > _RANK[video_result["decision"]]
        ):

            video_result = {
                **video_result,
                "decision": thumb_result["decision"],
                "reason": thumb_result["reason"],
            }

    decision = video_result["decision"]

    reason = video_result["reason"]

    # -----------------------------------------------------------
    # Force review if required
    # -----------------------------------------------------------

    if decision == "safe" and force_review:

        decision = "review"

        reason = force_review

    log.info(
        "moderation video=%s decision=%s score=%s sexy=%s mode=%s",
        video_id,
        decision,
        video_result.get("score"),
        video_result.get("sexy"),
        "auto" if AUTO else "manual",
    )

    base = {
        "modScore": video_result.get("score"),
        "modSexy": video_result.get("sexy"),
    }

    # -----------------------------------------------------------
    # SAFE
    # -----------------------------------------------------------

    if decision == "safe":

        ref.update({
            **base,
            "status": "ready",
            "visibility": requested,
        })

    # -----------------------------------------------------------
    # REVIEW
    # -----------------------------------------------------------

    elif decision == "review":

        if AUTO:

            limited = (
                "Private"
                if requested == "Private"
                else "Unlisted"
            )

            ref.update({
                **base,
                "status": "limited",
                "visibility": limited,
                "limitedReason": reason,
                "ageRestricted": True,
            })

        else:

            ref.update({
                **base,
                "status": "review",
                "visibility": "Pending",
                "reviewReason": reason,
            })

    # -----------------------------------------------------------
    # REJECT
    # -----------------------------------------------------------

    else:

        ref.update({
            **base,
            "status": "rejected",
            "visibility": "Private",
            "rejectReason": reason,
            "videoUrl": "",
            "thumbUrl": "",
        })

        _drop(public_id)

        if custom_thumb_pid:

            _drop(
                custom_thumb_pid,
                "image",
            )


# ---------------------------------------------------------------
# Complete upload
# POST /media/complete
# ---------------------------------------------------------------

@router.post("/media/complete")
def complete_upload(
    body: CompleteUpload,
    background: BackgroundTasks,
    user=Depends(get_current_user),
):

    uid = user["id"]

    # -----------------------------------------------------------
    # Verify asset ownership
    # -----------------------------------------------------------

    expected_prefix = f"minitube/videos/{uid}/"

    if not body.public_id.startswith(expected_prefix):

        raise HTTPException(
            status_code=403,
            detail="This asset does not belong to you",
        )

    # -----------------------------------------------------------
    # Rights confirmation
    # -----------------------------------------------------------

    if not body.rights_confirmed:

        _drop(body.public_id)

        raise HTTPException(
            status_code=400,
            detail="Please confirm that you own the rights to this video",
        )

    # -----------------------------------------------------------
    # Text moderation
    # -----------------------------------------------------------

    text_decision, text_reason = moderation.check_text(
        body.title,
        body.description,
    )

    if text_decision == "reject":

        _drop(body.public_id)

        raise HTTPException(
            status_code=400,
            detail=text_reason,
        )

    force_review = None

    if text_decision == "review":

        if AUTO:

            _drop(body.public_id)

            raise HTTPException(
                status_code=400,
                detail=(
                    f"{text_reason}. "
                    "Please change the title / description and upload again"
                ),
            )

        force_review = text_reason

    # -----------------------------------------------------------
    # Get Cloudinary video information
    # -----------------------------------------------------------

    try:

        asset = cloudinary.api.resource(
            body.public_id,
            resource_type="video",
        )

    except Exception:

        raise HTTPException(
            status_code=404,
            detail="Uploaded video was not found",
        )

    # -----------------------------------------------------------
    # Duplicate detection
    # -----------------------------------------------------------

    file_hash = asset.get("etag")

    duplicate = _duplicate_check(
        file_hash,
        uid,
    )

    if duplicate:

        if duplicate[0] == "reject" or AUTO:

            _drop(body.public_id)

            raise HTTPException(
                status_code=400,
                detail=duplicate[1],
            )

        force_review = force_review or duplicate[1]

    # -----------------------------------------------------------
    # Validate custom thumbnail
    # -----------------------------------------------------------

    custom_thumb = None

    if (
        body.thumb_url
        and CLOUD
        and body.thumb_url.startswith(
            f"https://res.cloudinary.com/{CLOUD}/"
        )
    ):

        custom_thumb = body.thumb_url

    # -----------------------------------------------------------
    # User profile
    # -----------------------------------------------------------

    profile = (
        db.collection("users")
        .document(uid)
        .get()
        .to_dict()
        or {}
    )

    # -----------------------------------------------------------
    # Create video document
    # -----------------------------------------------------------

    ref = db.collection("videos").document()

    ref.set({

        "title": body.title.strip(),

        "description": body.description.strip(),

        "category": body.category,

        "visibility": "Pending",

        "requestedVisibility": body.visibility,

        "status": "checking",

        "isShort": body.is_short,

        "ageRestricted": body.age_restricted,

        "rightsConfirmed": True,

        "fileHash": file_hash,

        "reportCount": 0,

        "publicId": body.public_id,

        "videoUrl": video_url(body.public_id),

        "thumbUrl": (
            custom_thumb
            or thumb_url(body.public_id)
        ),

        "duration": fmt_duration(
            int(asset.get("duration") or 0)
        ),

        "channelId": uid,

        "channelName": profile.get(
            "name",
            "User",
        ),

        "channelAvatar": profile.get(
            "avatar",
            "",
        ),

        "views": 0,

        "likes": 0,

        "dislikes": 0,

        "commentsCount": 0,

        "flagged": False,

        "createdAt": firestore.SERVER_TIMESTAMP,

    })

    # -----------------------------------------------------------
    # Update user video count
    # -----------------------------------------------------------

    db.collection("users").document(uid).set(
        {
            "videosCount": firestore.Increment(1),
        },
        merge=True,
    )

    # -----------------------------------------------------------
    # Run moderation in background
    # -----------------------------------------------------------

    background.add_task(
        _moderate,
        ref.id,
        body.public_id,
        body.visibility,
        force_review,
        custom_thumb,
        body.thumb_public_id,
    )

    return {
        "id": ref.id,
        "videoUrl": video_url(body.public_id),
        "status": "checking",
    }


# ---------------------------------------------------------------
# Recover videos stuck in checking status
# ---------------------------------------------------------------

def _recover_stuck():

    """
    After server restart, re-check videos that have been
    stuck in checking status for more than 5 minutes.
    """

    time.sleep(20)

    try:

        cutoff = time.time() - 300

        docs = (
            db.collection("videos")
            .where(
                filter=FieldFilter(
                    "status",
                    "==",
                    "checking",
                )
            )
            .stream()
        )

        for doc in docs:

            data = doc.to_dict() or {}

            created = data.get("createdAt")

            if (
                created is not None
                and created.timestamp() > cutoff
            ):

                continue

            public_id = data.get("publicId")

            if public_id:

                log.info(
                    "Recovering stuck video %s",
                    doc.id,
                )

                _moderate(
                    doc.id,
                    public_id,
                    data.get(
                        "requestedVisibility",
                        "Public",
                    ),
                    None,
                )

    except Exception:

        log.exception(
            "recover_stuck failed"
        )


# ---------------------------------------------------------------
# Start recovery thread
# ---------------------------------------------------------------

threading.Thread(
    target=_recover_stuck,
    daemon=True,
).start()
