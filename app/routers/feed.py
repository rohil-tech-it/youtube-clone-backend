from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from firebase_admin import firestore
from pydantic import BaseModel, Field

import app.database  # noqa: F401  (makes sure Firebase is initialised)
from app.core.dependencies import get_current_user   # adjust name or path if different
from app.services import recommender as rec

db = firestore.client()
router = APIRouter(tags=["Feed"])
DESC = firestore.Query.DESCENDING


def _uid(user) -> str:
    """Works whether your user object uses id, uid or user_id."""
    if isinstance(user, dict):
        return user.get("id") or user.get("uid") or user.get("user_id")
    return getattr(user, "id", None) or getattr(user, "uid", None)


def _doc(d):
    x = d.to_dict() or {}
    x["id"] = d.id
    return x


def _out(v):
    v = dict(v)
    if v.get("created_at"):
        v["created_at"] = v["created_at"].isoformat()
    return v


def _ids(path):
    return {d.id for d in db.collection(path).stream()}


def _load_state(uid):
    now = datetime.now(timezone.utc)
    history = []
    q = (db.collection(f"users/{uid}/watch_history")
         .order_by("created_at", direction=DESC).limit(100))
    for d in q.stream():
        h = d.to_dict()
        h["age_days"] = (now - h["created_at"]).days
        history.append(h)
    seen = db.document(f"users/{uid}/state/impressions").get()
    return {
        "history": history,
        "subscribed": _ids(f"users/{uid}/subscriptions"),
        "hidden": _ids(f"users/{uid}/not_interested"),
        "blocked": _ids(f"users/{uid}/blocked_channels"),
        "seen": (seen.to_dict() or {}).get("counts", {}) if seen.exists else {},
    }

def _public(order_field, limit, is_short=False, category=None):
    def run():
        q = (db.collection("videos").where("visibility", "==", "Public")
             .where("is_short", "==", is_short))
        if category:
            q = q.where("category", "==", category)
        return [_doc(d) for d in q.order_by(order_field, direction=DESC).limit(limit).stream()]

    return _cached(("public", order_field, limit, is_short, category), 60, run)

def _gather(profile, is_short=False):
    """Candidate generation: fresh + popular + the user's top interests."""
    pool = {v["id"]: v for v in _public("created_at", 200, is_short)}
    for v in _public("views", 50, is_short):
        pool.setdefault(v["id"], v)
    top = sorted(profile["category"], key=profile["category"].get, reverse=True)[:2]
    for c in top:
        for v in _public("views", 50, is_short, category=c):
            pool.setdefault(v["id"], v)
    return list(pool.values())


def _allowed(v, s):
    return (v["id"] not in s["hidden"] and v.get("channel_id") not in s["blocked"]
            and not v.get("flagged") and not v.get("age_restricted"))


# ---------------- Feeds ----------------
@router.get("/feed/home")
def home(limit: int = 20, user=Depends(get_current_user)):
    s = _load_state(_uid(user))
    profile = rec.build_profile(s["history"])
    cands = [v for v in _gather(profile) if _allowed(v, s)]
    ranked = rec.diversify(rec.rank(cands, profile, s["subscribed"], s["seen"]))
    fresh_pool = [v for v in cands if v.get("impressions", 0) < 100]
    return [_out(v) for v in rec.add_exploration(ranked, fresh_pool)[:limit]]


@router.get("/feed/next/{video_id}")
def watch_next(video_id: str, limit: int = 15, user=Depends(get_current_user)):
    cur = db.collection("videos").document(video_id).get()
    if not cur.exists:
        raise HTTPException(404, "Video not found")
    s = _load_state(_uid(user))
    profile = rec.build_profile(s["history"])
    cands = [v for v in _gather(profile) if _allowed(v, s) and v["id"] != video_id]
    ranked = rec.rank(cands, profile, s["subscribed"], s["seen"], context=_doc(cur))
    return [_out(v) for v in rec.diversify(ranked)[:limit]]


