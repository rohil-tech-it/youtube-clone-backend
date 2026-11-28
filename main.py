import importlib
import logging
import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

log = logging.getLogger("uvicorn.error")

app = FastAPI(title="MiniTube Backend", version="1.0.0")

# Development CORS (Flutter web runs on a different localhost port).
# Restrict allow_origins to your real domain before going to production.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Every module in app/routers that should be exposed.
# Note: video upload lives in media.py (POST /media/upload), not upload.py.
ROUTER_MODULES = [
    "auth",
    "users",
    "media",
    "videos",
    "engagement",
    "channels",
    "history",
    "playlists", 
    "feed", 
    "search",
    "admin",
    "notifications",
    "webhooks",
]

for _name in ROUTER_MODULES:
    _module = importlib.import_module(f"app.routers.{_name}")
    _router = getattr(_module, "router", None)
    if _router is None:
        # Empty or unfinished file: skip it instead of crashing the whole server.
        log.warning("app/routers/%s.py has no `router` - skipped", _name)
        continue
    app.include_router(_router)

# Serve uploaded videos and thumbnails at /files/...
# media.py saves files under its UPLOAD_DIR and returns URLs like
# {base}/files/videos/<uid>/<id>.mp4, so we must serve that same folder here.
_media = importlib.import_module("app.routers.media")
_upload_dir = getattr(_media, "UPLOAD_DIR")
os.makedirs(_upload_dir, exist_ok=True)
app.mount("/files", StaticFiles(directory=_upload_dir), name="files")
log.info("Serving uploads from %s at /files", os.path.abspath(_upload_dir))


@app.get("/")
def root():
    return {"message": "MiniTube backend running", "docs": "/docs"}