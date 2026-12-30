"""Everything here runs on made-up exports from shoebox.demo."""
import hashlib
import http.client
import json
import logging
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from shoebox import api, demo, exports, media, text          # noqa: E402
from shoebox.auth import Auth                                # noqa: E402
from shoebox.indexer import Index                            # noqa: E402
from shoebox.server import Server                            # noqa: E402

logging.disable(logging.CRITICAL)


TEMPLATE = os.path.join(tempfile.mkdtemp(), "exports")
demo.make(TEMPLATE)
unittest.addModuleCleanup(shutil.rmtree, os.path.dirname(TEMPLATE), True)


def fingerprint(base):
    out = {}
    for folder, _, names in os.walk(base):
        for name in names:
            path = os.path.join(folder, name)
            with open(path, "rb") as handle:
                out[path] = (hashlib.sha1(handle.read()).hexdigest(), os.stat(path).st_mtime_ns)
    return out


class Base(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.temp, True)
        self.exports, self.data = os.path.join(self.temp, "exports"), os.path.join(self.temp, "data")
        shutil.copytree(TEMPLATE, self.exports)

    def index(self, data=None):
        index = Index(self.exports, data or self.data, settle=0)
        index.update(first=True)
        self.assertEqual(index.state["error"], "")
        return index

    def ask(self, index, name, **query):
        db = index.open()
        try:
            return api.ROUTES[name](db, {k: str(v) for k, v in query.items()}, {})
        finally:
            db.close()

    def thread(self, index, title):
        found = [t for t in self.ask(index, "threads")["threads"] if t["title"] == title]
        self.assertEqual(len(found), 1, title)
        return found[0]


class Text(unittest.TestCase):
    def test_repairs_only_what_is_broken(self):
        for good in ("plain", "café", "写真 🎉", "Ünïcode ❤"):
            self.assertEqual(text.fix(demo.garble(good)), good)
            self.assertEqual(text.fix(good), good)
        cut = "snow ⛄".encode()[:-1].decode("latin-1")
        self.assertEqual(text.fix(cut), "snow ")

    def test_seconds(self):
        self.assertEqual([text.seconds(v) for v in (1700000000, 1700000000000, "x", None, -5)],
                         [1700000000, 1700000000, 0, 0, 0])


