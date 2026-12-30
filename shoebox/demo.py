"""Made-up exports in Meta's formats, for trying the app and for the tests. Everyone here is invented."""
import json
import os
import shutil
import struct
import wave
import zlib

DAY = 86400
START = 1_700_000_000          # 14 November 2023
OWNER, RENAMED = "Robin Sample", "Robin S. Sample"
FRIENDS = ("Maya Example", "Tomás Placeholder", "Zoë Testcase", "Kenji Fixture 写真")


def garble(value):
    """Encode text the way Meta does, one character per UTF-8 byte."""
    if isinstance(value, str):
        return value.encode("utf-8").decode("latin-1")
    if isinstance(value, list):
        return [garble(v) for v in value]
    if isinstance(value, dict):
        return {k: garble(v) for k, v in value.items()}
    return value


class Folder:
    def __init__(self, base, name):
        self.path = os.path.join(base, name)

    def put(self, rel, data):
        path = os.path.join(self.path, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(data)
        os.utime(path, (START, START))
        return rel

    def json(self, rel, data):
        return self.put(rel, json.dumps(garble(data)).encode())

    def photo(self, rel, seed, width=120, height=150):
        a, b = [(seed * k) % 200 + 40 for k in (37, 71, 113)], [(seed * k) % 200 + 40 for k in (53, 29, 97)]
        rows = b""
        for y in range(height):
            rows += b"\0"
            for x in range(width):
                hill = y > height * 0.62 + 14 * ((x * (seed % 5 + 1) // 20) % 3)
                t = y / height
                rows += bytes(int((p * 0.45 if hill else p) * (1 - t) + (q * 0.6 if hill else q) * t) for p, q in zip(a, b))
        chunk = lambda tag, body: struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body))
        return self.put(rel, b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
                        + chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b""))

    def clip(self, rel):
        with open(os.path.join(os.path.dirname(__file__), "demo_clip.mp4"), "rb") as handle:
            return self.put(rel, handle.read())

    def voice(self, rel):
        self.put(rel, b"")
        with wave.open(os.path.join(self.path, rel), "wb") as out:
            out.setnchannels(1), out.setsampwidth(1), out.setframerate(8000)
            out.writeframes(bytes(128 + (40 if (i // 10) % 2 else -40) for i in range(8000)))
        return rel


def message(who, ts, text=None, **extra):
    return {"sender_name": who, "timestamp_ms": int(ts * 1000), **({"content": text} if text is not None else {}),
            "is_geoblocked_for_viewer": False, "is_unsent_image_by_messenger_kid_parent": False, **extra}


def thread(folder, root, key, people, messages, title=None, box="inbox"):
    folder.json("%s/messages/%s/%s/message_1.json" % (root, box, key), {
        "participants": [{"name": p} for p in people], "messages": sorted(messages, key=lambda m: -m["timestamp_ms"]),
        "title": people[0] if title is None else title, "is_still_participant": True,
        "thread_path": "%s/%s" % (box, key), "magic_words": []})


def media(uri, ts, title="", **exif):
    return {"uri": uri, "creation_timestamp": int(ts), "title": title, "cross_post_source": {"source_app": "FB"},
            "media_metadata": {"photo_metadata": {"exif_data": [exif] if exif else []},
                               "camera_metadata": {"has_camera_metadata": False}}}


def liked(ts, owner, caption, code):
    return {"timestamp": int(ts), "media": [], "fbid": code, "label_values": [
        {"label": "URL", "value": "https://www.instagram.com/p/%s/" % code, "href": "https://www.instagram.com/p/%s/" % code},
        {"label": "Caption", "value": caption},
        {"dict": [{"dict": [{"label": "URL", "value": ""}, {"label": "Name", "value": owner.title()},
                            {"label": "Username", "value": owner}], "title": ""}], "title": "Owner"}]}


def conversation(folder, root, me):
    """The first friend's conversation, as it looks in a full export."""
    base = "%s/messages/inbox/mayaexample_100000000000001" % root
    maya = FRIENDS[0]
    lines = ["Did the parcel turn up?", "It did! Thank you 🎉", "The café on the corner has reopened ☕",
             "Lunch there on Saturday?", "Yes, 12:30?", "Perfect, see you then"]
    out = [message(maya if i % 2 == 0 else me, START + i * 700, text) for i, text in enumerate(lines)]
    out[1]["reactions"] = [{"reaction": "❤", "actor": maya}]
    out += [
        message(me, START + 5000, photos=[media(folder.photo(base + "/photos/501.png", 501), START + 5000)]),
        message(maya, START + 5100, videos=[media(folder.clip(base + "/videos/502.mp4"), START + 5100)]),
        message(me, START + 5200, audio_files=[media(folder.voice(base + "/audio/503.wav"), START + 5200)]),
        message(maya, START + 5300, maya + " sent an attachment.", share={
            "link": "https://www.instagram.com/reel/DEMOREEL/", "share_text": "Ten ways to fold a map",
            "original_content_owner": "demo.maps"}),
        message(maya, START + 5400, "Liked a message"),
        message(me, START + 5500, "ok"), message(me, START + 5500, "ok"),
        message(me, START + 5600, photos=[media(base + "/photos/gone.jpg", START + 5600)])]
    for i in range(150):
        out.append(message(maya if i % 3 else me, START + 2 * DAY + i * 3600, "Planning note %d for the hiking trip" % (i + 1)))
    return out


def instagram_full(base, name, me=OWNER, late=False):
    f, root = Folder(base, name), "your_instagram_activity"
    thread(f, root, "mayaexample_100000000000001", [FRIENDS[0], me], conversation(f, root, me)
           + ([message(FRIENDS[0], START + 30 * DAY, "New day, new message")] if late else []))
    thread(f, root, "tomas_100000000000002", [FRIENDS[1], me], [
        message(FRIENDS[1], START + 9 * DAY, "¿Vienes a la reunión mañana?"), message(me, START + 9 * DAY + 60, "¡Sí, claro!")])
    thread(f, root, "hikinggroup_100000000000003", [FRIENDS[2], FRIENDS[3], me], [
        message(FRIENDS[3], START + 12 * DAY, "次の旅行の写真です"), message(FRIENDS[2], START + 12 * DAY + 90, "Lovely light in these"),
        message(me, START + 12 * DAY + 99, "<b>Not bold</b> & <script>alert(1)</script>")], title="Hiking group 🥾")
    thread(f, root, "stranger_100000000000004", ["Unknown Person", me], [
        message("Unknown Person", START + 13 * DAY, "Hello, is this still available?")], box="message_requests")
    posts, extra = [], []
    captions = ["First light over the ridge 🌄 #hiking", "", "Workbench, finally tidy", "Two days, three trains",
                "Kitchen garden, week six 🌱", "Rain on the harbour"]
    for i, text in enumerate(captions):
        ts = START + i * 5 * DAY
        uris = [f.photo("media/posts/2023%02d/9000%d%d.png" % (11 + i // 4, i, n), i * 7 + n + 3, 160, 120 + 20 * (i % 3))
                for n in range(3 if i == 3 else 1)]
        inner = [media(u, ts, "" if len(uris) > 1 else text, **({"latitude": -33.1, "longitude": 151.2} if i == 0 else {}))
                 for u in uris]
        posts.append({"media": inner, **({"title": text, "creation_timestamp": int(ts)} if len(uris) > 1 else {})})
        extra.append({"timestamp": int(ts), "media": [], "label_values": [
            {"label": "Media", "media": inner[:1]}, {"label": "Caption", "value": text}, {"label": "Visibility", "value": "Friends"},
            {"label": "Creation time", "timestamp_value": int(ts)},
            {"dict": [{"dict": [{"label": "Name", "value": "Example Ridge"}], "title": ""}] if i == 0 else [], "title": "Place"},
            {"dict": [{"dict": [{"label": "Media", "media": [m]}], "title": ""} for m in inner[1:]], "title": "Carousel"}]})
    f.json(root + "/media/posts_1.json", posts)
    f.json(root + "/media/posts.json", extra)
    f.json(root + "/media/stories.json", {"ig_stories": [
        media(f.photo("media/stories/202311/7001.png", 71, 90, 160), START + DAY, "On the train"),
        media(f.clip("media/stories/202311/7002.mp4"), START + 3 * DAY)]})
    f.json(root + "/media/profile_photos.json", {"ig_profile_picture": [
        media(f.photo("media/other/8001.png", 81, 100, 100), START - DAY)]})
    f.photo("media/other/8999.png", 89)
    f.json(root + "/likes/liked_posts.json", [liked(START + i * 4000, "demo.account%d" % (i % 7), "Caption number %d 📷" % i,
                                                    "DEMO%04d" % i) for i in range(130)])
    f.json(root + "/comments/post_comments_1.json", [{"media_list_data": [{"uri": ""}], "string_map_data": {
        "Comment": {"value": "Great shot 👏"}, "Media Owner": {"value": "demo.maps"}, "Time": {"timestamp": START + 500}}}])
    link = lambda who, ts: {"title": "", "media_list_data": [], "string_list_data": [
        {"href": "https://www.instagram.com/" + who, "value": who, "timestamp": int(ts)}]}
    f.json("connections/followers_and_following/followers_1.json", [link("demo.friend%d" % i, START + i) for i in range(12)])
    f.json("connections/followers_and_following/following.json", {"relationships_following": [
        {"title": "demo.friend%d" % i, "string_list_data": [{"href": "https://www.instagram.com/_u/demo.friend%d" % i,
                                                             "timestamp": START + i}]} for i in range(9)]})
    f.json("personal_information/personal_information/personal_information.json", {"profile_user": [{
        "title": "User", "media_map_data": {}, "string_map_data": {
            "Username": {"href": "", "value": "robin.sample", "timestamp": 0}, "Name": {"href": "", "value": me, "timestamp": 0},
            "Bio": {"href": "", "value": "Trails, tools and tea 🍵", "timestamp": 0}}}]})
    f.put("logged_information/broken.json", b"{not json")
    return f


def instagram_day(base, name, day, words):
    f, root = Folder(base, name), "your_instagram_activity"
    ts = START + day * DAY
    thread(f, root, "mayaexample_100000000000001", [FRIENDS[0], OWNER], [message(FRIENDS[0], ts, words)])
    f.json(root + "/likes/liked_posts.json", [liked(ts, "demo.daily", "From day %d" % day, "DAY%d" % day)])
    f.json(root + "/media/stories.json", {"ig_stories": [
        media(f.photo("media/stories/202312/71%02d.png" % day, day, 90, 160), ts, "Story of day %d" % day)]})
    return f


def facebook(base, name):
    f, root = Folder(base, name), "your_facebook_activity"
    thread(f, root, "zoetestcase_200000000000001", [FRIENDS[2], OWNER], [
        message(FRIENDS[2], START + 40 * DAY, "Found you on here too"),
        message(OWNER, START + 40 * DAY + 30, photos=[media(
            f.photo(root + "/messages/inbox/zoetestcase_200000000000001/photos/601.png", 61), START + 40 * DAY)]),
        message(OWNER, START + 40 * DAY + 60, "Call soon?", call_duration=0)], box="inbox")
    f.json(root + "/messages/your_chats/Kenji_5.json", {
        "participants": [FRIENDS[3], OWNER], "threadName": "Kenji Fixture_5", "messages": [
            {"isUnsent": False, "media": [], "reactions": [{"actor": OWNER, "reaction": "👍"}], "senderName": FRIENDS[3],
             "text": "Encrypted hello", "timestamp": (START + 41 * DAY) * 1000, "type": "text"}]})
    one = f.photo(root + "/posts/media/Summer_1/601001.png", 17, 160, 120)
    two = f.photo(root + "/posts/media/Summer_1/601002.png", 23, 160, 120)
    f.json(root + "/posts/album/0.json", {"name": "Summer", "description": "", "last_modified_timestamp": START, "photos": [
        {**media(one, START + 20 * DAY, "Summer"), "description": "Jetty at dusk"}, media(two, START + 21 * DAY, "Summer")]})
    f.json(root + "/posts/your_posts__check_ins__photos_and_videos_1.json", [
        {"timestamp": START + 20 * DAY, "title": "Robin Sample added a new photo.", "tags": [{"name": FRIENDS[0]}],
         "data": [{"post": "Weekend by the water 🌊"}, {"update_timestamp": START}],
         "attachments": [{"data": [{"media": {**media(one, START + 20 * DAY), "description": "Jetty at dusk"}}]},
                         {"data": [{"place": {"name": "Sample Bay", "coordinate": {"latitude": -34.0, "longitude": 151.0}}}]}]},
        {"timestamp": START + 22 * DAY, "title": "Robin Sample shared a link.", "data": [{"post": "Worth a read"}],
         "attachments": [{"data": [{"external_context": {"url": "https://example.com/article", "name": "Article"}}]}]}])
    f.json(root + "/comments_and_reactions/comments.json", {"comments_v2": [
        {"timestamp": START + 25 * DAY, "title": "Robin Sample commented on Maya Example's photo.",
         "data": [{"comment": {"timestamp": START + 25 * DAY, "comment": "Beautiful colours", "author": OWNER}}]}]})
    f.json("connections/friends/your_friends.json", {"friends_v2": [
        {"name": n, "timestamp": START + i} for i, n in enumerate(FRIENDS)]})
    f.json("personal_information/profile_information/profile_information.json", {"profile_v2": {
        "name": {"full_name": OWNER}, "username": "robin.sample.demo", "emails": {"emails": ["robin@example.com"]}}})
    return f


def secret(who, ts, text="", kind="text", uris=(), unsent=False, reactions=()):
    return {"isUnsent": unsent, "media": [{"uri": u} for u in uris], "reactions": [{"actor": a, "reaction": r} for a, r in reactions],
            "senderName": who, **({"text": text} if text else {}), "timestamp": int(ts * 1000), "type": kind}


def encrypted(base, name="messages", me=OWNER, late=False):
    """Messenger's own download of encrypted chats. Its text is plain UTF-8."""
    f, (maya, tomas, zoe, kenji) = Folder(base, name), FRIENDS

    def chat(title, people, messages):
        f.put(title + ".json", json.dumps({"participants": people, "threadName": title, "messages": messages[::-1]},
                                          ensure_ascii=False, indent=2).encode())

    f.photo("media/701.png", 701)
    f.clip("media/702 clip.mp4")
    f.voice("media/703.wav")
    # Carries on from the chat in the Facebook export, which already has the first message.
    chat("Zoë Testcase_%d" % (4 if late else 1), [zoe, me], [
        secret(zoe, START + 40 * DAY, "Found you on here too"),
        secret(me, START + 43 * DAY, "This one is encrypted 🔒", reactions=[(zoe, "❤")]),
        secret(zoe, START + 43 * DAY + 60, kind="media", uris=["./media/701.png", "./media/702 clip.mp4"]),
        secret(me, START + 43 * DAY + 90, kind="media", uris=["./media/703.wav"]),
        secret(zoe, START + 43 * DAY + 95, zoe + " unsent a message", unsent=True),
        secret(me, START + 43 * DAY + 99, kind="media", uris=["./media/lost.jpg"])]
        + ([secret(zoe, START + 60 * DAY, "Written after the first download")] if late else []))
    chat("Ines Mockup_2", [me, "Ines Mockup"], [secret("Ines Mockup", START + 44 * DAY + i * 600, "Encrypted line %d" % (i + 1)) for i in range(80)])
    # Two chats with the same people: only their messages tell them apart.
    chat("Trip planning_%d" % (7 if late else 3), [me, maya, tomas], [secret(tomas, START + 45 * DAY, "Trains or a car?")])
    chat("Quiz night_%d" % (3 if late else 7), [me, maya, tomas], [secret(maya, START + 46 * DAY, "Team name ideas?")])
    f.put("media/bracket v2.stl", b"solid demo\nendsolid demo\n")
    chat("Kenji Fixture_8", [me, kenji], [secret(kenji, START + 47 * DAY, kind="media", uris=["./media/bracket v2.stl"])])
    chat("Nobody Yet_9", [me, "Nobody Yet"], [])
    f.put("summary.json", json.dumps({"threads": {"total": 6, "exported": 6, "failed": 0}, "messages": {"written": 90},
                                      "attachments": {"total": 5, "downloaded": 4, "failed": 1}}).encode())
    return f


def make(base):
    if os.path.exists(base) and os.listdir(base):
        raise SystemExit("Choose an empty folder")
    ig, fb = os.path.join(base, "instagram"), os.path.join(base, "facebook")
    instagram_full(ig, "instagram-robin.sample-2023-12-14-aaaa1111")
    instagram_day(ig, "instagram-robin.sample-2023-12-15-bbbb2222", 31, "Boots or trainers tomorrow?")
    instagram_day(ig, "instagram-robin.sample-2023-12-16-cccc3333", 32, "Made it to the top 🏔️")
    facebook(fb, "facebook-robinsample-2024-01-02-dddd4444")
    encrypted(os.path.join(base, "messenger"))
    return base


def reset(base):
    shutil.rmtree(base, ignore_errors=True)
    return make(base)
