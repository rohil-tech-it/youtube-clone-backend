"""Makes every uploaded video playable in all browsers
(MP4, H.264 + AAC, index at the start of the file)."""
import json
import os
import shutil
import subprocess

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")


def _probe(path: str) -> dict:
    cmd = [
        FFPROBE, "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=codec_name,pix_fmt,width,height:format=duration",
        "-of", "json", path,
    ]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or "ffprobe failed")
    return json.loads(r.stdout or "{}")


def fmt_duration(secs: int) -> str:
    h, rem = divmod(secs, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def ensure_web_playable(path: str) -> tuple[str, int]:
    """Returns (final_path, duration_seconds). The final file always ends with .mp4,
    so build videoUrl from final_path, not from the original name."""
    if not (FFMPEG and FFPROBE):
        raise RuntimeError("ffmpeg/ffprobe is not installed or not on PATH")

    info = _probe(path)
    stream = (info.get("streams") or [{}])[0]
    duration = int(float((info.get("format") or {}).get("duration") or 0))
    ok = stream.get("codec_name") == "h264" and stream.get("pix_fmt") == "yuv420p"

    base, _ = os.path.splitext(path)
    out, tmp = base + ".mp4", base + ".web.tmp.mp4"

    if ok:
        # Fast remux, no re-encode: moves the index to the start so playback begins instantly
        cmd = [FFMPEG, "-y", "-i", path, "-c", "copy", "-movflags", "+faststart", tmp]
    else:
        cmd = [
            FFMPEG, "-y", "-i", path,
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
            "-pix_fmt", "yuv420p", "-vf", "scale='min(1920,iw)':-2",
            "-c:a", "aac", "-b:a", "128k",
            "-movflags", "+faststart", tmp,
        ]

    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise RuntimeError(r.stderr[-500:])

    os.replace(tmp, out)
    if out != path and os.path.exists(path):
        os.remove(path)
    return out, duration