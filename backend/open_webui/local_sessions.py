"""Short-lived login records for the single-worker offline service.

Only the HttpOnly cookie holds the credential. The existing UI passes a session
fingerprint to bind a tab/socket to its login. A fingerprint alone cannot sign in.
A server restart drops all login records, including on a restored database.
"""

import hashlib
import hmac
import time
from threading import Lock

from starlette.requests import HTTPConnection


def session_hint(token: str) -> str:
    return 'local-' + hashlib.sha256(token.encode()).hexdigest()


def cookie_for_hint(scope, hint: str) -> str | None:
    token = HTTPConnection(scope).cookies.get('token')
    if token and isinstance(hint, str) and hint.isascii() and hmac.compare_digest(session_hint(token), hint):
        return token
    return None


class LoginSessions:
    def __init__(self):
        self._records: dict[str, tuple[str, int]] = {}
        self._lock = Lock()

    def register(self, user_id: str, jti: str, expires: int):
        now = time.time()
        with self._lock:
            for key, (_, deadline) in list(self._records.items()):
                if deadline <= now:
                    del self._records[key]
            self._records[jti] = (user_id, expires)

    def active(self, claims) -> bool:
        if not claims or not isinstance(claims.get('jti'), str):
            return False
        with self._lock:
            record = self._records.get(claims['jti'])
            return bool(record and record == (claims.get('id'), claims.get('exp')) and record[1] > time.time())

    def revoke(self, user_id: str, jti: str | None = None):
        with self._lock:
            for key, (owner, _) in list(self._records.items()):
                if owner == user_id and (jti is None or key == jti):
                    del self._records[key]


logins = LoginSessions()
