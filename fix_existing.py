
import glob
import os

import app.database  # noqa: F401
from firebase_admin import firestore
from app.routers.media import UPLOAD_DIR, FFMPEG, faststart, poster

if not FFMPEG:
    raise SystemExit(
        "FFmpeg not found. Please close VS Code and reopen it."
    )

fdb = firestore.client()

for path in glob.glob(os.path.join(UPLOAD_DIR, "videos", "*", "*.*")):
    if ".tmp." in path:
        continue

    uid = os.path.basename(os.path.dirname(path))
    vid = os.path.splitext(os.path.basename(path))[0]

    faststart(path)
    print(vid, "-> Faststart optimization completed")

    ref = fdb.collection("videos").document(vid)
    snap = ref.get()

    if not snap.exists:
        print("   Firestore document not found. Skipping.")
        continue

    data = snap.to_dict()

    if data.get("thumbUrl"):
        print("   Thumbnail already exists.")
        continue

    tdir = os.path.join(UPLOAD_DIR, "thumbs", uid)
    os.makedirs(tdir, exist_ok=True)

    tpath = os.path.join(tdir, f"{vid}.jpg")

    if poster(path, tpath):
        base = data["videoUrl"].split("/files/")[0]
        ref.update({
            "thumbUrl": f"{base}/files/thumbs/{uid}/{vid}.jpg"
        })
        print("   Thumbnail generated successfully.")
    else:
        print("   Thumbnail generation failed.")
