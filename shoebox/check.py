"""Compare the index with the exports. Prints counts only, never names or text.

Without an index yet, it makes one first. That is a way to try new exports before the server gets them."""
import collections
import json
import os

from . import exports
from .indexer import Index


def main(base, data):
    index = Index.__new__(Index)          # look at the index as it is; build and remove nothing
    index.path = max((os.path.join(data, n) for n in os.listdir(data)
                      if n.startswith("index-") and n.endswith(".db")), default=None)
    if not index.path:
        index = Index(base, data)
        index.update(first=True)
    db = index.open()
    if not db:
        raise SystemExit("No exports could be read (%s)." % (index.state["error"] or "unknown reason"))
    one = lambda sql, *args: db.execute(sql, args).fetchone()[0]
    known = {r["name"]: r for r in db.execute("SELECT * FROM exports")}
    raw, distinct, files, errors, lost = collections.Counter(), collections.defaultdict(set), collections.Counter(), 0, 0
    for export in exports.find(base):
        export.scan()
        if export.files and export.name not in known:
            lost += 1
        files[export.service] += len(export.media_files())
        for rel in export.json_files():
            try:
                with open(os.path.join(export.path, rel), encoding="utf-8-sig") as handle:
                    value = json.load(handle)
            except ValueError:
                errors += 1
                continue
            if isinstance(value, dict) and isinstance(value.get("messages"), list) and "participants" in value:
                for m in value["messages"]:
                    raw[export.service] += 1
                    distinct[export.service].add((rel if export.encrypted else rel.split("/")[-2][-16:], m.get("timestamp_ms") or m.get("timestamp"),
                                                  m.get("content") or m.get("text")))
    print("exports: %d, not in the index yet: %d" % (len(known), lost))
    print("files that aren't valid JSON: %d, files skipped: %d" % (
        errors, sum(len(json.loads(r["errors"])) for r in known.values())))
    for service in sorted({r[0] for r in db.execute("SELECT service FROM accounts")}):
        count = lambda table, join="x.account": one(
            "SELECT count(*) FROM %s x JOIN accounts a ON a.id=%s WHERE a.service=?" % (table, join), service)
        merged = one("SELECT count(*) FROM messages m JOIN threads t ON t.id=m.thread JOIN accounts a ON a.id=t.account "
                     "WHERE a.service=?", service)
        print("%s: %d conversations; %d messages in the files, %d distinct, %d in the index; %d posts and stories; "
              "%d activity records; %d media files; %d media links, %d without a file" % (
                  service, count("threads"), raw[service], len(distinct[service]), merged, count("items"), count("records"),
                  files[service], count("media"), one("SELECT count(*) FROM media m JOIN accounts a ON a.id=m.account "
                                                      "WHERE a.service=? AND m.rel IS NULL", service)))
    kinds = db.execute("SELECT kind, count(*) FROM items GROUP BY kind ORDER BY kind").fetchall()
    print("kinds: " + ", ".join("%s %d" % tuple(r) for r in kinds))
    print("accounts: %d; encrypted chat downloads: %d" % (
        one("SELECT count(*) FROM accounts"), sum(e.encrypted for e in exports.find(base))))
    print("accounts whose owner isn't known: %d" % one(
        "SELECT count(*) FROM accounts WHERE owners='[]' AND json_extract(profile,'$.guess') IS NULL"))
    db.close()
