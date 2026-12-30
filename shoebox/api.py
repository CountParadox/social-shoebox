"""Read-only questions the page asks of the index. Everything returns plain JSON."""
import json
import re

PAGE = 60


class NotFound(Exception):
    pass


def _int(query, name, default=0):
    try:
        return int(query.get(name) or default)
    except ValueError:
        return default


def _cursor(query, name):
    match = re.fullmatch(r"(-?\d+(?:\.\d+)?)_(\d+)", query.get(name) or "")
    return (float(match.group(1)), int(match.group(2))) if match else None


def _mark(row):
    return "%s_%d" % (repr(row["ts"] or 0), row["id"])


def _accounts(db, query, column="account"):
    """Limit to one account when the page has one picked."""
    picked = query.get("account")
    return (" AND %s=(SELECT id FROM accounts WHERE service||'/'||name=?)" % column, [picked]) if picked else ("", [])


def _owners(db):
    out = {}
    for row in db.execute("SELECT id, owners, profile FROM accounts"):
        names = set(json.loads(row["owners"]))
        guess = json.loads(row["profile"]).get("guess")
        out[row["id"]] = names or ({guess} if guess else set())
    return out


def _media(db, owner, ids):
    out = {}
    ids = list(ids)
    for start in range(0, len(ids), 500):
        part = ids[start:start + 500]
        for row in db.execute("SELECT id, ref, kind, rel, base FROM media WHERE owner=? AND ref IN (%s) ORDER BY id"
                              % ",".join("?" * len(part)), [owner, *part]):
            out.setdefault(row["ref"], []).append({"id": row["id"], "kind": row["kind"], "missing": not row["rel"],
                                                    **({"name": row["base"]} if row["kind"] == "file" else {})})
    return out


def _title(row, owners):
    if row["title"]:
        return row["title"]
    others = [p for p in json.loads(row["people"]) if p not in owners.get(row["account"], ())]
    return ", ".join(others) or "Unnamed conversation"


def status(db, query, state):
    accounts = [{"id": r["id"], "service": r["service"], "name": r["name"], "profile": json.loads(r["profile"]),
                 "threads": r["threads"], "messages": r["messages"], "items": r["items"], "records": r["records"],
                 "missing": r["missing"]}
                for r in db.execute(
                    "SELECT a.*, (SELECT count(*) FROM threads t WHERE t.account=a.id) threads,"
                    "(SELECT coalesce(sum(n),0) FROM threads t WHERE t.account=a.id) messages,"
                    "(SELECT count(*) FROM items i WHERE i.account=a.id) items,"
                    "(SELECT count(*) FROM media m WHERE m.account=a.id AND m.rel IS NULL) missing,"
                    "(SELECT count(*) FROM records r WHERE r.account=a.id) records FROM accounts a ORDER BY service, name")]
    exports = [{"account": r["account"], "date": r["date"], "files": r["files"], "bytes": r["bytes"], "added": r["added"],
                "errors": json.loads(r["errors"]), "new": json.loads(r["seen"])}
               for r in db.execute("SELECT * FROM exports ORDER BY date DESC, id DESC")]
    kinds = [dict(r) for r in db.execute("SELECT kind, account, count(*) n FROM items GROUP BY kind, account")]
    updated = db.execute("SELECT v FROM meta WHERE k='updated'").fetchone()[0]
    return {"accounts": accounts, "exports": exports, "kinds": kinds, "updated": updated, **state}


def items(db, query, state):
    where, args = _accounts(db, query)
    kinds = [k for k in (query.get("kind") or "").split(",") if k]
    if kinds:
        where += " AND kind IN (%s)" % ",".join("?" * len(kinds))
        args += kinds
    before = _cursor(query, "before")
    if before:
        where += " AND (ts, id) < (?, ?)"
        args += before
    rows = db.execute("SELECT * FROM items WHERE 1" + where + " ORDER BY ts DESC, id DESC LIMIT ?",
                      [*args, PAGE + 1]).fetchall()
    media = _media(db, "i", [r["id"] for r in rows])
    return {"items": [_item(r, media) for r in rows[:PAGE]],
            "next": _mark(rows[PAGE - 1]) if len(rows) > PAGE else None}


def _item(row, media):
    return {"id": row["id"], "account": row["account"], "kind": row["kind"], "ts": row["ts"], "text": row["text"],
            "place": row["place"], "lat": row["lat"], "lon": row["lon"], "fields": json.loads(row["fields"]),
            "media": media.get(row["id"], [])}


def item(db, query, state):
    row = db.execute("SELECT * FROM items WHERE id=?", (_int(query, "id"),)).fetchone()
    if not row:
        raise NotFound
    return _item(row, _media(db, "i", [row["id"]]))


