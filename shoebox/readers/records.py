"""Everything that isn't a message or a post, as records with labelled fields.

Meta uses several shapes for this (label_values, string_map_data, string_list_data, plain
objects) and adds files without notice. This reads any of them, so a new file still shows up.
"""
import os
import re

from ..text import seconds

SKIP = {"media", "fbid", "ent_name", "has_camera_metadata"}
WHO = ("username", "media owner", "author", "name", "actor", "owner")
TEXT = ("caption", "comment", "title", "question", "search", "value", "post", "text")
LINK = ("url", "href", "link")


def pretty(name):
    name = re.sub(r"_\d+$", "", os.path.splitext(name)[0]).replace("_", " ").strip()
    return name[:1].upper() + name[1:]


def _flatten(value, label, fields, media, times):
    if isinstance(value, dict):
        if isinstance(value.get("label"), str) or ("dict" in value and "title" in value):
            label = " / ".join(x for x in (label, value.get("label") or value.get("title")) if x)
            text = value.get("value")
            if value.get("timestamp_value"):
                times.append(seconds(value["timestamp_value"]))
                fields.append([label, "", seconds(value["timestamp_value"])])
            elif text not in (None, "", False):
                fields.append([label, value.get("href") or str(text)])
            for entry in value.get("vec") or []:
                _flatten(entry, label, fields, media, times)
            for entry in value.get("media") or []:
                _flatten(entry, label, fields, media, times)
            for entry in value.get("dict") or []:
                _flatten(entry, label, fields, media, times)
            return
        if isinstance(value.get("uri"), str) and value["uri"]:
            if not value["uri"].startswith("http"):
                media.append(value["uri"])
            else:
                fields.append([label or "Link", value["uri"]])
            for key in ("title", "description"):
                if value.get(key):
                    fields.append([pretty(key), str(value[key])])
            if value.get("creation_timestamp"):
                times.append(seconds(value["creation_timestamp"]))
            return
        if set(value) <= {"href", "value", "timestamp"} and value:
            if value.get("value") or value.get("href"):
                fields.append([label or "Name", str(value.get("value") or value["href"])])
                if value.get("value") and value.get("href") and value["href"] != value["value"]:
                    fields.append(["Link", value["href"]])
            if value.get("timestamp"):
                times.append(seconds(value["timestamp"]))
                if label.lower() not in ("time", "") and not value.get("value"):
                    fields.append([label, "", seconds(value["timestamp"])])
            return
        for key, entry in value.items():
            if "timestamp" in key and isinstance(entry, (int, float)):
                if entry > 0:
                    times.append(seconds(entry))
                continue
            if key in SKIP and not isinstance(entry, (dict, list)):
                continue
            inner = key in ("string_map_data", "string_list_data", "media_map_data", "media_list_data",
                            "label_values", "data", "dict", "vec", "attachments", "media")
            _flatten(entry, label if inner else (label + " / " if label else "") + pretty(key),
                     fields, media, times)
    elif isinstance(value, list):
        for entry in value:
            _flatten(entry, label, fields, media, times)
    elif value not in (None, "", False):
        fields.append([label or "Value", "Yes" if value is True else str(value)])


def _pick(fields, names):
    for name in names:
        for field in fields:
            if len(field) == 2 and field[0].lower().split(" / ")[-1] == name and field[1]:
                return field[1]
    return ""


def make(rel, raw, group, name):
    fields, media, times = [], [], []
    title = raw.get("title") if isinstance(raw, dict) and isinstance(raw.get("title"), str) else ""
    stamp = seconds(raw.get("timestamp")) if isinstance(raw, dict) else 0
    body = {k: v for k, v in raw.items() if k not in ("title", "timestamp")} if isinstance(raw, dict) else raw
    _flatten(body, "", fields, media, times)
    if not fields and not title and not media:
        return None
    who = _pick(fields, WHO)
    text = _pick(fields, TEXT)
    link = next((f[1] for f in fields if len(f) == 2 and f[1].startswith(("https://", "http://"))
                 and f[0].lower().split(" / ")[-1] in LINK + ("value", "link")), "")
    if not link:
        link = next((f[1] for f in fields if len(f) == 2 and f[1].startswith("https://")), "")
    if text.startswith(("http://", "https://")):
        text = ""
    if who.startswith(("http://", "https://")):
        who = ""
    return {"file": name, "group": group, "ts": stamp or (max(times) if times else 0),
            "title": title, "who": who, "text": text, "url": link, "fields": fields, "media": media,
            "stamped": bool(stamp or times)}


def split(data):
    """The list of records inside a file, whatever it is wrapped in."""
    if isinstance(data, list):
        return [("", r) for r in data]
    if isinstance(data, dict):
        if "label_values" in data:
            return [("", data)]
        lists = {k: v for k, v in data.items() if isinstance(v, list) and v and isinstance(v[0], dict)}
        if lists and len(lists) == len([v for v in data.values() if v not in ([], {}, None, "")]):
            many = len(lists) > 1
            return [(pretty(k) if many else "", r) for k, v in lists.items() for r in v]
        return [("", data)]
    return []


def read(rel, data, strip=()):
    folders = [p for p in rel.split("/")[:-1] if p not in strip]
    group = pretty(folders[-1]) if folders else "Other"
    name = pretty(rel.split("/")[-1])
    for section, raw in split(data):
        record = make(rel, raw, group, name + (": " + section if section else ""))
        if record:
            yield "record", record