class Merge(Base):
    def test_counts_and_owner(self):
        index = self.index()
        status = self.ask(index, "status")
        self.assertEqual({a["service"]: (a["threads"], a["messages"]) for a in status["accounts"]},
                         {"instagram": (4, 172), "facebook": (6, 92)})
        self.assertEqual([a["missing"] for a in status["accounts"]], [1, 1])
        self.assertEqual([e["errors"] for e in status["exports"] if e["errors"]],
                         [[["logged_information/broken.json", "JSONDecodeError"]]])
        chat = self.ask(index, "thread", id=self.thread(index, "Maya Example")["id"])
        self.assertEqual(chat["messages"][-1]["text"], "Made it to the top 🏔️")
        self.assertEqual({m["who"] for m in chat["messages"] if m["mine"]}, {"Robin Sample"})

    def test_later_full_export_adds_nothing_twice(self):
        index = self.index()
        before = self.ask(index, "status")
        demo.instagram_full(os.path.join(self.exports, "instagram"), "instagram-robin.sample-2024-03-01-eeee5555",
                            me=demo.RENAMED, late=True)
        self.assertTrue(index.update())
        after = self.ask(index, "status")
        ig = lambda s: next(a for a in s["accounts"] if a["service"] == "instagram")
        self.assertEqual(ig(after)["messages"], ig(before)["messages"] + 1)
        self.assertEqual(ig(after)["items"], ig(before)["items"])
        # Only the profile record differs: it has the new name.
        self.assertEqual(ig(after)["records"], ig(before)["records"] + 1)
        # Messages under the old name are still the owner's.
        chat = self.ask(index, "thread", id=self.thread(index, "Maya Example")["id"])
        self.assertTrue(any(m["mine"] for m in chat["messages"]))

    def test_repeated_messages_are_kept(self):
        index = self.index()
        found = self.ask(index, "search", q="ok", thread=self.thread(index, "Maya Example")["id"])
        self.assertEqual(sum(r["text"] == "ok" for r in found["results"]), 2)

    def test_adding_equals_rebuilding(self):
        parked = os.path.join(self.temp, "parked")
        late = os.path.join(self.exports, "instagram", "instagram-robin.sample-2023-12-16-cccc3333")
        shutil.move(late, parked)
        index = self.index()
        path = index.path
        shutil.move(parked, late)
        self.assertTrue(index.update(quick=True))
        self.assertEqual(index.path, path)
        fresh = self.index(os.path.join(self.temp, "other"))
        strip = lambda s: [{k: a[k] for k in ("service", "threads", "messages", "items", "records")} for a in s["accounts"]]
        self.assertEqual(strip(self.ask(index, "status")), strip(self.ask(fresh, "status")))
        self.assertFalse(index.update())

    def test_unfinished_export_waits(self):
        index = self.index()
        index.settle = 0.4
        demo.instagram_day(os.path.join(self.exports, "instagram"), "instagram-robin.sample-2023-12-17-ffff", 33, "Later")
        extra = os.path.join(self.exports, "instagram", "instagram-robin.sample-2023-12-17-ffff", "more.json")
        def copy_more():
            with open(extra, "w") as handle:
                handle.write("[]")
        timer = threading.Timer(0.15, copy_more)
        timer.start()
        self.assertFalse(index.update())
        timer.join()
        self.assertEqual(index.state["waiting"], 1)
        self.assertTrue(index.update(quick=True))

    def test_missing_folder_keeps_the_index(self):
        index = self.index()
        os.rename(self.exports, self.exports + "-away")
        self.assertFalse(index.update())
        self.assertTrue(index.state["error"])
        os.mkdir(self.exports)
        self.assertFalse(index.update())
        self.assertEqual(self.thread(index, "Maya Example")["n"], 166)

    def test_restart_uses_the_same_index(self):
        path = self.index().path
        again = Index(self.exports, self.data, settle=0)
        self.assertEqual(again.path, path)
        self.assertFalse(again.update(first=True))

    def test_exports_are_never_changed(self):
        before = fingerprint(self.exports)
        index = self.index()
        for m in self.ask(index, "gallery")["media"]:
            db = index.open()
            row = db.execute("SELECT rel, name FROM media JOIN exports e ON e.id=src WHERE media.id=?", (m["id"],)).fetchone()
            db.close()
            media.preview(media.locate(self.exports, row["name"], row["rel"]), self.data)
        self.assertEqual(fingerprint(self.exports), before)


