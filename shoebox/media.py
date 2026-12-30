"""Serve photos, videos and voice messages out of the exports.

Small still pictures stand in for photos and videos in lists. They are made on first use and kept in the
data folder, as are copies of videos that the browser says it can't show."""
import hashlib
import os
import shutil
import subprocess
import threading
import warnings

try:
    from PIL import Image, ImageOps
    Image.MAX_IMAGE_PIXELS = 120_000_000
    warnings.simplefilter("error", Image.DecompressionBombWarning)
except ImportError:                       # previews are optional; the full photo is used instead
    Image = None

TYPES = {
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".gif": "image/gif", ".webp": "image/webp",
    ".heic": "image/heic", ".avif": "image/avif", ".bmp": "image/bmp", ".mp4": "video/mp4", ".m4v": "video/mp4",
    ".mov": "video/mp4", ".webm": "video/webm", ".aac": "audio/aac", ".m4a": "audio/mp4", ".mp3": "audio/mpeg",
    ".ogg": "audio/ogg", ".opus": "audio/ogg", ".wav": "audio/wav",
}
SIZE = 480
FFMPEG = shutil.which("ffmpeg")           # optional: without it, videos have no still picture
_busy = threading.Semaphore(3)
_converting = threading.Lock()
_jobs = {}


def locate(base, export, rel):
    """The real path of a file, or None when it is missing or would leave the exports folder."""
    root = os.path.realpath(base)
    path = os.path.realpath(os.path.join(root, export, rel))
    return path if path.startswith(root + os.sep) and os.path.isfile(path) else None


def sniff(path, kind):
    """Content type from the first bytes; Meta sometimes gives files the wrong extension."""
    try:
        with open(path, "rb") as handle:
            head = handle.read(16)
    except OSError:
        return None
    if head[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if head[:4] == b"GIF8":
        return "image/gif"
    if head[:4] == b"RIFF":
        return "image/webp" if head[8:12] == b"WEBP" else "audio/wav"
    if head[4:8] == b"ftyp":
        if head[8:12] in (b"heic", b"heix", b"mif1", b"heif"):
            return "image/heic"
        if head[8:12] == b"avif":
            return "image/avif"
        return "audio/mp4" if kind == "audio" or head[8:12] == b"M4A " else "video/mp4"
    if head[:4] == b"OggS":
        return "audio/ogg"
    if head[:4] == b"\x1aE\xdf\xa3":
        return "video/webm"
    # Anything unknown (HTML and SVG included) is only ever offered as a download.
    known = TYPES.get(os.path.splitext(path)[1].lower())
    return known if known and known.startswith("audio/") else None


def _kept(path, data, folder, ext):
    """Where something made from this file is kept."""
    info = os.stat(path)
    name = hashlib.sha1(("%s|%d|%d" % (path, info.st_size, info.st_mtime)).encode()).hexdigest()
    return os.path.join(data, folder, name[:2], name + ext)


def _ffmpeg(path, before, after, out, wait):
    """Run ffmpeg on one file. It can open nothing else, and other programs go first."""
    kind = "matroska" if sniff(path, "video") == "video/webm" else "mov"
    os.makedirs(os.path.dirname(out), exist_ok=True)
    temp = "%s.%d.tmp" % (out, threading.get_ident())
    try:
        done = subprocess.run(
            [*(("nice", "-n", "10") if shutil.which("nice") else ()), FFMPEG, "-nostdin", "-v", "error", "-threads", "4",
             *before, "-protocol_whitelist", "file", "-f", kind, "-i", "file:" + path, *after, "-y", "file:" + temp],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=wait)
        if done.returncode == 0 and os.path.exists(temp) and os.path.getsize(temp):
            os.replace(temp, out)
            return out
    except (OSError, subprocess.TimeoutExpired):
        pass
    finally:
        if os.path.exists(temp):
            os.unlink(temp)
    return None


def still(path, data):
    """Path of a still picture from a video, made on first use."""
    out = _kept(path, data, "previews", ".jpg")
    if os.path.exists(out) or not FFMPEG:
        return out if os.path.exists(out) else None
    with _busy:
        if os.path.exists(out):
            return out
        after = ["-map", "0:v:0", "-frames:v", "1", "-vf", "scale='min(%d,iw)':-2" % SIZE, "-c:v", "mjpeg", "-q:v", "5",
                 "-pix_fmt", "yuvj420p", "-f", "image2"]
        # A little way in, as many first frames are black; the very first when the video is shorter.
        return _ffmpeg(path, ["-ss", "0.4"], after, out, 60) or _ffmpeg(path, [], after, out, 60)


def converted(path, data):
    """Path of the copy made by convert(), or None."""
    out = _kept(path, data, "converted", ".mp4")
    return out if os.path.exists(out) else None


def convert(path, data):
    """Make a copy that any browser can play. Answers at once with how far it is."""
    if (sniff(path, "video") or "").startswith("image/"):
        return "photo"                    # some pictures are saved with a video's name
    if converted(path, data):
        return "ready"
    if not FFMPEG:
        return "failed"
    out = _kept(path, data, "converted", ".mp4")

    def work():
        with _converting:                 # one at a time
            made = _ffmpeg(path, [], [
                "-map", "0:v:0", "-map", "0:a:0?", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p",
                "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", "-c:a", "aac", "-movflags", "+faststart", "-f", "mp4"], out, 3600)
        _jobs[out] = "ready" if made else "failed"

    if _jobs.setdefault(out, "new") == "new":
        _jobs[out] = "working"
        threading.Thread(target=work, daemon=True).start()
    return _jobs[out]


def preview(path, data):
    """Path of a small JPEG preview, made on first use. None when one can't be made."""
    kind = sniff(path, "")
    if kind and kind.startswith("video/"):
        return still(path, data)
    if not Image:
        return None
    out = _kept(path, data, "previews", ".jpg")
    folder = os.path.dirname(out)
    if os.path.exists(out):
        return out
    with _busy:
        if os.path.exists(out):
            return out
        temp = "%s.%d.tmp" % (out, threading.get_ident())
        try:
            with Image.open(path, formats=("JPEG", "PNG", "WEBP", "GIF")) as image:
                image.draft("RGB", (SIZE * 2, SIZE * 2))
                image = ImageOps.exif_transpose(image)
                image.thumbnail((SIZE, SIZE))
                if image.mode not in ("RGB", "L"):
                    image = image.convert("RGBA")
                    page = Image.new("RGB", image.size, (255, 255, 255))
                    page.paste(image, mask=image.getchannel("A"))
                    image = page
                os.makedirs(folder, exist_ok=True)
                image.save(temp, "JPEG", quality=80)
            os.replace(temp, out)
            return out
        except Exception:
            try:
                os.unlink(temp)
            except OSError:
                pass
            return None
