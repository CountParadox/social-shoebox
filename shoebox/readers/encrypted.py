"""Messenger's download of end-to-end encrypted chats: one JSON file for each chat, beside a media folder.

It holds nothing about the account it came from, so the owner is worked out from the chats.
"""
import collections

from . import messages


def read(export, on_error):
    """Files that aren't chats are skipped; the count of them is in the error list."""
    for rel in export.json_files():
        try:
            data = export.load(rel)
            if _summary(data):
                continue
            if not messages.is_thread(data):
                raise ValueError("not a chat")
            yield from messages.read_thread(rel, data)
        except Exception as err:            # one odd file must not hide the rest
            on_error(rel, err)


def _summary(data):
    """Some downloads come with a small file that only counts the chats, messages and attachments."""
    return isinstance(data, dict) and "participants" not in data and all(
        isinstance(data.get(part), dict) for part in ("threads", "messages"))


def owner(export):
    """The one person who is in more than half of the chats, or "" when that isn't clear."""
    count, total = collections.Counter(), 0
    for rel in export.json_files():
        try:
            data = export.load(rel)
        except Exception:
            continue                        # read() reports it
        if messages.is_thread(data):
            people = set(messages.people(data)) | {
                m.get("senderName") for m in data["messages"] if isinstance(m, dict)}
            count.update(p for p in people if p)
            total += 1
    top = count.most_common(2)
    clear = total > 1 and top and top[0][1] > total / 2 and (len(top) == 1 or top[1][1] < top[0][1])
    return top[0][0] if clear else ""
