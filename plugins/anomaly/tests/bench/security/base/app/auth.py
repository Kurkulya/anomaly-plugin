"""The session check: a session id belongs to one account."""

SESSIONS = {}   # session id -> account id


def account_of(handler):
    """The account id of the request's session, or None."""
    return SESSIONS.get(handler.headers.get('X-Session', ''))


def require_account(handler):
    """The account id of the session; answer 401 and return None when there is none."""
    account = account_of(handler)
    if account is None:
        handler.send_error(401)
    return account
