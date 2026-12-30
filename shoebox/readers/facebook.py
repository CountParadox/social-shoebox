"""Facebook exports in JSON format."""
import re

from ..text import seconds
from . import messages, records

STRIP = ("your_facebook_activity",)
WRAPPED = {"videos_v2": "video", "videos": "video", "other_photos_v2": "photo", "other_photos": "photo"}
POSTS = re.compile(r"(^|/)(your_)?(posts|uncategorized_photos|videos|photos)[^/]*\.json$")
OTHERS = re.compile(r"other_people|tagged|other_pages")


def read(export, on_error):
    # Albums last: a photo that was also in a post then joins that post.
    for rel in sorted(export.json_files(), key=lambda r: "/album/" in r or "uncategorized" in r):
        try:
            data = export.load(rel)
            if messages.is_thread(data):
                yield from messages.read_thread(rel, data)
            else:
                yield from _file(rel, data)
        except Exception as err:            # one odd file must not hide the rest
            on_error(rel, err)


def _file(rel, data):
    name = rel.split("/")[-1]
    if isinstance(data, dict):
        profile = next((v for k, v in data.items() if k.startswith("profile_v") and isinstance(v, dict)), None)
        if profile:
            full = (profile.get("name") or {}).get("full_name", "") if isinstance(profile.get("name"), dict) else ""
            yield "owner", {"names": [full] if full else [], "photo": "",
                            "profile": {"name": full, "username": profile.get("username", ""),
                                        "bio": (profile.get("intro_bio") or {}).get("name", "")
                                        if isinstance(profile.get("intro_bio"), dict) else ""}}
        if isinstance(data.get("photos"), list) and "name" in data:
            for raw in data["photos"]:
                if isinstance(raw, dict) and raw.get("uri"):
                    yield "item", _single(raw, "album", data["name"])
            return
        for key, kind in WRAPPED.items():
            if isinstance(data.get(key), list):
                for raw in data[key]:
                    if isinstance(raw, dict) and raw.get("uri"):
                        yield "item", _single(raw, kind)
                return
        stories = next((v for k, v in data.items() if "stories" in k and isinstance(v, list)), None)
        if stories and "/stories/" in "/" + rel:
            for raw in stories:
                item = _post(raw, "story")
                if item["media"] or item["text"]:
                    yield "item", item
            return
        status = next((v for k, v in data.items() if k.startswith("status_updates") and isinstance(v, list)), None)
        if status is not None:
            data = status
    if isinstance(data, list) and data and isinstance(data[0], dict) and "/posts/" in "/" + rel \
            and POSTS.search(rel) and not OTHERS.search(name) and "label_values" not in data[0]:
        for raw in data:
            item = _post(raw, "post")
            if item["media"] or item["text"] or item["fields"]:
                yield "item", item
        return
    yield from records.read(rel, data, STRIP)


def _taken(media):
    for part in ("photo_metadata", "video_metadata"):
        for entry in ((media.get("media_metadata") or {}).get(part) or {}).get("exif_data") or []:
            if entry.get("taken_timestamp"):
                return seconds(entry["taken_timestamp"])
    return seconds(media.get("creation_timestamp"))


def _single(raw, kind, album=""):
    return {"kind": kind, "ts": seconds(raw.get("creation_timestamp")) or _taken(raw),
            "text": raw.get("description") or raw.get("title") or "", "place": "", "lat": None, "lon": None,
            "fields": [["Album", album]] if album else [],
            "media": [{"uri": raw["uri"], "kind": messages.kind_of(raw["uri"]), "ts": _taken(raw)}]}


def _post(raw, kind):
    texts, media, fields = [], [], []
    place, lat, lon = "", None, None
    for entry in raw.get("data") or []:
        if isinstance(entry, dict) and isinstance(entry.get("post"), str):
            texts.append(entry["post"])
    for attachment in raw.get("attachments") or []:
        for entry in (attachment.get("data") if isinstance(attachment, dict) else None) or []:
            if not isinstance(entry, dict):
                continue
            m = entry.get("media")
            if isinstance(m, dict) and m.get("uri"):
                media.append({"uri": m["uri"], "kind": messages.kind_of(m["uri"]), "ts": _taken(m)})
                if m.get("description") and m["description"] not in texts:
                    texts.append(m["description"])
            link = entry.get("external_context")
            if isinstance(link, dict):
                fields.append(["Link", link.get("url") or link.get("name") or ""])
            spot = entry.get("place")
            if isinstance(spot, dict):
                place = spot.get("name", "")
                where = spot.get("coordinate") or {}
                lat, lon = where.get("latitude"), where.get("longitude")
            if isinstance(entry.get("text"), str) and entry["text"] not in texts:
                texts.append(entry["text"])
    if raw.get("title"):
        fields.append(["Activity", raw["title"]])
    tags = [t.get("name", "") if isinstance(t, dict) else str(t) for t in raw.get("tags") or []]
    if tags:
        fields.append(["With", ", ".join(t for t in tags if t)])
    return {"kind": kind, "ts": seconds(raw.get("timestamp")), "text": "\n\n".join(texts), "place": place,
            "lat": lat, "lon": lon, "fields": [f for f in fields if f[1]], "media": media}
