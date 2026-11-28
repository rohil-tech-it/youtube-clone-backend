"""
Upload auto-checks (own code, no paid add-on)

  check_text()   - banned words in title / description
  check_video()  - frames from the Cloudinary video -> NSFW image model
  check_image()  - custom thumbnail -> NSFW image model

Put this file at: backend/app/moderation.py
"""
import logging
import os
import re
import tempfile
import threading

import requests

log = logging.getLogger("uvicorn.error")

# Thresholds (change in .env, then restart uvicorn)
REJECT_AT = float(os.getenv("NSFW_REJECT", "0.90"))  # above = auto reject
REVIEW_AT = float(os.getenv("NSFW_REVIEW", "0.50"))  # above = doubt (limited / admin)
SEXY_AT = float(os.getenv("NSFW_SEXY", "0.85"))      # suggestive content = doubt
FRAMES = max(3, int(os.getenv("NSFW_FRAMES", "8")))

# Any of these in title / description = upload blocked.
# ("18+" is NOT here on purpose: the upload form has its own 18+ switch.)
ADULT_WORDS = [
    "porn", "xxx", "nsfw", "nude", "naked", "onlyfans", "erotic",
    "sex video", "blue film",
]
# Any of these = copyright / piracy suspicion
PIRACY_WORDS = [
    "full movie", "full episode", "leaked", "hdrip", "camrip", "web series download",
    "free download", "tamilrockers", "tamilyogi", "movierulz", "isaimini",
]


def _hits(text: str, words: list[str]) -> list[str]:
    t = text.lower()
    return [w for w in words if re.search(rf"(?<!\w){re.escape(w)}(?!\w)", t)]


def check_text(title: str, description: str) -> tuple[str, str]:
    """-> ('ok' | 'review' | 'reject', reason)"""
    text = f"{title}\n{description}"
    bad = _hits(text, ADULT_WORDS)
    if bad:
        return "reject", f"The title or description contains words that are not allowed: {', '.join(bad)}"
    piracy = _hits(text, PIRACY_WORDS)
    if piracy:
        return "review", f"The title or description looks like pirated content: {', '.join(piracy)}"
    return "ok", ""


# ---------------- NSFW model ----------------
_model = None
_load_lock = threading.Lock()
_infer_lock = threading.Lock()


def _get_model():
    global _model
    if _model is None:
        with _load_lock:
            if _model is None:
                import nsfwpy

                _model = nsfwpy.load_model()
    return _model


def preload():
    """Optional: call once at server start so the first upload is not slow."""
    _get_model()


def _classify(path: str):
    model = _get_model()
    with _infer_lock:
        try:
            return model.classify(path, top_k=5)
        except TypeError:
            return model.classify(path)


def _scores(result) -> tuple[float, float]:
    """-> (explicit score = porn + hentai, sexy score). Accepts the common result shapes."""
    probs: dict[str, float] = {}
    if isinstance(result, dict) and "predictions" not in result and all(
        isinstance(v, (int, float)) for v in result.values()
    ):
        probs = {str(k).lower(): float(v) for k, v in result.items()}
    else:
        items = result.get("predictions", []) if isinstance(result, dict) else result
        for r in items:
            name = r.get("className") or r.get("class") or r.get("label") or r.get("name")
            p = r.get("probability", r.get("score", r.get("confidence", 0)))
            probs[str(name).lower()] = float(p)
    return probs.get("porn", 0.0) + probs.get("hentai", 0.0), probs.get("sexy", 0.0)


def _frame_url(public_id: str, pct: int) -> str:
    cloud = os.getenv("CLOUDINARY_CLOUD_NAME")
    return (
        f"https://res.cloudinary.com/{cloud}/video/upload/"
        f"so_{pct}p,w_448,c_limit,q_auto,f_jpg/{public_id}.jpg"
    )


def _score_url(url: str) -> tuple[float, float] | None:
    try:
        r = requests.get(url, timeout=20)
    except requests.RequestException:
        return None
    if r.status_code != 200 or not r.content:
        return None
    with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as f:
        f.write(r.content)
        path = f.name
    try:
        return _scores(_classify(path))
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def _decide(worst: float, sexy: float, checked: int, need: int) -> dict:
    out = {"score": round(worst, 3), "sexy": round(sexy, 3)}
    if checked < need:
        return {**out, "decision": "review", "reason": "The video frames could not be checked"}
    if worst >= REJECT_AT:
        return {**out, "decision": "reject", "reason": "Adult (18+) content was detected"}
    if worst >= REVIEW_AT:
        return {**out, "decision": "review", "reason": "The video may contain adult content"}
    if sexy >= SEXY_AT:
        return {**out, "decision": "review", "reason": "The video may contain suggestive content"}
    return {**out, "decision": "safe", "reason": ""}


def check_video(public_id: str) -> dict:
    """-> {'decision': 'safe'|'review'|'reject', 'reason': str, 'score': float, 'sexy': float}"""
    worst, worst_sexy, checked = 0.0, 0.0, 0
    for i in range(FRAMES):
        pct = int(100 * (i + 0.5) / FRAMES)
        s = _score_url(_frame_url(public_id, pct))
        if s is None:
            continue
        worst = max(worst, s[0])
        worst_sexy = max(worst_sexy, s[1])
        checked += 1
    return _decide(worst, worst_sexy, checked, need=3)


def check_image(url: str) -> dict:
    """Same result shape, for a custom thumbnail."""
    s = _score_url(url)
    if s is None:
        return {"decision": "review", "reason": "The thumbnail could not be checked", "score": None, "sexy": None}
    return _decide(s[0], s[1], 1, need=1)