class Encrypted(Base):
    """Messenger's separate download of end-to-end encrypted chats."""

    def lines(self, index, title):
        return self.ask(index, "thread", id=self.thread(index, title)["id"])["messages"]

    def alone(self):
        shutil.rmtree(os.path.join(self.exports, "facebook"))

    def test_joins_the_facebook_account_and_chat(self):
        index = self.index()
        self.assertEqual([a["service"] for a in self.ask(index, "status")["accounts"]], ["facebook", "instagram"])
        chat = self.lines(index, "Zoë Testcase")
        self.assertEqual([m["text"] for m in chat].count("Found you on here too"), 1)
        self.assertEqual(len(chat), 8)
        self.assertEqual([m["kind"] for x in chat for m in x["media"]], ["photo", "photo", "video", "audio", "photo"])
        self.assertEqual([m["missing"] for x in chat for m in x["media"]], [False] * 4 + [True])
        self.assertTrue(chat[-2]["extra"]["unsent"])
        self.assertTrue(next(m for m in chat if "encrypted 🔒" in m["text"])["mine"])

    def test_works_without_a_facebook_export(self):
        self.alone()
        index = self.index()
        found = self.ask(index, "status")["accounts"][0]
        self.assertEqual((found["service"], found["name"], found["threads"], found["messages"]),
                         ("facebook", "Robin Sample", 6, 89))
        self.assertEqual(self.thread(index, "Zoë Testcase")["box"], "encrypted")
        self.assertTrue(any(m["mine"] for m in self.lines(index, "Zoë Testcase")))

    def test_a_facebook_export_that_comes_later_joins_up(self):
        parked = os.path.join(self.temp, "parked")
        shutil.move(os.path.join(self.exports, "facebook"), parked)
        index = self.index()
        shutil.move(parked, os.path.join(self.exports, "facebook"))
        self.assertTrue(index.update())
        fresh = self.index(os.path.join(self.temp, "other"))
        strip = lambda s: [{k: v for k, v in a.items() if k != "id"} for a in s["accounts"]]
        self.assertEqual(strip(self.ask(index, "status")), strip(self.ask(fresh, "status")))
        self.assertEqual(len(self.ask(index, "status")["accounts"]), 2)

    def test_a_second_download_adds_only_what_is_new(self):
        self.alone()
        index = self.index()
        demo.encrypted(os.path.join(self.exports, "messenger-later"), late=True)
        self.assertTrue(index.update())
        found = self.ask(index, "status")["accounts"][0]
        # The empty chat has the same people in both; nothing is there twice.
        self.assertEqual((found["threads"], found["messages"]), (6, 90))
        self.assertEqual([m["text"] for m in self.lines(index, "Trip planning")], ["Trains or a car?"])
        self.assertEqual([m["text"] for m in self.lines(index, "Quiz night")], ["Team name ideas?"])

    def test_media_leads_back_to_the_chat(self):
        index = self.index()
        found = [m for m in self.ask(index, "gallery", account="facebook/robinsample", **{"from": "messages"})["media"] if m["ts"] > demo.START + 43 * demo.DAY]
        self.assertEqual(len(found), 4)      # the file that was lost has nothing to show
        for m in found:
            chat = self.ask(index, "thread", id=m["thread"], around=m["ref"])
            self.assertIn(m["id"], [x["id"] for y in chat["messages"] if y["id"] == m["ref"] for x in y["media"]])

    def test_the_media_of_one_chat(self):
        index = self.index()
        for title, counts in (("Zoë Testcase", {"photo": 2, "video": 1, "audio": 1}), ("Maya Example", {"photo": 1, "video": 1, "audio": 1})):
            chat = self.thread(index, title)["id"]
            found = self.ask(index, "gallery", thread=chat)
            self.assertEqual(found["counts"], counts)
            self.assertEqual(len(found["media"]), sum(counts.values()))
            self.assertEqual({m["thread"] for m in found["media"]}, {chat})
            self.assertEqual(len(self.ask(index, "gallery", thread=chat, kind="photo")["media"]), counts["photo"])
        self.assertIsNone(self.ask(index, "gallery")["counts"])

    def test_an_unmounted_folder_keeps_its_chats(self):
        index = self.index()
        shutil.rmtree(os.path.join(self.exports, "messenger"))
        os.mkdir(os.path.join(self.exports, "messenger"))
        self.assertFalse(index.update())
        self.assertTrue(index.state["error"])
        self.assertEqual(self.thread(index, "Trip planning")["n"], 1)

    def test_the_summary_file_is_no_problem(self):
        errors = {x["date"]: x["errors"] for x in self.ask(self.index(), "status")["exports"] if x["errors"]}
        self.assertEqual(list(errors), ["2023-12-14"])

    def test_other_files_keep_their_name(self):
        sent = self.lines(self.index(), "Kenji Fixture")[-1]["media"][0]
        self.assertEqual((sent["kind"], sent["name"], sent["missing"]), ("file", "bracket v2.stl", False))

    def test_a_file_that_is_not_a_chat_is_listed(self):
        with open(os.path.join(self.exports, "messenger", "messages", "notes.json"), "w") as handle:
            handle.write("{}")
        errors = [e for x in self.ask(self.index(), "status")["exports"] for e in x["errors"]]
        self.assertIn(["notes.json", "ValueError"], errors)


