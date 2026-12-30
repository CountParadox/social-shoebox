"""One login. Sessions are signed cookies, so a restart doesn't sign you out."""
import base64
import hashlib
import hmac
import os
import secrets
import threading
import time

DAYS = 30


class Auth:
    def __init__(self, user, password, data):
        self.user = user.encode()
        self.salt = secrets.token_bytes(16)
        self.hash = self._hash(password.encode())
        # The password is part of the signing key: changing it signs every browser out.
        self.key = hashlib.sha256(self._secret(data) + b"\0" + self.user + b"\0" + password.encode()).digest()
        self.lock = threading.Lock()
        self.failed = {}

    @staticmethod
    def _secret(data):
        path = os.path.join(data, "session.key")
        try:
            with open(path, "rb") as handle:
                value = handle.read()
            if len(value) == 32:
                return value
        except FileNotFoundError:
            pass
        value = secrets.token_bytes(32)
        handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(handle, "wb") as out:
            out.write(value)
        return value

    def _hash(self, password):
        return hashlib.scrypt(password, salt=self.salt, n=2 ** 14, r=8, p=1)

    def wait(self, client):
        """Seconds this address must wait after too many wrong passwords."""
        with self.lock:
            count, until = self.failed.get(client, (0, 0))
            return max(0, int(until - time.time() + 0.999))

    def check(self, client, user, password):
        # Both parts are always checked, so the time taken doesn't say which was wrong.
        good = hmac.compare_digest(self._hash(password.encode()[:1024]), self.hash)
        good = hmac.compare_digest(user.encode(), self.user) and good
        with self.lock:
            if good:
                self.failed.pop(client, None)
            else:
                count = self.failed.get(client, (0, 0))[0] + 1
                self.failed[client] = (count, time.time() + min(900, 2 ** (count - 4)) if count >= 5 else 0)
                if len(self.failed) > 5000:
                    self.failed.pop(next(iter(self.failed)))
        return good

    def _sign(self, value):
        return base64.urlsafe_b64encode(hmac.digest(self.key, value.encode(), "sha256")).decode().rstrip("=")

    def issue(self):
        value = "%d.%s" % (time.time() + DAYS * 86400, secrets.token_urlsafe(9))
        return value + "." + self._sign(value)

    def valid(self, token):
        value, _, signature = token.rpartition(".")
        if not value or not hmac.compare_digest(self._sign(value).encode(), signature.encode()):
            return False
        try:
            return int(value.split(".")[0]) > time.time()
        except ValueError:
            return False
