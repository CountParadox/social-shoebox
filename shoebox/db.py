"""The index. It lives in the data folder and can always be deleted and rebuilt."""
import sqlite3

SCHEMA = 1

TABLES = """
CREATE TABLE meta(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE accounts(id INTEGER PRIMARY KEY, service TEXT, name TEXT, owners TEXT DEFAULT '[]',
  profile TEXT DEFAULT '{}', UNIQUE(service, name));
CREATE TABLE exports(id INTEGER PRIMARY KEY, account INTEGER, name TEXT UNIQUE, date TEXT, signature TEXT,
  files INTEGER, bytes INTEGER, added TEXT, errors TEXT DEFAULT '[]', seen TEXT DEFAULT '{}');
CREATE TABLE files(export INTEGER, rel TEXT, base TEXT, size INTEGER, mtime INTEGER, PRIMARY KEY(export, rel)) WITHOUT ROWID;
CREATE INDEX files_rel ON files(rel);
CREATE INDEX files_base ON files(base);
CREATE TABLE threads(id INTEGER PRIMARY KEY, account INTEGER, key TEXT, title TEXT, box TEXT, people TEXT,
  first REAL DEFAULT 0, last REAL DEFAULT 0, n INTEGER DEFAULT 0, UNIQUE(account, key));
CREATE TABLE messages(id INTEGER PRIMARY KEY, thread INTEGER, ts REAL, who TEXT, text TEXT, extra TEXT,
  key TEXT, UNIQUE(thread, key));
CREATE INDEX messages_order ON messages(thread, ts, id);
CREATE TABLE items(id INTEGER PRIMARY KEY, account INTEGER, kind TEXT, ts REAL, text TEXT, place TEXT,
  lat REAL, lon REAL, fields TEXT);
CREATE INDEX items_order ON items(kind, ts, id);
CREATE TABLE records(id INTEGER PRIMARY KEY, account INTEGER, export INTEGER, grp TEXT, file TEXT, ts REAL,
  title TEXT, who TEXT, text TEXT, url TEXT, fields TEXT, key TEXT UNIQUE);
CREATE INDEX records_order ON records(grp, file, ts, id);
CREATE TABLE media(id INTEGER PRIMARY KEY, account INTEGER, owner TEXT, ref INTEGER, export INTEGER, uri TEXT,
  base TEXT, kind TEXT, ts REAL, rel TEXT, src INTEGER);
CREATE INDEX media_ref ON media(owner, ref);
CREATE INDEX media_base ON media(account, base);
CREATE INDEX media_order ON media(owner, ts, id);
CREATE TABLE words(id INTEGER PRIMARY KEY, kind TEXT, ref INTEGER, account INTEGER, ts REAL, text TEXT);
CREATE INDEX words_order ON words(ts);
CREATE VIRTUAL TABLE search USING fts5(text, content='words', content_rowid='id', tokenize='trigram');
"""


def connect(path, readonly=False):
    if readonly:
        db = sqlite3.connect("file:%s?mode=ro" % str(path).replace("?", "%3f").replace("#", "%23"),
                             uri=True, timeout=30)
        db.execute("PRAGMA query_only=1")
    else:
        db = sqlite3.connect(path, timeout=30, isolation_level=None)
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=NORMAL")
    db.row_factory = sqlite3.Row
    return db


def create(path):
    db = connect(path)
    db.executescript(TABLES)
    return db


def meta(db, key, default=None):
    row = db.execute("SELECT v FROM meta WHERE k=?", (key,)).fetchone()
    return row[0] if row else default


def set_meta(db, key, value):
    db.execute("INSERT INTO meta VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (key, str(value)))