class Accounts(Base):
    def test_each_view_can_be_kept_to_one_account(self):
        index = self.index()
        every = lambda name, key, **q: self.ask(index, name, **q)[key]
        for name, key in (("threads", "threads"), ("items", "items"), ("groups", "groups"), ("gallery", "media")):
            one, other = (every(name, key, account=a) for a in ("facebook/robinsample", "instagram/robin.sample"))
            self.assertTrue(one and other, name)
            if name in ("threads", "items"):
                self.assertEqual(len({x["account"] for x in one}), 1)
                self.assertFalse({x["id"] for x in one} & {x["id"] for x in other})
        count = lambda **q: sum(self.ask(index, "search", q="encrypted", **q)["counts"].values())
        self.assertGreater(count(account="facebook/robinsample"), 80)
        self.assertEqual(count(account="instagram/robin.sample"), 0)
        self.assertEqual(self.ask(index, "threads", account="facebook/nobody")["threads"], [])


class Reading(Base):
    def test_posts(self):
        index = self.index()
        items = self.ask(index, "items", kind="post")["items"]
        first = next(i for i in items if "First light" in i["text"])
        self.assertEqual((first["place"], first["lat"]), ("Example Ridge", -33.1))
        self.assertIn(["Visibility", "Friends"], first["fields"])
        self.assertEqual(sorted(len(i["media"]) for i in items), [0, 1, 1, 1, 1, 1, 1, 3])
        water = next(i for i in items if "Weekend by the water" in i["text"])
        self.assertEqual(water["place"], "Sample Bay")
        self.assertIn(["Album", "Summer"], water["fields"])
        self.assertEqual(len(self.ask(index, "items", kind="unlisted")["items"]), 1)

    def test_message_kinds(self):
        index = self.index()
        chat = self.ask(index, "thread", id=self.thread(index, "Maya Example")["id"])
        while chat["before"]:
            chat = self.ask(index, "thread", id=chat["id"], before=chat["before"])
        kinds = [m["media"][0]["kind"] for m in chat["messages"] if m["media"]]
        self.assertEqual(kinds, ["photo", "video", "audio", "photo"])
        self.assertTrue(chat["messages"][-1])
        shared = next(m for m in chat["messages"] if "share" in m["extra"])
        self.assertEqual((shared["text"], shared["extra"]["share"]["owner"]), ("", "demo.maps"))
        self.assertEqual(chat["messages"][1]["extra"]["reactions"], [{"r": "❤", "who": "Maya Example"}])
        self.assertEqual(self.thread(index, "Kenji Fixture")["box"], "encrypted")

    def test_paging_covers_every_message_once(self):
        index = self.index()
        thread = self.thread(index, "Maya Example")["id"]
        seen, before = [], ""
        while True:
            page = self.ask(index, "thread", id=thread, before=before)
            seen = [m["id"] for m in page["messages"]] + seen
            before = page["before"]
            if not before:
                break
        self.assertEqual(len(seen), 166)
        self.assertEqual(len(set(seen)), 166)
        middle = self.ask(index, "thread", id=thread, around=seen[80])
        self.assertIn(seen[80], [m["id"] for m in middle["messages"]])
        after, tail = middle["after"], [m["id"] for m in middle["messages"]]
        while after:
            page = self.ask(index, "thread", id=thread, after=after)
            tail += [m["id"] for m in page["messages"]]
            after = page["after"]
        self.assertEqual(tail, seen[-len(tail):])

    def test_search(self):
        index = self.index()
        count = lambda q: sum(self.ask(index, "search", q=q)["counts"].values())
        self.assertEqual(count("CAFÉ"), 1)
        self.assertEqual(count("旅行の写真"), 1)
        self.assertEqual(count("写真"), 2)          # that message, and a friend's name
        self.assertEqual(count("note hiking 15"), 3)          # notes 15, 115 and 150
        self.assertEqual(count('"quoted" OR ('), 0)
        self.assertEqual(count("100%"), 0)

    def test_unknown_files_become_records(self):
        path = os.path.join(self.exports, "facebook", "facebook-robinsample-2024-01-02-dddd4444", "brand_new", "thing.json")
        os.makedirs(os.path.dirname(path))
        with open(path, "w") as handle:
            json.dump({"thing_v9": [{"timestamp": 1700000000, "data": [{"odd": {"deep": ["one", 2, None, True]}}]}]}, handle)
        found = self.ask(self.index(), "records", grp="Brand new", file="Thing")["records"]
        self.assertEqual(found[0]["ts"], 1700000000)
        self.assertEqual([f[1] for f in found[0]["fields"]], ["one", "2", "Yes"])


