"""Find export folders and describe what is in them. Never writes to them."""
import datetime
import hashlib
import json
import os
import re

NAME = re.compile(r"^(instagram|facebook)-(.+?)-(\d{4}-\d{2}-\d{2})(?:-[A-Za-z0-9_]+)?$", re.I)
MARKERS = {
    "ads_information", "apps_and_websites_off_of_facebook", "apps_and_websites_off_of_instagram",
    "connections", "files", "logged_information", "media", "messages", "personal_information",
    "posts", "preferences", "security_and_login_information", "your_facebook_activity",
    "your_instagram_activity",
}
MAX_DEPTH = 4
PEEK = 65536
MAX_JSON = 1024 ** 3


class Export:
    def __init__(self, path, base, encrypted=False):
        self.path = path
        self.name = os.path.relpath(path, base)
        self.encrypted = encrypted        # Messenger's own download of end-to-end encrypted chats
        folder = os.path.basename(path)
        match = NAME.match(folder)
        self.date = match.group(3) if match else ""
        self.account = match.group(2) if match else ""
        self.service = ("facebook" if encrypted else match.group(1).lower() if match
                        else _guess_service(path))
        if not self.account:
            self.account = "Messenger" if encrypted else self.service
        self.files = {}

    def scan(self):
        """List the files. Symbolic links are ignored so an export can't point outside itself."""
        files, newest = {}, 0
        for folder, dirs, names in os.walk(self.path, followlinks=False):
            dirs.sort()
            for name in names:
                full = os.path.join(folder, name)
                try:
                    info = os.lstat(full)
                except OSError:
                    continue
                if not os.path.isfile(full) or os.path.islink(full):
                    continue
                rel = os.path.relpath(full, self.path).replace(os.sep, "/")
                files[rel] = (info.st_size, int(info.st_mtime))
                newest = max(newest, info.st_mtime)
        self.files = files
        if not self.date and newest:
            self.date = datetime.datetime.fromtimestamp(newest).strftime("%Y-%m-%d")
        return self

    @property
    def signature(self):
        digest = hashlib.sha1()
        for rel in sorted(self.files):
            digest.update(repr((rel, self.files[rel])).encode())
        return digest.hexdigest()

    def json_files(self):
        def order(rel):
            # message_10 after message_9, and the older file layouts before the newer ones.
            return [int(p) if p.isdigit() else p for p in re.split(r"(\d+)", rel)]
        return sorted((r for r in self.files if r.lower().endswith(".json")),
                      key=lambda r: [str(p).zfill(12) for p in order(r)])

    def media_files(self):
        return [r for r in self.files if not r.lower().endswith((".json", ".html", ".txt", ".css", ".js"))]

    def load(self, rel):
        from .text import deep_fix
        if self.files[rel][0] > MAX_JSON:
            raise ValueError("file is larger than 1 GB")
        with open(os.path.join(self.path, rel), encoding="utf-8-sig") as handle:
            return deep_fix(json.load(handle))


def _guess_service(path):
    try:
        names = set(os.listdir(path))
    except OSError:
        return "instagram"
    if any("facebook" in n for n in names):
        return "facebook"
    if any("instagram" in n for n in names):
        return "instagram"
    return "facebook" if "facebook" in path.lower() else "instagram"


def _is_encrypted(path):
    """Messenger's download of encrypted chats is a plain folder with one JSON file for each chat."""
    looked = 0
    try:
        with os.scandir(path) as entries:
            for entry in entries:
                if not entry.name.lower().endswith(".json") or not entry.is_file(follow_symlinks=False):
                    continue
                with open(entry.path, "rb") as handle:
                    text = handle.read(PEEK)
                    if entry.stat().st_size > PEEK:
                        handle.seek(-4096, os.SEEK_END)
                        text += handle.read()
                if b'"threadName"' in text and b'"participants"' in text:
                    return True
                looked += 1
                if looked == 5:
                    return False
    except OSError:
        pass
    return False


def _is_export(path, names):
    if NAME.match(os.path.basename(path)):
        return True
    if names & {"your_instagram_activity", "your_facebook_activity"}:
        return True
    return len(names & MARKERS) >= 2


def find(base):
    """Every export folder under base, in reading order."""
    found = []

    def walk(path, depth):
        try:
            entries = [e for e in os.scandir(path) if e.is_dir(follow_symlinks=False)]
        except OSError:
            return
        if _is_export(path, {e.name for e in entries}):
            found.append(Export(path, base))
            return
        if _is_encrypted(path):
            found.append(Export(path, base, encrypted=True))
            return
        if depth < MAX_DEPTH:
            for entry in entries:
                if not entry.name.startswith("."):
                    walk(entry.path, depth + 1)

    walk(base, 0)
    return sorted(found, key=order)


def order(export):
    """Oldest first, but encrypted chats last: they join the account and chats the other exports set up."""
    return (export.encrypted, export.date or "9999", export.name)
