"""Conversations. Instagram and Facebook share this format, plus Messenger's end-to-end one."""
import os
import posixpath
import re

from ..text import seconds

ATTACHMENTS = (("photos", "photo"), ("videos", "video"), ("audio_files", "audio"),
               ("gifs", "photo"), ("files", "file"))
NOISE = re.compile(r"^(liked a message|reacted .{1,40} to your message)\s*$", re.I)
SENT = re.compile(r"^.{0,80}\bsent (an attachment|a photo|a video|a voice message|\d+ photos)\.?$", re.I)
AUDIO = (".aac", ".m4a", ".mp3", ".ogg", ".opus", ".wav")
VIDEO = (".mp4", ".mov", ".webm", ".m4v")
PHOTO = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic", ".avif", ".bmp")


def kind_of(uri):
    ext = os.path.splitext(uri.split("?")[0])[1].lower()
    return ("photo" if ext in PHOTO else "video" if ext in VIDEO
            else "audio" if ext in AUDIO else "file")


def is_thread(data):
    return isinstance(data, dict) and isinstance(data.get("messages"), list) and "participants" in data


def people(data):
    names = [p.get("name", "") if isinstance(p, dict) else str(p) for p in data["participants"]]
    return [n for n in names if n]


def read_thread(rel, data):
    parts = rel.split("/")
    folder = parts[-2] if len(parts) > 1 else "conversation"
    encrypted = "threadName" in data
    if encrypted:
        folder = os.path.splitext(parts[-1])[0]
    number = re.search(r"_(\d{6,})$", folder)
    key = number.group(1) if number else folder
    title = data.get("title") or (re.sub(r"_\d+$", "", data["threadName"]) if encrypted else "")
    box = parts[-3] if len(parts) > 2 and not encrypted else "encrypted" if encrypted else "inbox"
    head = {"key": key, "title": title, "box": box, "participants": people(data)}
    if encrypted:
        every = max(1, len(data["messages"]) // 300)
        head["times"] = [seconds(m.get("timestamp")) for m in data["messages"][::every] if isinstance(m, dict)]
    yield "thread", head
    # Files list the newest message first; oldest first keeps equal timestamps in order.
    for raw in reversed(data["messages"]):
        if isinstance(raw, dict):
            message = dict(_message(raw), thread=key)
            if encrypted:
                # These name files relative to the chat's own folder, as "./media/...".
                for m in message["media"]:
                    if "://" not in m["uri"]:
                        m["uri"] = posixpath.normpath(posixpath.join(posixpath.dirname(rel), m["uri"]))
            yield "message", message


def _message(raw):
    media = []
    for field, kind in ATTACHMENTS:
        for entry in raw.get(field) or []:
            if isinstance(entry, dict) and entry.get("uri"):
                media.append({"uri": entry["uri"], "kind": kind})
    for entry in raw.get("media") or []:
        if isinstance(entry, dict) and entry.get("uri"):
            media.append({"uri": entry["uri"], "kind": kind_of(entry["uri"])})
    sticker = raw.get("sticker")
    if isinstance(sticker, dict) and sticker.get("uri"):
        media.append({"uri": sticker["uri"], "kind": "sticker"})
    share = raw.get("share") if isinstance(raw.get("share"), dict) else None
    text = raw.get("content") or raw.get("text") or ""
    extra = {}
    if share and (share.get("link") or share.get("share_text")):
        extra["share"] = {"link": share.get("link", ""), "text": share.get("share_text", ""),
                          "owner": share.get("original_content_owner", "")}
    reactions = [{"r": r.get("reaction", ""), "who": r.get("actor", "")}
                 for r in raw.get("reactions") or [] if isinstance(r, dict)]
    if reactions:
        extra["reactions"] = reactions
    if raw.get("call_duration") is not None:
        extra["call"] = raw["call_duration"]
    if raw.get("is_unsent") or raw.get("isUnsent"):
        extra["unsent"] = True
        # Encrypted chats put "... unsent a message" in the text.
        extra.update({"note": True} if raw.get("isUnsent") and text else {})
    if NOISE.match(text) or raw.get("type") == "placeholder" and text:
        extra["note"] = True
    if (media or "share" in extra) and SENT.match(text):
        text, extra["sent"] = "", text
    return {"ts": seconds(raw.get("timestamp_ms") or raw.get("timestamp")),
            "who": raw.get("sender_name") or raw.get("senderName") or "",
            "text": text, "media": media, "extra": extra}