class Check(Base):
    def test_counts_agree_and_hold_no_names(self):
        import contextlib
        import io
        from shoebox import check
        path = self.index().path
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            check.main(self.exports, self.data)
        self.assertIn("172 messages in the files, 171 distinct, 172 in the index", out.getvalue())
        self.assertIn("encrypted chat downloads: 1", out.getvalue())
        self.assertNotIn("Maya", out.getvalue())
        self.assertNotIn("robin", out.getvalue().lower())
        self.assertTrue(os.path.exists(path))


    def test_layout_shows_fields_and_no_content(self):
        import contextlib
        import io
        from shoebox import layout
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            layout.main(os.path.join(self.exports, "messenger"))
        text = out.getvalue()
        self.assertIn("encrypted chat downloads: 1", text)
        self.assertIn(".messages[].senderName str 89", text)
        self.assertIn("media 4", text)
        for word in ("Robin", "Zo", "Ines", "Trip", "clip", "encrypted 🔒", "Quiz"):
            self.assertNotIn(word, text)


class Web(Base):
    def setUp(self):
        super().setUp()
        self.box = self.index()
        self.server = Server(("127.0.0.1", 0), self.box, Auth("robin", "long enough", self.data))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.cookie = ""

    def call(self, path, method="GET", body=None, headers=()):
        link = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        link.request(method, path, body and json.dumps(body), {"Cookie": self.cookie, **dict(headers)})
        answer = link.getresponse()
        data = answer.read()
        link.close()
        return answer.status, dict(answer.getheaders()), data

    def sign_in(self):
        status, headers, _ = self.call("/login", "POST", {"user": "robin", "password": "long enough"})
        self.assertEqual(status, 200)
        self.assertIn("HttpOnly", headers["Set-Cookie"])
        self.assertIn("SameSite=Strict", headers["Set-Cookie"])
        self.cookie = headers["Set-Cookie"].split(";")[0]

    def test_nothing_without_a_login(self):
        self.assertEqual(self.call("/")[0], 303)
        for path in ("/api/status", "/api/threads", "/media/1", "/preview/1", "/app.js", "/nope"):
            self.assertEqual(self.call(path)[0], 401, path)
        self.assertEqual(self.call("/api/check", "POST")[0], 401)
        self.cookie = "shoebox=9999999999.x.AAAA"
        self.assertEqual(self.call("/api/status")[0], 401)

    def test_wrong_passwords_slow_down(self):
        codes = [self.call("/login", "POST", {"user": "robin", "password": "nope"})[0] for _ in range(6)]
        self.assertEqual(codes, [401] * 5 + [429])

    def test_other_sites_cannot_post(self):
        self.assertEqual(self.call("/login", "POST", {"user": "robin", "password": "long enough"},
                                   {"Origin": "https://elsewhere.example"})[0], 400)

    def test_changing_the_password_signs_out(self):
        self.sign_in()
        self.server.auth = Auth("robin", "another one", self.data)
        self.assertEqual(self.call("/api/status")[0], 401)

    def test_page_and_media(self):
        self.sign_in()
        status, headers, page = self.call("/")
        self.assertEqual(status, 200)
        self.assertIn("default-src 'none'", headers["Content-Security-Policy"])
        self.assertNotIn(b"http://", page)
        self.assertNotIn(b"https://", page)
        gallery = json.loads(self.call("/api/gallery?kind=video")[2])["media"]
        number = gallery[0]["id"]
        status, headers, whole = self.call("/media/%d" % number)
        self.assertEqual((status, headers["Content-Type"]), (200, "video/mp4"))
        status, headers, part = self.call("/media/%d" % number, headers={"Range": "bytes=10-19"})
        self.assertEqual((status, part), (206, whole[10:20]))
        self.assertEqual(self.call("/media/%d" % number, headers={"Range": "bytes=-5"})[2], whole[-5:])
        self.assertEqual(self.call("/media/%d" % number, headers={"Range": "bytes=99999999-"})[0], 416)
        self.assertEqual(self.call("/media/999999")[0], 404)
        self.assertEqual(self.call("/api/thread?id=9999")[0], 404)
        photo = json.loads(self.call("/api/gallery?kind=photo")[2])["media"][0]["id"]
        self.assertIn(self.call("/preview/%d" % photo)[1]["Content-Type"], ("image/jpeg", "image/png"))

    def test_web_pages_in_an_export_are_only_downloads(self):
        path = os.path.join(self.temp, "x.jpg")
        for body in (b"<script>alert(1)</script>", b"<svg xmlns='http://www.w3.org/2000/svg'/>"):
            with open(path, "wb") as handle:
                handle.write(body)
            self.assertIsNone(media.sniff(path, "photo"))


