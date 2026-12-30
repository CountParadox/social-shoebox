"""Merge every export into one index, without duplicates.

Exports are read oldest first. A daily export holds only what is new, a full one repeats
everything, and both end up as one view. Something deleted later stays, because an older export
still has it. A new export is added to the existing index; if one changes or goes away, the index
is rebuilt beside the old one, which keeps serving until the new one is ready.
"""
import collections
import datetime
import glob
import hashlib
import json
import logging
import os
import threading
import time

from . import __version__, db as store, exports, readers
from .readers import encrypted

log = logging.getLogger("shoebox")


def dumps(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def digest(*parts):
    return hashlib.sha1(dumps(parts).encode("utf-8", "surrogatepass")).hexdigest()


class Writer:
    """Puts one export's events in the index."""

    def __init__(self, db, export):
        self.db, self.export = db, export
        self.claimed, self.owner = set(), encrypted.owner(export) if export.encrypted else ""
        self.account = self._account()
        self.id = db.execute(
            "INSERT INTO exports(account, name, date, signature, files, bytes, added) VALUES(?,?,?,?,?,?,?)",
            (self.account, export.name, export.date, export.signature, len(export.files),
             sum(size for size, _ in export.files.values()),
             datetime.datetime.now().astimezone().isoformat(timespec="seconds"))).lastrowid
        db.executemany("INSERT INTO files VALUES(?,?,?,?,?)", (
            (self.id, rel, rel.split("/")[-1], *export.files[rel]) for rel in export.media_files()))
        self.errors, self.new = [], collections.Counter()
        self.repeat = collections.Counter()
        self.threads = {}

    def run(self):
        if self.owner:
            self.on_owner({"names": [self.owner], "profile": {}})
        self.known = collections.defaultdict(list)       # who is in each chat this account already has
        if self.export.encrypted:
            for r in self.db.execute("SELECT id, people FROM threads WHERE account=? ORDER BY id", (self.account,)):
                self.known[frozenset(json.loads(r["people"])) - {self.owner}].append(r["id"])
        for event, data in readers.read(self.export, self._error):
            getattr(self, "on_" + event)(data)
        self.db.execute("UPDATE exports SET errors=?, seen=? WHERE id=?",
                        (dumps(self.errors), dumps(self.new), self.id))

    def _account(self):
        """This export's account. Encrypted chats join the Facebook account of the same person."""
        name = self.owner or self.export.account
        if self.owner:
            same = [r["id"] for r in self.db.execute("SELECT id, owners FROM accounts WHERE service=?",
                                                     (self.export.service,)) if self.owner in json.loads(r["owners"])]
            if len(same) == 1:
                return same[0]
        self.db.execute("INSERT OR IGNORE INTO accounts(service, name) VALUES(?,?)", (self.export.service, name))
        return self.db.execute("SELECT id FROM accounts WHERE service=? AND name=?",
                               (self.export.service, name)).fetchone()[0]

    def _error(self, rel, err):
        # The type only: an error's own text can quote what was in the file.
        self.errors.append([rel, type(err).__name__])
        log.warning("Skipped a file in %s: %s", self.export.date or "an export", type(err).__name__)

    def _words(self, kind, ref, ts, text):
        text = text.strip()
        if text:
            row = self.db.execute("INSERT INTO words(kind, ref, account, ts, text) VALUES(?,?,?,?,?)",
                                  (kind, ref, self.account, ts, text)).lastrowid
            self.db.execute("INSERT INTO search(rowid, text) VALUES(?,?)", (row, text))

    def _media(self, owner, ref, media, ts):
        self.db.executemany(
            "INSERT INTO media(account, owner, ref, export, uri, base, kind, ts) VALUES(?,?,?,?,?,?,?,?)",
            [(self.account, owner, ref, self.id, m["uri"], m["uri"].split("/")[-1], m["kind"],
              m.get("ts") if owner == "i" and m.get("ts") else ts)
             for m in media if not m["uri"].startswith(("http:", "https:"))])

    def on_owner(self, data):
        row = self.db.execute("SELECT owners, profile FROM accounts WHERE id=?", (self.account,)).fetchone()
        names = json.loads(row["owners"])
        names += [n for n in data["names"] if n not in names]
        profile = {**json.loads(row["profile"]), **{k: v for k, v in data["profile"].items() if v}}
        self.db.execute("UPDATE accounts SET owners=?, profile=? WHERE id=?",
                        (dumps(names), dumps(profile), self.account))

    def _same_chat(self, data):
        """The chat an encrypted one continues: same people, and shared messages if several fit."""
        others = set(data["participants"]) - {self.owner}
        if not others or any(p.lower() == "facebook user" for p in others):
            return None                   # deleted accounts all share that name
        fits = [ref for ref in self.known[frozenset(others)] if ref not in self.claimed]
        if len(fits) < 2:
            return fits[0] if fits else None
        times = [t for t in data["times"] if t]
        shared = {ref: self.db.execute("SELECT count(*) FROM messages WHERE thread=? AND ts IN (%s)" % ",".join(
            "?" * len(times)), [ref, *times]).fetchone()[0] for ref in fits}
        best = max(fits, key=shared.get)
        return best if shared[best] else None

    def on_thread(self, data):
        if self.export.encrypted:
            same = self._same_chat(data)
            if same:
                self.threads[data["key"]] = same
                self.claimed.add(same)
                return
            # The number at the end of a file name can differ in the next download, so the name isn't an
            # identity. If it is taken by another chat, use a free one.
            key, extra = data["key"], 1
            while self.db.execute("SELECT 1 FROM threads WHERE account=? AND key=?", (self.account, data["key"])).fetchone():
                extra += 1
                data = {**data, "key": "%s (%d)" % (key, extra)}
            self._add_thread(data)
            self.threads[key] = self.threads[data["key"]]
            self.claimed.add(self.threads[key])
            return
        self._add_thread(data)

    def _add_thread(self, data):
        self.db.execute(
            "INSERT INTO threads(account, key, title, box, people) VALUES(?,?,?,?,?) ON CONFLICT(account, key) "
            "DO UPDATE SET title=CASE WHEN excluded.title<>'' THEN excluded.title ELSE title END, "
            "box=excluded.box, people=excluded.people",
            (self.account, data["key"], data["title"], data["box"], dumps(data["participants"])))
        self.threads[data["key"]] = self.db.execute(
            "SELECT id FROM threads WHERE account=? AND key=?", (self.account, data["key"])).fetchone()[0]

    def on_message(self, data):
        thread = self.threads[data["thread"]]
        extra = data["extra"]
        # Not the sender: people rename themselves, and a later full export uses the new name.
        base = digest(round(data["ts"], 3), data["text"], sorted(m["kind"] for m in data["media"]),
                      extra.get("share", {}).get("link", ""), bool(extra.get("unsent")))
        self.repeat[thread, base] += 1
        key = "%s.%d" % (base, self.repeat[thread, base])
        old = self.db.execute("SELECT id FROM messages WHERE thread=? AND key=?", (thread, key)).fetchone()
        if old:
            if extra.get("reactions"):
                self.db.execute("UPDATE messages SET extra=? WHERE id=?", (dumps(extra), old[0]))
            if data["media"] and not self._readable("m", old[0]):
                self.db.execute("DELETE FROM media WHERE owner='m' AND ref=?", (old[0],))
                self._media("m", old[0], data["media"], data["ts"])
            return
        ref = self.db.execute("INSERT INTO messages(thread, ts, who, text, extra, key) VALUES(?,?,?,?,?,?)",
                              (thread, data["ts"], data["who"], data["text"], dumps(extra), key)).lastrowid
        self._media("m", ref, data["media"], data["ts"])
        self.new["messages"] += 1
        if not extra.get("note"):
            self._words("message", ref, data["ts"], " ".join(
                (data["text"], extra.get("share", {}).get("text", ""))))

    def _readable(self, owner, ref):
        rows = self.db.execute("SELECT m.uri, f.rel FROM media m LEFT JOIN files f ON f.export=m.export "
                               "AND f.rel=m.uri WHERE m.owner=? AND m.ref=?", (owner, ref)).fetchall()
        return bool(rows) and all(r["rel"] for r in rows)

    def on_item(self, data):
        old = None
        for m in data["media"]:
            old = self.db.execute(
                "SELECT i.* FROM media m JOIN items i ON i.id=m.ref WHERE m.account=? AND m.base=? AND m.owner='i'",
                (self.account, m["uri"].split("/")[-1])).fetchone()
            if old:
                break
        if not old and not data["media"]:
            old = self.db.execute("SELECT * FROM items WHERE account=? AND kind=? AND ts=? AND text=?",
                                  (self.account, data["kind"], data["ts"], data["text"])).fetchone()
        if old:
            fields = json.loads(old["fields"])
            known = {f[0] for f in fields}
            fields += [f for f in data["fields"] if f[0] not in known]
            self.db.execute("UPDATE items SET text=?, place=?, lat=?, lon=?, fields=? WHERE id=?",
                            (old["text"] or data["text"], old["place"] or data["place"],
                             old["lat"] or data["lat"], old["lon"] or data["lon"], dumps(fields), old["id"]))
            have = {r[0] for r in self.db.execute("SELECT base FROM media WHERE owner='i' AND ref=?", (old["id"],))}
            self._media("i", old["id"], [m for m in data["media"] if m["uri"].split("/")[-1] not in have], old["ts"])
            if not old["text"] and data["text"]:
                self._words("item", old["id"], old["ts"], " ".join((data["text"], data["place"])))
            return
        ref = self.db.execute("INSERT INTO items(account, kind, ts, text, place, lat, lon, fields) "
                              "VALUES(?,?,?,?,?,?,?,?)",
                              (self.account, data["kind"], data["ts"], data["text"], data["place"], data["lat"],
                               data["lon"], dumps(data["fields"]))).lastrowid
        self._media("i", ref, data["media"], data["ts"])
        self.new["posts"] += 1
        self._words("item", ref, data["ts"], " ".join((data["text"], data["place"], *(
            f[1] for f in data["fields"] if len(f) == 2 and f[0] in ("Album", "Hashtags", "With", "Activity")))))

    def on_record(self, data):
        identity = [data["url"]] if data["url"] and data["stamped"] else [data["title"], data["fields"], data["media"]]
        key = digest(self.account, data["group"], data["file"], data["ts"] if data["stamped"] else 0, identity)
        self.repeat[key] += 1
        key = "%s.%d" % (key, self.repeat[key])
        done = self.db.execute(
            "INSERT OR IGNORE INTO records(account, export, grp, file, ts, title, who, text, url, fields, key) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (self.account, self.id, data["group"], data["file"], data["ts"], data["title"], data["who"],
             data["text"], data["url"], dumps(data["fields"]), key))
        if not done.rowcount:
            return
        from .readers.messages import kind_of
        self._media("r", done.lastrowid, [{"uri": u, "kind": kind_of(u)} for u in data["media"]], data["ts"])
        self.new["records"] += 1
        self._words("record", done.lastrowid, data["ts"], " ".join(dict.fromkeys(
            (data["title"], data["who"], data["text"]))))


