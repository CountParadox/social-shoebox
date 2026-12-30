"""Describe how a folder of exports is laid out, without showing what is in it.

Prints how many files there are, what kinds, and the JSON field names with counts. File names, people
and text never appear, so the result can go in a bug report. Field names are shown only when they look
like Meta's own; anything else is printed as "?".
"""
import collections
import json
import os
import re

from . import exports

FIELD = re.compile(r"[a-z][A-Za-z0-9_]{1,40}$")
TYPE = re.compile(r"[a-z_]{1,20}$")


def main(base):
    files, fields, kinds, bad = collections.Counter(), collections.Counter(), collections.Counter(), 0

    def walk(value, path):
        if isinstance(value, dict):
            for key, inner in value.items():
                name = "%s.%s" % (path, key if FIELD.match(key) else "?")
                fields[name, type(inner).__name__] += 1
                if key == "type" and isinstance(inner, str):
                    kinds[inner if TYPE.match(inner) else "?"] += 1
                walk(inner, name)
        elif isinstance(value, list):
            for inner in value:
                walk(inner, path + "[]")

    for folder, _, names in os.walk(base):
        depth = os.path.relpath(folder, base).count(os.sep) + (os.path.realpath(folder) != os.path.realpath(base))
        for name in names:
            kind = os.path.splitext(name)[1].lower()
            files[depth, kind if re.match(r"\.[a-z0-9]{1,5}$", kind) else "other"] += 1
            if kind == ".json":
                try:
                    with open(os.path.join(folder, name), encoding="utf-8-sig") as handle:
                        walk(json.load(handle), "")
                except (OSError, ValueError):
                    bad += 1
    found = exports.find(base)
    print("exports found: %d, of which encrypted chat downloads: %d" % (len(found), sum(e.encrypted for e in found)))
    print("files, by folder depth: " + (", ".join("%d %s: %d" % (*k, n) for k, n in sorted(files.items())) or "none"))
    print("JSON files that can't be read: %d" % bad)
    print("values of \"type\": " + (", ".join("%s %d" % k for k in kinds.most_common(20)) or "none"))
    for (name, kind), count in sorted(fields.items())[:400]:
        print("  %s %s %d" % (name, kind, count))
