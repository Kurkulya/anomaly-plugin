"""Sessions, roles and the limit on costly calls."""
import logging
import threading
import time

from . import db
from .web import refuse

log = logging.getLogger(__name__)

SESSIONS = {}   # session id -> (account id, expiry time in epoch seconds)
MAX_CALLS = 20   # of an account in one minute
CALLS = {}   # account id -> (start of its minute, calls counted in it); one entry per account
_LOCK = threading.Lock()


def account_of(handler):
    """The account id of the request's session, or None when there is no session or it has expired."""
    account, expires = SESSIONS.get(handler.headers.get('X-Session', ''), (None, 0))
    return account if time.time() < expires else None


def require_account(handler):
    """The account id of the session; answer 401 and return None when there is none."""
    account = account_of(handler)
    if account is None:
        refuse(handler, 401, 'sign in first')
    return account


def require_allowance(handler):
    """As require_account, but also answer 429 and return None over MAX_CALLS calls of an account in a minute.

    Every call with a live session that asks here counts, whichever handler asks and however it ends; a call
    answered 429 does not count. An account's minute starts at its first counted call.
    """
    account = require_account(handler)
    if account is None:
        return None
    now = time.monotonic()
    with _LOCK:
        start, count = CALLS.get(account, (now, 0))
        if now - start >= 60:
            start, count = now, 0
        allowed = count < MAX_CALLS
        if allowed:
            CALLS[account] = (start, count + 1)
    if not allowed:
        refuse(handler, 429, 'too many calls, wait a minute')
        return None
    return account


def require_steward(handler):
    """The account id of a steward's session; answer 401 or 403 and return None for anyone else."""
    account = require_account(handler)
    if account is None:
        return None
    with db.connect() as conn:
        row = conn.execute('SELECT is_steward FROM accounts WHERE id = ?', (account,)).fetchone()
    if row is None or not row['is_steward']:
        log.warning('account %s was refused a steward action', account)
        refuse(handler, 403, 'stewards only')
        return None
    return account