@unittest.skipUnless(media.FFMPEG, "needs ffmpeg")
class Videos(Web):
    """A list shows still pictures. A row of real videos would use up the browser's connections."""

    def video(self, **query):
        self.sign_in()
        return self.ask(self.box, "gallery", kind="video", **query)["media"][0]["id"]

    def test_a_still_picture_stands_in_for_a_video(self):
        status, headers, body = self.call("/preview/%d" % self.video())
        self.assertEqual((status, headers["Content-Type"], body[:3]), (200, "image/jpeg", b"\xff\xd8\xff"))
        self.assertLess(len(body), 60000)

    def test_the_page_never_lists_videos_as_videos(self):
        with open(os.path.join(os.path.dirname(api.__file__), "static", "app.js"), encoding="utf-8") as handle:
            self.assertEqual(handle.read().count('h("video"'), 1)

    def test_without_ffmpeg_there_is_no_picture(self):
        number = self.video()
        tool, media.FFMPEG = media.FFMPEG, None
        try:
            self.assertEqual(self.call("/preview/%d" % number)[0], 404)
            self.assertEqual(json.loads(self.call("/convert/%d" % number, "POST")[2]), {"state": "failed"})
        finally:
            media.FFMPEG = tool

    def test_a_copy_is_made_when_asked_for(self):
        number, before = self.video(), fingerprint(self.exports)
        self.assertEqual(self.call("/media/%d?converted" % number)[0], 404)
        for _ in range(200):
            state = json.loads(self.call("/convert/%d" % number, "POST")[2])["state"]
            if state != "working":
                break
            time.sleep(0.1)
        self.assertEqual(state, "ready")
        status, headers, body = self.call("/media/%d?converted" % number)
        self.assertEqual((status, headers["Content-Type"], body[4:8]), (200, "video/mp4", b"ftyp"))
        self.assertIn(b"avc1", body)
        self.assertEqual(fingerprint(self.exports), before)

    def test_a_picture_with_a_videos_name(self):
        path = os.path.join(self.temp, "odd.mp4")
        with open(path, "wb") as handle:
            handle.write(b"\xff\xd8\xff" + bytes(50))
        self.assertEqual(media.convert(path, self.data), "photo")

    def test_a_broken_video_is_reported_once(self):
        path = os.path.join(self.temp, "bad.mp4")
        with open(path, "wb") as handle:
            handle.write(b"\0\0\0\x18ftypmp42" + bytes(500))
        self.assertIsNone(media.preview(path, self.data))
        while media.convert(path, self.data) == "working":
            time.sleep(0.05)
        self.assertEqual(media.convert(path, self.data), "failed")

    def test_converting_needs_a_login(self):
        self.assertEqual(self.call("/convert/1", "POST")[0], 401)


class Paths(Base):
    def test_files_outside_the_exports_are_refused(self):
        secret = os.path.join(self.temp, "secret.jpg")
        open(secret, "w").close()
        name = "instagram/instagram-robin.sample-2023-12-14-aaaa1111"
        link = os.path.join(self.exports, name, "media", "link.jpg")
        os.symlink(secret, link)
        self.assertIsNone(media.locate(self.exports, name, "../../../secret.jpg"))
        self.assertIsNone(media.locate(self.exports, name, "media/link.jpg"))
        self.assertNotIn("media/link.jpg", next(e for e in exports.find(self.exports) if e.name == name).scan().files)


if __name__ == "__main__":
    unittest.main()