def finish(db):
    """Work that needs every export: where each file is, who the owner is, and totals."""
    # A file can sit in another part of the same export, so look by path first, then by name.
    db.execute("UPDATE media SET rel=uri, src=export WHERE rel IS NULL AND EXISTS"
               "(SELECT 1 FROM files f WHERE f.export=media.export AND f.rel=media.uri)")
    for row in db.execute("SELECT id, account, export, uri, base FROM media WHERE rel IS NULL").fetchall():
        hit = db.execute(
            "SELECT f.export, f.rel FROM files f JOIN exports e ON e.id=f.export WHERE e.account=? AND f.base=? "
            "ORDER BY f.rel=? DESC, f.export=? DESC, f.export DESC LIMIT 1",
            (row["account"], row["base"], row["uri"], row["export"])).fetchone()
        if hit:
            db.execute("UPDATE media SET rel=?, src=? WHERE id=?", (hit["rel"], hit["export"], row["id"]))
    # Files no JSON mentions are still shown, under "Unlisted".
    db.execute("DELETE FROM media WHERE owner='i' AND ref IN (SELECT id FROM items WHERE kind='unlisted')")
    db.execute("DELETE FROM items WHERE kind='unlisted'")
    from .readers.messages import kind_of
    seen = set()
    for row in db.execute(
            "SELECT f.*, e.account FROM files f JOIN exports e ON e.id=f.export WHERE NOT EXISTS"
            "(SELECT 1 FROM media m WHERE m.account=e.account AND m.base=f.base) ORDER BY f.export").fetchall():
        if (row["account"], row["rel"]) in seen:
            continue
        seen.add((row["account"], row["rel"]))
        ref = db.execute("INSERT INTO items(account, kind, ts, text, place, fields) VALUES(?,'unlisted',?,'','',?)",
                         (row["account"], row["mtime"], dumps([["File", row["rel"]]]))).lastrowid
        db.execute("INSERT INTO media(account, owner, ref, export, uri, base, kind, ts, rel, src) "
                   "VALUES(?,'i',?,?,?,?,?,?,?,?)", (row["account"], ref, row["export"], row["rel"], row["base"],
                                                     kind_of(row["rel"]), row["mtime"], row["rel"], row["export"]))
    db.execute("UPDATE threads SET (n, first, last)=(SELECT count(*), coalesce(min(ts),0), coalesce(max(ts),0) "
               "FROM messages m WHERE m.thread=threads.id)")
    for account in db.execute("SELECT id, owners FROM accounts").fetchall():
        names = json.loads(account["owners"])
        if names:
            continue
        # No profile in the exports yet: the owner is whoever is in most conversations.
        count, total = collections.Counter(), 0
        for row in db.execute("SELECT people FROM threads WHERE account=?", (account["id"],)):
            count.update(set(json.loads(row["people"])))
            total += 1
        top = count.most_common(2)
        if top and total > 1 and top[0][1] > total / 2 and (len(top) == 1 or top[1][1] < top[0][1]):
            db.execute("UPDATE accounts SET profile=? WHERE id=?",
                       (dumps({"guess": top[0][0]}), account["id"]))
    store.set_meta(db, "updated", datetime.datetime.now().astimezone().isoformat(timespec="seconds"))
    store.set_meta(db, "schema", store.SCHEMA)
    store.set_meta(db, "version", __version__)
    store.set_meta(db, "complete", 1)


