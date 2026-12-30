"""python -m shoebox           start the server
python -m shoebox check     compare the index with the exports (prints counts only)
python -m shoebox layout DIR  describe how the files in DIR are laid out, without names or text
python -m shoebox demo DIR  write made-up exports to DIR, to try it without your own"""
import logging
import os
import signal
import sys
import threading

from . import __version__, config
from .auth import Auth
from .indexer import Index
from .server import Server


def main():
    if sys.argv[1:2] == ["demo"] and len(sys.argv) == 3:
        from .demo import make
        make(sys.argv[2])
        return print("Made-up exports written to", sys.argv[2])
    if sys.argv[1:2] == ["layout"] and len(sys.argv) == 3:
        from .layout import main as layout
        return layout(sys.argv[2])
    if sys.argv[1:] == ["check"]:
        from .check import main as check
        return check(os.environ.get("SHOEBOX_EXPORTS", "/exports"), os.environ.get("SHOEBOX_DATA", "/data"))
    if len(sys.argv) > 1:
        raise SystemExit(__doc__)
    logging.basicConfig(level=os.environ.get("SHOEBOX_LOG", "INFO").upper(), format="%(asctime)s %(message)s")
    os.umask(0o077)                       # the index holds message text; keep it to this user
    settings = config.load()
    index = Index(settings.exports, settings.data)
    server = Server((settings.host, settings.port), index, Auth(settings.user, settings.password, settings.data),
                    settings.secure_cookie)
    stop = threading.Event()

    def watch():
        index.update(first=True)
        while settings.scan_minutes and not stop.wait(settings.scan_minutes * 60):
            index.update(quick=True)

    def end(*_):
        stop.set()
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, end)
    signal.signal(signal.SIGINT, end)
    threading.Thread(target=watch, daemon=True).start()
    logging.info("Social Shoebox %s on port %d", __version__, settings.port)
    server.serve_forever()


if __name__ == "__main__":
    main()