@router.get("/feed/shorts")
def shorts(limit: int = 10, user=Depends(get_current_user)):
    s = _load_state(_uid(user))
    profile = rec.build_profile(s["history"])
    cands = [v for v in _gather(profile, is_short=True) if _allowed(v, s)]
    return [_out(v) for v in rec.rank_shorts(cands, profile, s["seen"])[:limit]]


# ---------------- Events ----------------
class WatchEvent(BaseModel):
    video_id: str
    watch_seconds: float = Field(ge=0, le=86400)
    duration_seconds: float = Field(gt=0, le=86400)
    source: Literal["home", "search", "watch_next", "shorts",
                    "subscriptions", "channel"] = "home"
    liked: bool = False


@router.post("/events/watch")
def watch_event(e: WatchEvent, user=Depends(get_current_user)):
    uid = _uid(user)
    ref = db.collection("videos").document(e.video_id)
    snap = ref.get()
    if not snap.exists:
        raise HTTPException(404, "Video not found")
    v = snap.to_dict()
    pct = min(e.watch_seconds / e.duration_seconds, 1.0)

    # A view counts once per user per 30 minutes, only after a meaningful watch,
    # and never for the owner (basic fake-engagement protection).
    counted = False
    if uid != v.get("channel_id") and e.watch_seconds >= min(30, 0.5 * e.duration_seconds):
        vref = db.document(f"users/{uid}/viewed/{e.video_id}")
        last = vref.get()
        now = datetime.now(timezone.utc)
        if not last.exists or (now - last.to_dict()["at"]).total_seconds() > 1800:
            vref.set({"at": now})
            counted = True

    updates = {
        "clicks": firestore.Increment(1),
        "watch_count": firestore.Increment(1),
        "watch_pct_sum": firestore.Increment(pct),
        "watch_seconds_total": firestore.Increment(e.watch_seconds),
    }
    if counted:
        updates["views"] = firestore.Increment(1)
    if e.source == "shorts" and e.watch_seconds >= 2:      # 2s = did not swipe away
        updates["shorts_viewed"] = firestore.Increment(1)
    ref.update(updates)

    # Personal history is saved only when the user has not paused it.
    settings = db.document(f"users/{uid}/state/settings").get().to_dict() or {}
    if not settings.get("watch_history_paused"):
        db.collection(f"users/{uid}/watch_history").add({
            "video_id": e.video_id, "category": v.get("category"),
            "channel_id": v.get("channel_id"), "percent_viewed": pct,
            "liked": e.liked, "source": e.source,
            "created_at": firestore.SERVER_TIMESTAMP,
        })
    return {"counted_view": counted}


class Impressions(BaseModel):
    video_ids: list[str] = Field(max_length=50)


@router.post("/events/impressions")
def impressions(body: Impressions, user=Depends(get_current_user)):
    ids = set(body.video_ids)
    batch = db.batch()
    for vid in ids:
        batch.update(db.collection("videos").document(vid),
                     {"impressions": firestore.Increment(1)})
    batch.set(db.document(f"users/{_uid(user)}/state/impressions"),
              {"counts": {vid: firestore.Increment(1) for vid in ids}}, merge=True)
    batch.commit()
    return {"ok": True}


# ---------------- Feedback + privacy ----------------
@router.post("/feedback/not-interested/{video_id}")
def not_interested(video_id: str, user=Depends(get_current_user)):
    db.document(f"users/{_uid(user)}/not_interested/{video_id}").set(
        {"at": firestore.SERVER_TIMESTAMP})
    return {"ok": True}


@router.post("/feedback/block-channel/{channel_id}")
def block_channel(channel_id: str, user=Depends(get_current_user)):
    db.document(f"users/{_uid(user)}/blocked_channels/{channel_id}").set(
        {"at": firestore.SERVER_TIMESTAMP})
    return {"ok": True}


class Privacy(BaseModel):
    watch_history_paused: bool


@router.put("/me/privacy")
def set_privacy(body: Privacy, user=Depends(get_current_user)):
    db.document(f"users/{_uid(user)}/state/settings").set(
        {"watch_history_paused": body.watch_history_paused}, merge=True)
    return {"ok": True}