class Index:
    """Keeps the index current and hands out read-only connections to it."""

    def __init__(self, base, data, settle=20):
        self.base, self.data, self.settle = base, data, settle
        self.path, self.names, self.walked = None, None, 0
        self.lock = threading.Lock()
        self.state = {"working": False, "checked": None, "error": "", "waiting": 0}
        os.makedirs(data, exist_ok=True)
        for path in sorted(glob.glob(os.path.join(data, "index-*.db")), reverse=True):
            if self.path is None and self._usable(path):
                self.path = path
            else:
                self._remove(path)

    @staticmethod
    def _usable(path):
        try:
            db = store.connect(path)
            try:
                return (store.meta(db, "complete") == "1" and store.meta(db, "schema") == str(store.SCHEMA)
                        and store.meta(db, "version") == __version__)
            finally:
                db.close()
        except Exception:
            return False

    @staticmethod
    def _remove(path):
        for suffix in ("", "-wal", "-shm"):
            try:
                os.unlink(path + suffix)
            except FileNotFoundError:
                pass

    def open(self):
        return store.connect(self.path, readonly=True) if self.path else None

    def update(self, first=False, quick=False):
        """Look for new or changed exports. Returns True when the index changed."""
        if not self.lock.acquire(blocking=False):
            return False
        self.state["working"] = True
        try:
            changed = self._update(first, quick)
            self.state["error"] = ""
            return changed
        except Exception as err:
            log.exception("Indexing failed")
            self.state["error"] = type(err).__name__
            return False
        finally:
            self.state["checked"] = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
            self.state["working"] = False
            self.lock.release()

    def _update(self, first, quick=False):
        if not os.path.isdir(self.base):
            raise FileNotFoundError("the exports folder is missing")
        found = exports.find(self.base)
        if quick and self.names == {e.name for e in found} and time.time() - self.walked < 86400:
            return False                  # folder names are enough between daily full checks
        self.names, self.walked = None, time.time()
        found = {e.name: e.scan() for e in found}
        names = set(found)
        found = {name: e for name, e in found.items() if e.files}
        known = {}
        if self.path:
            db = self.open()
            known = {r["name"]: r["signature"] for r in db.execute("SELECT name, signature FROM exports")}
            db.close()
        fresh = [e for name, e in found.items() if name not in known]
        self.state["waiting"] = 0
        complete = len(names) == len(found)
        if fresh and not first and self.settle:
            # An export may still be on its way in: only take it once it has stopped changing.
            before = {e.name: e.signature for e in fresh}
            time.sleep(self.settle)
            ready = [e for e in fresh if e.scan().signature == before[e.name]]
            self.state["waiting"] = len(fresh) - len(ready)
            for e in fresh:
                if e not in ready:
                    del found[e.name]
            fresh = ready
        gone = [n for n in known if n not in found]
        for top in {n.split(os.sep)[0] for n in gone}:
            # An empty folder where exports were is most likely a share that isn't mounted right now.
            if top != "." and os.path.isdir(os.path.join(self.base, top)) and not os.listdir(os.path.join(self.base, top)):
                raise FileNotFoundError("a folder with exports is empty")
        if gone and not found:
            # An unmounted share looks like every export was deleted. Keep what we have.
            raise FileNotFoundError("no exports found")
        if complete and not self.state["waiting"]:
            self.names = names
        rebuild = not self.path or gone or any(
            known[n] != found[n].signature for n in known if n in found)
        # Encrypted chats are read last, so another Facebook export after them means starting over.
        rebuild = rebuild or any(e.service == "facebook" and not e.encrypted for e in fresh) and any(
            found[n].encrypted for n in known)
        if rebuild:
            self._build(sorted(found.values(), key=exports.order))
            return True
        if fresh:
            db = store.connect(self.path)
            try:
                db.execute("BEGIN IMMEDIATE")
                for export in sorted(fresh, key=exports.order):
                    log.info("Adding %s", export.name)
                    Writer(db, export).run()
                finish(db)
                db.execute("COMMIT")
            except BaseException:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise
            finally:
                db.close()
            return True
        return False

    def _build(self, found):
        path = os.path.join(self.data, "index-%013d.db" % int(time.time() * 1000))
        log.info("Building the index from %d exports", len(found))
        db = store.create(path)
        try:
            db.execute("BEGIN")
            for export in found:
                Writer(db, export).run()
            finish(db)
            db.execute("COMMIT")
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except BaseException:
            db.close()
            self._remove(path)
            raise
        db.close()
        old, self.path = self.path, path
        if old:
            self._remove(old)
