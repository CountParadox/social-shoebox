"""Serve photos, videos and voice messages out of the exports, and small previews of photos."""
import hashlib
import os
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
_busy = threading.Semaphore(3)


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


def preview(path, data):
    """Path of a small JPEG preview, made on first use. None when one can't be made."""
    if not Image:
        return None
    info = os.stat(path)
    name = hashlib.sha1(("%s|%d|%d" % (path, info.st_size, info.st_mtime)).encode()).hexdigest()
    folder = os.path.join(data, "previews", name[:2])
    out = os.path.join(folder, name + ".jpg")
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
