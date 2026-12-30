"""One reader per service. Each turns an export into the same small set of events.

Events (kind, dict):
  owner    names, profile, photo          who the export belongs to
  thread   key, title, box, participants  a conversation; encrypted ones also list some message times
  message  thread, ts, who, text, ...     one message
  item     kind, ts, text, media, ...     a post, story, reel, album photo
  record   file, group, ts, fields, ...   anything else, shown as a labelled list
"""
from . import encrypted, facebook, instagram

READERS = {"instagram": instagram.read, "facebook": facebook.read}


def read(export, on_error):
    return (encrypted.read if export.encrypted else READERS[export.service])(export, on_error)
