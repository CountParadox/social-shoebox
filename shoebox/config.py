"""Settings, all from environment variables."""
import os
from dataclasses import dataclass


def _number(name, default):
    try:
        return max(0, int(os.environ.get(name, "") or default))
    except ValueError:
        raise SystemExit("%s must be a whole number" % name)


@dataclass
class Config:
    exports: str
    data: str
    host: str
    port: int
    user: str
    password: str
    scan_minutes: int
    secure_cookie: bool


def load():
    password = os.environ.get("SHOEBOX_PASSWORD", "")
    path = os.environ.get("SHOEBOX_PASSWORD_FILE", "")
    if path:
        try:
            with open(path, encoding="utf-8") as handle:
                password = handle.readline().strip()
        except OSError as err:
            raise SystemExit("Can't read SHOEBOX_PASSWORD_FILE (%s)" % type(err).__name__)
    if len(password) < 8:
        raise SystemExit("Set SHOEBOX_PASSWORD_FILE (or SHOEBOX_PASSWORD) to a password of 8 or more characters. "
                         "Exports hold private messages, so there is no way to run without one.")
    return Config(
        exports=os.environ.get("SHOEBOX_EXPORTS", "/exports"),
        data=os.environ.get("SHOEBOX_DATA", "/data"),
        host=os.environ.get("SHOEBOX_HOST", "0.0.0.0"),
        port=_number("SHOEBOX_PORT", 8080),
        user=os.environ.get("SHOEBOX_USER", "admin"),
        password=password,
        scan_minutes=_number("SHOEBOX_SCAN_MINUTES", 60),
        secure_cookie=os.environ.get("SHOEBOX_SECURE_COOKIE", "").lower() in ("1", "true", "yes"))
