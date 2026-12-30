"""Instagram exports in JSON format."""
from ..text import seconds
from . import messages, records

# Older files: one list of media per kind.
CLASSIC = {
    "ig_stories": "story", "ig_reels_media": "reel", "ig_archived_post_media": "archived",
    "ig_profile_picture": "profile_photo", "ig_igtv_media": "video", "ig_other_media": "other",
    "ig_recently_deleted_media": "deleted",
}
BY_NAME = (("archived", "archived"), ("stories", "story"), ("reels", "reel"), ("profile", "profile_photo"),
           ("deleted", "deleted"), ("other", "other"), ("posts", "post"))
STRIP = ("your_instagram_activity",)
KEEP = ("Visibility", "Paid partnership", "Marked as AI generated", "Subtype", "Original width",
        "Original height", "Expiry time", "Update time", "Amount raised")


def read(export, on_error):
    later = []
    for rel in export.json_files():
        try:
            data = export.load(rel)
            if messages.is_thread(data):
                yield from messages.read_thread(rel, data)
            elif _labelled_media(rel, data):
                later.append((rel, data))   # merged into the posts below, once those are known
            else:
                yield from _file(rel, data)
        except Exception as err:            # one odd file must not hide the rest
            on_error(rel, err)
    for rel, data in later:
        try:
            yield from _labelled(rel, data)
        except Exception as err:
            on_error(rel, err)


def _file(rel, data):
    if isinstance(data, dict):
        for key, kind in CLASSIC.items():
            if isinstance(data.get(key), list):
                for raw in data[key]:
                    yield "item", _classic(raw, kind)
                return
        if isinstance(data.get("profile_user"), list) and data["profile_user"]:
            yield "owner", _owner(data["profile_user"][0])
    elif isinstance(data, list) and data and isinstance(data[0], dict) \
            and isinstance(data[0].get("media"), list) and "label_values" not in data[0]:
        kind = next((k for word, k in BY_NAME if word in rel.split("/")[-1]), "post")
        for raw in data:
            yield "item", _classic(raw, kind)
        return
    yield from records.read(rel, data, STRIP)


def _owner(raw):
    info = {k: v.get("value", "") for k, v in (raw.get("string_map_data") or {}).items() if isinstance(v, dict)}
    photo = next((m.get("uri") for m in (raw.get("media_map_data") or {}).values()
                  if isinstance(m, dict) and m.get("uri")), "")
    return {"names": [n for n in (info.get("Name"), info.get("Username")) if n],
            "profile": {"name": info.get("Name", ""), "username": info.get("Username", ""),
                        "bio": info.get("Bio", "")}, "photo": photo}


def _exif(media):
    for part in ("photo_metadata", "video_metadata"):
        for entry in ((media.get("media_metadata") or {}).get(part) or {}).get("exif_data") or []:
            if entry.get("latitude") and entry.get("longitude"):
                return entry["latitude"], entry["longitude"]
    return None, None


def _classic(raw, kind):
    media = raw["media"] if isinstance(raw.get("media"), list) else [raw]
    media = [m for m in media if isinstance(m, dict) and m.get("uri")]
    text = raw.get("title") or next((m["title"] for m in media if m.get("title")), "")
    lat, lon = next(((a, b) for a, b in map(_exif, media) if a), (None, None))
    return {"kind": kind, "text": text, "lat": lat, "lon": lon, "place": "", "fields": [],
            "ts": seconds(raw.get("creation_timestamp") or (media[0].get("creation_timestamp") if media else 0)),
            "media": [{"uri": m["uri"], "kind": messages.kind_of(m["uri"]),
                       "ts": seconds(m.get("creation_timestamp"))} for m in media]}


def _rows(data):
    return data if isinstance(data, list) else [data]


def _labelled_media(rel, data):
    rows = _rows(data)
    return "/media/" in "/" + rel and bool(rows) and isinstance(rows[0], dict) and "label_values" in rows[0]


def _walk(values, media, seen, trail=""):
    for value in values or []:
        if not isinstance(value, dict):
            continue
        label = value.get("label") or ""
        for m in value.get("media") or []:
            if isinstance(m, dict) and m.get("uri"):
                media.append(m)
        if label and trail in ("", "Place", "Hashtags"):
            text = value.get("value") or ", ".join(
                str(v.get("value")) for v in value.get("vec") or [] if isinstance(v, dict) and v.get("value"))
            if text:
                seen.setdefault((trail, label), []).append(text)
            elif value.get("timestamp_value"):
                seen.setdefault((trail, label), []).append(seconds(value["timestamp_value"]))
        for inner in value.get("dict") or []:
            if isinstance(inner, dict):
                _walk(inner["dict"] if isinstance(inner.get("dict"), list) else [inner],
                      media, seen, value.get("title") or trail)


def _labelled(rel, data):
    kind = next((k for word, k in BY_NAME if word in rel.split("/")[-1]), "other")
    for raw in _rows(data):
        media, seen = [], {}
        _walk(raw.get("label_values"), media, seen)
        if not media:
            yield from records.read(rel, [raw], STRIP)
            continue
        first = lambda *k: next(iter(seen.get(k, [])), "")
        fields = [[label, str(values[0])] if isinstance(values[0], str) else [label, "", values[0]]
                  for (trail, label), values in seen.items()
                  if not trail and label in KEEP and values[0] not in ("0", "False")]
        tags = seen.get(("Hashtags", "Name"), [])
        if tags:
            fields.append(["Hashtags", ", ".join(tags)])
        try:
            lat, lon = float(first("", "Latitude")), float(first("", "Longitude"))
        except (TypeError, ValueError):
            lat = lon = None
        yield "item", {
            "kind": kind, "enrich": True, "lat": lat or None, "lon": lon or None,
            "ts": first("", "Creation time") or seconds(raw.get("timestamp")),
            "text": first("", "Caption") or first("", "Title") or next((m["title"] for m in media if m.get("title")), ""),
            "place": first("Place", "Name"), "fields": fields,
            "media": [{"uri": m["uri"], "kind": messages.kind_of(m["uri"]),
                       "ts": seconds(m.get("creation_timestamp"))} for m in media]}
