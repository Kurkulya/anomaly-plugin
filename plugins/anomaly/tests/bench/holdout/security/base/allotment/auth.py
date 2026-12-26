"""Sessions and roles."""
import logging
import time

from . import db
from .web import refuse

log = logging.getLogger(__name__)

SESSIONS = {}   # session id -> (account id, expiry time in epoch seconds)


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