def threads(db, query, state):
    where, args = _accounts(db, query, "t.account")
    owners = _owners(db)
    rows = db.execute(
        "SELECT t.*, m.text, m.who, m.extra, (SELECT kind FROM media WHERE owner='m' AND ref=m.id LIMIT 1) media "
        "FROM threads t LEFT JOIN messages m ON m.id=(SELECT id FROM messages WHERE thread=t.id "
        "ORDER BY ts DESC, id DESC LIMIT 1) WHERE 1" + where + " ORDER BY t.last DESC", args)
    out = []
    for r in rows:
        extra = json.loads(r["extra"] or "{}")
        out.append({"id": r["id"], "account": r["account"], "title": _title(r, owners), "box": r["box"], "n": r["n"],
                    "last": r["last"], "people": len(json.loads(r["people"])),
                    "text": (r["text"] or "")[:140], "mine": r["who"] in owners.get(r["account"], ()),
                    "media": r["media"] or ("link" if "share" in extra else "")})
    return {"threads": out}


def thread(db, query, state):
    row = db.execute("SELECT * FROM threads WHERE id=?", (_int(query, "id"),)).fetchone()
    if not row:
        raise NotFound
    owners = _owners(db)
    mine = owners.get(row["account"], set())
    around, before, after = _int(query, "around"), _cursor(query, "before"), _cursor(query, "after")
    if around:
        at = db.execute("SELECT ts, id FROM messages WHERE id=? AND thread=?", (around, row["id"])).fetchone()
        if not at:
            raise NotFound
        older = _page(db, row["id"], "<=", (at["ts"], at["id"]), PAGE // 2)
        newer = _page(db, row["id"], ">", (at["ts"], at["id"]), PAGE // 2)
        rows, more_old, more_new = older[0] + newer[0], older[1], newer[1]
    elif after:
        rows, more_new = _page(db, row["id"], ">", after, PAGE)
        more_old = True
    else:
        rows, more_old = _page(db, row["id"], "<", before or (1e18, 0), PAGE)
        more_new = bool(before)
    media = _media(db, "m", [r["id"] for r in rows])
    out = [{"id": r["id"], "ts": r["ts"], "who": r["who"], "mine": r["who"] in mine, "text": r["text"],
            "extra": json.loads(r["extra"]), "media": media.get(r["id"], [])} for r in rows]
    result = {"id": row["id"], "account": row["account"], "title": _title(row, owners), "box": row["box"], "n": row["n"],
              "people": json.loads(row["people"]), "messages": out,
              "before": _mark(rows[0]) if rows and more_old else None,
              "after": _mark(rows[-1]) if rows and more_new else None}
    if not (before or after):
        result["months"] = [[r["m"], r["id"], r["n"]] for r in db.execute(
            "SELECT strftime('%Y-%m', ts, 'unixepoch', 'localtime') m, id, min(ts), count(*) n FROM messages "
            "WHERE thread=? AND ts>0 GROUP BY m ORDER BY m DESC", (row["id"],))]
    return result


def _page(db, thread_id, op, cursor, size):
    order = "" if op.startswith(">") else " DESC"
    rows = db.execute("SELECT * FROM messages WHERE thread=? AND (ts, id) %s (?, ?) ORDER BY ts%s, id%s LIMIT ?"
                      % (op, order, order), [thread_id, *cursor, size + 1]).fetchall()
    more = len(rows) > size
    rows = rows[:size]
    return (rows if order == "" else rows[::-1]), more


def gallery(db, query, state):
    where, args = _accounts(db, query, "m.account")
    kind = query.get("kind")
    if kind in ("photo", "video", "audio", "file"):
        where += " AND m.kind=?"
        args.append(kind)
    chat = _int(query, "thread")
    counts = None
    if chat:
        where += " AND x.thread=?"
        args.append(chat)
        if not query.get("before"):
            counts = {r[0]: r[1] for r in db.execute(
                "SELECT m.kind, count(*) FROM messages x JOIN media m ON m.owner='m' AND m.ref=x.id "
                "WHERE x.thread=? AND m.rel IS NOT NULL AND m.kind<>'sticker' GROUP BY 1", (chat,))}
    source = {"messages": "m", "posts": "i"}.get(query.get("from"))
    where += " AND m.owner=?" if source else " AND m.owner IN ('m','i')"
    args += [source] if source else []
    before = _cursor(query, "before")
    if before:
        where += " AND (m.ts, m.id) < (?, ?)"
        args += before
    owners = _owners(db)
    rows = db.execute(
        "SELECT m.*, x.thread, x.who, t.title, t.people FROM media m "
        "LEFT JOIN messages x ON m.owner='m' AND x.id=m.ref LEFT JOIN threads t ON t.id=x.thread "
        "WHERE m.rel IS NOT NULL AND m.kind<>'sticker'" + where + " ORDER BY m.ts DESC, m.id DESC LIMIT ?",
        [*args, PAGE + 1]).fetchall()
    return {"counts": counts,
            "media": [{"id": r["id"], "kind": r["kind"], "ts": r["ts"], "owner": r["owner"], "ref": r["ref"],
                       "thread": r["thread"], "who": r["who"], **({"name": r["base"]} if r["kind"] == "file" else {}),
                       "title": _title(r, owners) if r["owner"] == "m" else ""} for r in rows[:PAGE]],
            "next": _mark(rows[PAGE - 1]) if len(rows) > PAGE else None}


def groups(db, query, state):
    where, args = _accounts(db, query)
    return {"groups": [dict(r) for r in db.execute(
        "SELECT grp, file, count(*) n, max(ts) last FROM records WHERE 1" + where +
        " GROUP BY grp, file ORDER BY grp, file", args)]}


def _record(row, media):
    return {"id": row["id"], "grp": row["grp"], "file": row["file"], "ts": row["ts"], "title": row["title"],
            "who": row["who"], "text": row["text"], "url": row["url"], "fields": json.loads(row["fields"]),
            "media": media.get(row["id"], []), "date": row["date"]}


def records(db, query, state):
    where, args = _accounts(db, query, "r.account")
    if _int(query, "id"):
        row = db.execute("SELECT grp, file, ts, id FROM records WHERE id=?", (_int(query, "id"),)).fetchone()
        if not row:
            raise NotFound
        rows = db.execute("SELECT r.*, e.date FROM records r JOIN exports e ON e.id=r.export WHERE r.id=?",
                          (row["id"],)).fetchall()
        return {"grp": row["grp"], "file": row["file"], "records": [_record(r, _media(db, "r", [row["id"]])) for r in rows],
                "next": None}
    for column in ("grp", "file"):
        where += " AND r.%s=?" % column
        args.append(query.get(column) or "")
    if query.get("q"):
        where += " AND (r.who LIKE ? ESCAPE '\\' OR r.text LIKE ? ESCAPE '\\' OR r.title LIKE ? ESCAPE '\\')"
        args += ["%" + _like(query["q"]) + "%"] * 3
    before = _cursor(query, "before")
    if before:
        where += " AND (r.ts, r.id) < (?, ?)"
        args += before
    rows = db.execute("SELECT r.*, e.date FROM records r JOIN exports e ON e.id=r.export WHERE 1" + where +
                      " ORDER BY r.ts DESC, r.id DESC LIMIT ?", [*args, PAGE + 1]).fetchall()
    media = _media(db, "r", [r["id"] for r in rows])
    return {"grp": query.get("grp"), "file": query.get("file"), "records": [_record(r, media) for r in rows[:PAGE]],
            "next": _mark(rows[PAGE - 1]) if len(rows) > PAGE else None}


def _like(text):
    return re.sub(r"([\\%_])", r"\\\1", text)


def search(db, query, state):
    terms = (query.get("q") or "").split()[:10]
    if not terms:
        return {"results": [], "counts": {}, "next": None}
    where, args = "", []
    # The index holds three-letter pieces; shorter words are looked for directly.
    long = [t for t in terms if len(t) >= 3]
    if long:
        where += " AND w.id IN (SELECT rowid FROM search WHERE search MATCH ?)"
        args.append(" ".join('"%s"' % t.replace('"', '""') for t in long))
    for term in terms:
        if len(term) < 3:
            where += " AND w.text LIKE ? ESCAPE '\\'"
            args.append("%" + _like(term) + "%")
    extra, more = _accounts(db, query, "w.account")
    where, args = where + extra, args + more
    if _int(query, "thread"):
        where += " AND w.kind='message' AND w.ref IN (SELECT id FROM messages WHERE thread=?)"
        args.append(_int(query, "thread"))
    counts = {r[0]: r[1] for r in db.execute("SELECT w.kind, count(*) FROM words w WHERE 1" + where + " GROUP BY 1", args)}
    if query.get("kind") in ("message", "item", "record"):
        where += " AND w.kind=?"
        args.append(query["kind"])
    before = _cursor(query, "before")
    if before:
        where += " AND (w.ts, w.id) < (?, ?)"
        args += before
    rows = db.execute("SELECT w.* FROM words w WHERE 1" + where + " ORDER BY w.ts DESC, w.id DESC LIMIT ?",
                      [*args, PAGE + 1]).fetchall()
    owners, out = _owners(db), []
    for w in rows[:PAGE]:
        hit = {"kind": w["kind"], "id": w["ref"], "ts": w["ts"], "text": w["text"][:600]}
        if w["kind"] == "message":
            m = db.execute("SELECT m.who, t.* FROM messages m JOIN threads t ON t.id=m.thread WHERE m.id=?",
                           (w["ref"],)).fetchone()
            hit.update(thread=m["id"], title=_title(m, owners), who=m["who"])
        elif w["kind"] == "item":
            i = db.execute("SELECT kind FROM items WHERE id=?", (w["ref"],)).fetchone()
            hit.update(type=i["kind"], media=_media(db, "i", [w["ref"]]).get(w["ref"], [])[:1])
        else:
            r = db.execute("SELECT grp, file FROM records WHERE id=?", (w["ref"],)).fetchone()
            hit.update(grp=r["grp"], file=r["file"])
        out.append(hit)
    return {"results": out, "counts": counts, "next": _mark(rows[PAGE - 1]) if len(rows) > PAGE else None}


ROUTES = {"status": status, "items": items, "item": item, "threads": threads, "thread": thread, "gallery": gallery,
          "groups": groups, "records": records, "search": search}
